"""Durable confirmed-action ledger, fenced execution, and authoritative read-back."""
from dataclasses import dataclass
from datetime import timedelta
import json
from uuid import UUID, uuid4
from sqlalchemy import and_, or_, select
from app.enums import Action, ConversationState, OperationState, Owner
from app.brand.policy import policy_for
from app.models import Conversation, NDREvent, Shipment, TMSOperation
from app.tms.contracts import outcome_matches, validate_payload
from app.tms.errors import DomainError, TMSError
from app.tms.service import (append_timeline, aware, canonical, get_shipment, get_tenant,
                             merge_remote, suppress_customer, utcnow)

ACTIVE = (OperationState.PENDING, OperationState.IN_FLIGHT, OperationState.UNKNOWN)
TERMINAL = (OperationState.SUCCEEDED, OperationState.FAILED)
MAX_AUTOMATIC_CLAIMS = 5


def get_conversation(db, tenant_id, conversation_id, lock=False):
    stmt = select(Conversation).where(Conversation.tenant_id == tenant_id, Conversation.id == conversation_id)
    if lock: stmt = stmt.with_for_update()
    result = db.scalar(stmt)
    if result is None: raise DomainError("CONVERSATION_NOT_FOUND")
    return result


def operation_dict(operation):
    return {"operation_id": str(operation.id), "action": operation.action.value,
            "state": operation.state.value, "attempt_count": operation.attempt_count,
            "last_error_code": operation.last_error_code,
            "next_recovery_at": aware(operation.next_recovery_at).isoformat() if operation.next_recovery_at else None,
            "recovery_exhausted": operation.state == OperationState.UNKNOWN and operation.attempt_count >= MAX_AUTOMATIC_CLAIMS,
            "verified_at": operation.verified_at.isoformat() if operation.verified_at else None}


@dataclass
class Claim:
    token: UUID
    awb: str
    action: Action
    payload: dict
    key: str
    uncertain: bool
    read_only: bool = False


class OperationService:
    def __init__(self, service, today_provider=None):
        self.today_provider = today_provider
        self.service = service
        self.factory = service.factory
        self.privacy = service.privacy

    def prepare(self, tenant_id, conversation_id, action: Action, version: int, data: dict, *, confirmed: bool, manual=False):
        with self.factory.begin() as db:
            return self.prepare_in_transaction(db, tenant_id, conversation_id, action, version, data,
                                               confirmed=confirmed, manual=manual)

    def prepare_in_transaction(self, db, tenant_id, conversation_id, action: Action, version: int, data: dict, *, confirmed: bool, manual=False):
        """Atomically stage with the caller's conversation transition; commit before HTTP."""
        if not confirmed and action != Action.OPT_OUT:
            raise DomainError("CONFIRMATION_REQUIRED")
        payload = validate_payload(action, data, check_date=False)
        get_tenant(db, tenant_id, lock=True)
        conv = get_conversation(db, tenant_id, conversation_id, lock=True)
        ship = get_shipment(db, tenant_id, conv.ndr_event.shipment.awb, lock=True)
        if action == Action.OPT_OUT:
            # Suppression is durable even before the remote result.
            suppress_customer(db, ship)
            # STOP takes priority over stale conversational versions.
            previous_stop = db.scalar(select(TMSOperation).where(
                TMSOperation.tenant_id == tenant_id, TMSOperation.conversation_id == conv.id,
                TMSOperation.action == Action.OPT_OUT).order_by(TMSOperation.created_at.desc()))
            if previous_stop:
                return previous_stop.id
            version = conv.version
        existing = db.scalar(select(TMSOperation).where(
            TMSOperation.tenant_id == tenant_id, TMSOperation.conversation_id == conv.id,
            TMSOperation.confirmation_version == version, TMSOperation.action == action))
        if existing:
            if canonical(json.loads(self.privacy.decrypt(existing.payload_ciphertext))) != canonical(payload):
                raise DomainError("CONFIRMATION_PAYLOAD_CHANGED")
            return existing.id
        if conv.version != version:
            raise DomainError("STALE_CONFIRMATION")
        if action != Action.OPT_OUT:
            validate_payload(action, payload, today=self.today_provider() if self.today_provider else None)
            policy=policy_for(db,tenant_id,ship.brand)
            if not policy.permits(action) or not policy.speaks(conv.language):
                raise DomainError("BRAND_POLICY_BLOCKED")
            if ship.opted_out or conv.state == ConversationState.OPTED_OUT:
                raise DomainError("CUSTOMER_OPTED_OUT")
            if conv.owner != Owner.AGENT:
                raise DomainError("HUMAN_OWNS_CONVERSATION")
            if not manual and conv.state not in {ConversationState.AWAITING_CONFIRMATION, ConversationState.EXECUTING_ACTION}:
                raise DomainError("NOT_AWAITING_CONFIRMATION")
            if conv.ndr_event.source_status == "closed":
                raise DomainError("NDR_ALREADY_CLOSED")
            if ship.status == "RTO_CONFIRMED":
                raise DomainError("SHIPMENT_ALREADY_RTO")
            active = db.scalar(select(TMSOperation.id).join(
                Conversation, Conversation.id == TMSOperation.conversation_id).join(
                NDREvent, NDREvent.id == Conversation.ndr_event_id).where(
                TMSOperation.tenant_id == tenant_id, NDREvent.shipment_id == ship.id,
                TMSOperation.state.in_(ACTIVE)).limit(1))
            if active: raise DomainError("UNRESOLVED_OPERATION_EXISTS")
            same_version = db.scalar(select(TMSOperation.id).where(
                TMSOperation.tenant_id == tenant_id, TMSOperation.conversation_id == conv.id,
                TMSOperation.confirmation_version == version).limit(1))
            if same_version: raise DomainError("CONFIRMATION_ALREADY_USED")
        op = TMSOperation(tenant_id=tenant_id, conversation_id=conv.id, action=action,
                          confirmation_version=version, idempotency_key=str(uuid4()),
                          payload_ciphertext=self.privacy.encrypt_json(payload))
        db.add(op)
        if action != Action.OPT_OUT:
            conv.state = ConversationState.EXECUTING_ACTION
        append_timeline(db, ship, "OPERATION_PREPARED", action.value)
        db.flush()
        return op.id  # commit happens before any external POST

    def status(self, tenant_id, operation_id):
        with self.factory() as db:
            op = db.scalar(select(TMSOperation).where(TMSOperation.id == operation_id,
                                                     TMSOperation.tenant_id == tenant_id))
            if not op: raise DomainError("OPERATION_NOT_FOUND")
            return operation_dict(op)

    def claim(self, tenant_id, operation_id, *, automatic=False):
        with self.factory.begin() as db:
            get_tenant(db, tenant_id, lock=True)
            op = db.scalar(select(TMSOperation).where(TMSOperation.id == operation_id,
                                                      TMSOperation.tenant_id == tenant_id).with_for_update())
            if not op: raise DomainError("OPERATION_NOT_FOUND")
            if op.state in TERMINAL:
                return operation_dict(op)
            if op.state == OperationState.IN_FLIGHT and op.lease_until and aware(op.lease_until) > utcnow():
                return operation_dict(op)  # another executor owns the current lease
            if automatic and op.state == OperationState.UNKNOWN and (op.attempt_count >= MAX_AUTOMATIC_CLAIMS or
                    (op.next_recovery_at and aware(op.next_recovery_at)>utcnow())):
                return operation_dict(op)
            read_only = op.attempt_count >= MAX_AUTOMATIC_CLAIMS
            uncertain = op.state in {OperationState.UNKNOWN, OperationState.IN_FLIGHT}
            token = uuid4()
            op.state = OperationState.IN_FLIGHT
            # Four bounded network stages fit comfortably in this lease.
            op.lease_until = utcnow() + timedelta(minutes=15)
            op.claim_token = token
            if not read_only: op.attempt_count += 1
            op.next_recovery_at = None
            ship = get_shipment(db, tenant_id, op.conversation.ndr_event.shipment.awb, lock=True)
            append_timeline(db, ship, "OPERATION_EXECUTION_STARTED", op.action.value)
            return Claim(token, ship.awb, op.action, json.loads(self.privacy.decrypt(op.payload_ciphertext)),
                         op.idempotency_key, uncertain, read_only)

    def write_allowed(self, tenant_id, operation_id, claim):
        if claim.read_only: return False
        if claim.action == Action.OPT_OUT:
            return True
        with self.factory() as db:
            op = db.scalar(select(TMSOperation).where(TMSOperation.tenant_id == tenant_id,
                                                       TMSOperation.id == operation_id))
            return bool(op and op.claim_token == claim.token and
                        op.conversation.owner == Owner.AGENT and
                        op.conversation.state != ConversationState.OPTED_OUT and
                        not op.conversation.ndr_event.shipment.opted_out and
                        policy_for(db,tenant_id,op.conversation.ndr_event.shipment.brand).permits(claim.action) and
                        policy_for(db,tenant_id,op.conversation.ndr_event.shipment.brand).speaks(op.conversation.language))

    def finish(self, tenant_id, operation_id, claim, state, error=None, remote=None, observed_at=None):
        with self.factory.begin() as db:
            get_tenant(db, tenant_id, lock=True)
            op = db.scalar(select(TMSOperation).where(TMSOperation.tenant_id == tenant_id,
                                                       TMSOperation.id == operation_id).with_for_update())
            if not op: raise DomainError("OPERATION_NOT_FOUND")
            if op.claim_token != claim.token:
                return operation_dict(op)  # stale worker cannot finalize a newer claim
            conv = op.conversation
            ship = get_shipment(db, tenant_id, claim.awb, lock=True)
            if remote is not None:
                merge_remote(db, ship, remote, self.privacy, observed_at)
            op.state = state
            op.last_error_code = error
            op.lease_until = None
            op.claim_token = None
            op.next_recovery_at = None
            if state == OperationState.SUCCEEDED:
                op.verified_at = utcnow()
                conv.outcome = op.action
                conv.resolved_at = utcnow()
                conv.version = max(conv.version, op.confirmation_version + 1)
                if op.action == Action.OPT_OUT or ship.opted_out:
                    conv.state = ConversationState.OPTED_OUT
                elif conv.owner == Owner.AGENT:
                    conv.state = (ConversationState.RTO_CONFIRMED if op.action == Action.RTO
                                  else ConversationState.RESOLVED)
                append_timeline(db, ship, "OPERATION_VERIFIED", op.action.value)
            elif state == OperationState.FAILED:
                if conv.state != ConversationState.OPTED_OUT:
                    conv.state = ConversationState.HUMAN_HANDOFF
                append_timeline(db, ship, "OPERATION_FAILED", error)
            else:
                if conv.state not in {ConversationState.OPTED_OUT, ConversationState.HUMAN_HANDOFF}:
                    conv.state = (ConversationState.HUMAN_HANDOFF if op.attempt_count >= MAX_AUTOMATIC_CLAIMS
                                  else ConversationState.EXECUTING_ACTION)
                if op.attempt_count < MAX_AUTOMATIC_CLAIMS:
                    base=self.service.settings.recovery_base_seconds
                    delay=min(900,base*2**max(0,op.attempt_count-1))
                    jitter=op.id.int % max(1,delay//5+1)
                    op.next_recovery_at=utcnow()+timedelta(seconds=delay+jitter)
                elif conv.state != ConversationState.OPTED_OUT and conv.owner != Owner.HUMAN:
                    conv.owner=Owner.HUMAN; conv.state=ConversationState.HUMAN_HANDOFF; conv.version+=1
                    append_timeline(db,ship,"RECOVERY_EXHAUSTED","read_back_required")
                append_timeline(db, ship, "OPERATION_UNKNOWN", error)
            db.flush()
            return operation_dict(op)

    def execute(self, tenant_id, operation_id, *, automatic=False):
        claim = self.claim(tenant_id, operation_id, automatic=automatic)
        if isinstance(claim, dict):
            return claim
        remote, observed = None, None
        write_error = None
        try:
            with self.service.client_for_tenant(tenant_id) as client:
                # Reconcile before any replay; this also avoids unnecessary new writes.
                observed = utcnow()
                remote = client.shipment(claim.awb)
                if outcome_matches(claim.action, claim.payload, remote):
                    if claim.action == Action.ADDRESS_UPDATE:
                        check = client.pincode(claim.payload["pincode"])
                        if not (check.valid and check.serviceable):
                            return self.finish(tenant_id, operation_id, claim, OperationState.UNKNOWN if claim.uncertain else OperationState.FAILED,
                                               "PINCODE_NOT_SERVICEABLE", remote=remote, observed_at=observed)
                    return self.finish(tenant_id, operation_id, claim, OperationState.SUCCEEDED,
                                       remote=remote, observed_at=observed)
                if (remote.opted_out and claim.action != Action.OPT_OUT) or not self.write_allowed(tenant_id, operation_id, claim):
                    state = OperationState.UNKNOWN if claim.uncertain else OperationState.FAILED
                    return self.finish(tenant_id, operation_id, claim, state, "WRITE_SUPPRESSED",
                                       remote=remote, observed_at=observed)
                if remote.status == "RTO_CONFIRMED" and claim.action not in {Action.RTO, Action.OPT_OUT}:
                    state = OperationState.UNKNOWN if claim.uncertain else OperationState.FAILED
                    return self.finish(tenant_id, operation_id, claim, state, "SHIPMENT_ALREADY_RTO",
                                       remote=remote, observed_at=observed)
                try:
                    validate_payload(claim.action, claim.payload, today=self.today_provider() if self.today_provider else None)
                    if claim.action == Action.ADDRESS_UPDATE:
                        serviceability = client.pincode(claim.payload["pincode"])
                        if not (serviceability.valid and serviceability.serviceable):
                            raise DomainError("PINCODE_NOT_SERVICEABLE")
                except DomainError as exc:
                    state = OperationState.UNKNOWN if claim.uncertain else OperationState.FAILED
                    return self.finish(tenant_id, operation_id, claim, state, exc.code,
                                       remote=remote, observed_at=observed)
                # Recheck ownership/suppression immediately before dispatch.
                if not self.write_allowed(tenant_id, operation_id, claim):
                    state = OperationState.UNKNOWN if claim.uncertain else OperationState.FAILED
                    return self.finish(tenant_id, operation_id, claim, state, "WRITE_SUPPRESSED",
                                       remote=remote, observed_at=observed)
                try:
                    client.write(claim.awb, claim.action, claim.payload, claim.key,
                                 before_attempt=lambda: self.write_allowed(tenant_id, operation_id, claim))
                except TMSError as exc:
                    write_error = exc
                # Always use authoritative shipment GET, including failed/lost POST replies.
                observed = utcnow()
                remote = client.shipment(claim.awb)
                if outcome_matches(claim.action, claim.payload, remote):
                    return self.finish(tenant_id, operation_id, claim, OperationState.SUCCEEDED,
                                       remote=remote, observed_at=observed)
                if write_error and not write_error.ambiguous and not claim.uncertain and write_error.status in {400,401,403,404,422}:
                    return self.finish(tenant_id, operation_id, claim, OperationState.FAILED,
                                       write_error.code, remote=remote, observed_at=observed)
                return self.finish(tenant_id, operation_id, claim, OperationState.UNKNOWN,
                                   write_error.code if write_error else "TMS_STATE_NOT_VERIFIED",
                                   remote=remote, observed_at=observed)
        except (TMSError, DomainError) as exc:
            # A failed read is never proof that a previous write failed.
            return self.finish(tenant_id, operation_id, claim, OperationState.UNKNOWN, exc.code)

    def recover(self, tenant_id, limit=20):
        with self.factory() as db:
            ids = list(db.scalars(select(TMSOperation.id).where(TMSOperation.tenant_id == tenant_id,
                or_(and_(TMSOperation.state==OperationState.PENDING,TMSOperation.attempt_count<MAX_AUTOMATIC_CLAIMS),
                    and_(TMSOperation.state==OperationState.UNKNOWN,TMSOperation.attempt_count<MAX_AUTOMATIC_CLAIMS,
                         or_(TMSOperation.next_recovery_at.is_(None),TMSOperation.next_recovery_at<=utcnow())),
                    and_(TMSOperation.state==OperationState.IN_FLIGHT,TMSOperation.lease_until<=utcnow())))
                .order_by(TMSOperation.created_at).limit(limit)))
        return [self.execute(tenant_id, op_id, automatic=True) for op_id in ids]
