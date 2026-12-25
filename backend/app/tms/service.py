"""Credential onboarding, page ingestion, remote timeline merge, and shipment sync."""
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID
import json
import re
import httpx
from sqlalchemy import func, select, update
from app.enums import Actor, ConversationState, ReminderState
from app.ingest import ingest_new_ndr
from app.models import Conversation, CustomerOptOut, NDREvent, Reminder, Shipment, Tenant, TimelineEvent
from app.privacy import Privacy
from app.tms.client import TMSClient
from app.tms.errors import DomainError, TMSError
from app.tms.limiter import RedisRateLimiter


def utcnow():
    return datetime.now(timezone.utc)


def aware(value):
    # SQLite test dates lack timezone metadata.
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def get_tenant(db, tenant_id, *, lock=False):
    stmt = select(Tenant).where(Tenant.id == tenant_id)
    if lock: stmt = stmt.with_for_update()
    tenant = db.scalar(stmt)
    if tenant is None: raise DomainError("TENANT_NOT_FOUND")
    return tenant


def get_shipment(db, tenant_id, awb, *, lock=False):
    stmt = select(Shipment).where(Shipment.tenant_id == tenant_id, Shipment.awb == awb)
    if lock: stmt = stmt.with_for_update()
    record = db.scalar(stmt)
    if record is None: raise DomainError("SHIPMENT_NOT_FOUND")
    return record


def append_timeline(db, shipment, event_type, detail_code=None, *,
                    ciphertext=None, remote_fingerprint=None, remote_at=None, actor=Actor.SYSTEM):
    # Caller holds the shipment row lock (or serialized tenant ingestion lock).
    seq = db.scalar(select(func.max(TimelineEvent.sequence)).where(
        TimelineEvent.tenant_id == shipment.tenant_id,
        TimelineEvent.shipment_id == shipment.id)) or 0
    db.add(TimelineEvent(tenant_id=shipment.tenant_id, shipment_id=shipment.id,
                         actor=actor, sequence=seq+1, event_type=event_type,
                         detail_code=detail_code, detail_ciphertext=ciphertext,
                         remote_fingerprint=remote_fingerprint, remote_at=remote_at))
    db.flush()


def suppress_customer(db, shipment):
    """Caller holds tenant lock; never clear suppression from remote polling."""
    fingerprint = shipment.customer_contact_hash
    if db.scalar(select(CustomerOptOut.id).where(
            CustomerOptOut.tenant_id == shipment.tenant_id,
            CustomerOptOut.customer_contact_hash == fingerprint)) is None:
        db.add(CustomerOptOut(tenant_id=shipment.tenant_id, customer_contact_hash=fingerprint))
    related = select(Shipment.id).where(Shipment.tenant_id == shipment.tenant_id,
                                        Shipment.customer_contact_hash == fingerprint)
    db.execute(update(Shipment).where(Shipment.id.in_(related)).values(opted_out=True))
    conversation_ids = select(Conversation.id).join(NDREvent, NDREvent.id == Conversation.ndr_event_id).where(
        Conversation.tenant_id == shipment.tenant_id, NDREvent.shipment_id.in_(related))
    db.execute(update(Reminder).where(Reminder.tenant_id == shipment.tenant_id,
                                      Reminder.conversation_id.in_(conversation_ids),
                                      Reminder.state == ReminderState.PENDING).values(state=ReminderState.CANCELLED))
    from app.models import VoiceAttempt
    from app.voice.service import finish
    for voice in db.scalars(select(VoiceAttempt).where(VoiceAttempt.tenant_id==shipment.tenant_id,
            VoiceAttempt.conversation_id.in_(conversation_ids),VoiceAttempt.status=="RINGING")):
        conv=db.get(Conversation,voice.conversation_id)
        target=get_shipment(db,shipment.tenant_id,conv.ndr_event.shipment.awb,lock=True)
        finish(db,voice,target,"OPTED_OUT","stop")
    db.execute(update(Conversation).where(Conversation.id.in_(conversation_ids),
                                          Conversation.state.not_in([ConversationState.RTO_CONFIRMED,
                                                                     ConversationState.RESOLVED])).values(
        state=ConversationState.OPTED_OUT))
    db.flush()


def merge_remote(db, shipment, remote, privacy, observed_at):
    """Merge append-only remote timeline; do not roll back newer local snapshots."""
    if remote.awb != shipment.awb:
        raise DomainError("AWB_MISMATCH")
    if shipment.last_synced_at is None or aware(shipment.last_synced_at) <= observed_at:
        shipment.status = remote.status
        shipment.payment_mode = remote.payment_mode
        shipment.cod_amount = remote.cod_amount
        shipment.city = remote.address.city
        shipment.address_ciphertext = privacy.encrypt_json(remote.address.model_dump(mode="json"))
        shipment.next_attempt_date = remote.next_attempt.date.isoformat() if remote.next_attempt else None
        shipment.next_attempt_slot = remote.next_attempt.slot if remote.next_attempt else None
        shipment.last_synced_at = observed_at
    if remote.opted_out:
        suppress_customer(db, shipment)
    existing = set(db.scalars(select(TimelineEvent.remote_fingerprint).where(
        TimelineEvent.tenant_id == shipment.tenant_id, TimelineEvent.shipment_id == shipment.id,
        TimelineEvent.remote_fingerprint.is_not(None))).all())
    counts = {}
    for event in remote.timeline:
        raw = canonical(event.model_dump(mode="json"))
        counts[raw] = counts.get(raw, 0) + 1
        fingerprint = privacy.fingerprint("remote-timeline:" + str(shipment.id), raw + ":" + str(counts[raw]))
        if fingerprint in existing:
            continue
        code = event.event if re.fullmatch(r"[A-Z0-9_]{1,60}", event.event) else "REMOTE_EVENT"
        append_timeline(db, shipment, "TMS_" + code, ciphertext=privacy.encrypt(raw),
                        remote_fingerprint=fingerprint, remote_at=event.at)
        existing.add(fingerprint)


@dataclass
class PollResult:
    pages: int = 0
    received: int = 0
    inserted: int = 0
    conversations_created: int = 0


class TMSService:
    def __init__(self, settings, factory, redis, privacy=None, client_builder=None):
        self.settings, self.factory, self.redis = settings, factory, redis
        self.privacy = privacy or Privacy(settings)
        self.client_builder = client_builder

    def client_for_key(self, api_key, *, background=False):
        fingerprint = self.privacy.fingerprint("tms-key", api_key)
        if self.client_builder:
            return self.client_builder(api_key)
        return TMSClient(self.settings.tms_base_url, api_key,
                         RedisRateLimiter(self.redis, fingerprint, max(1, self.settings.tms_rate_limit - 5) if background else self.settings.tms_rate_limit),
                         attempts=self.settings.tms_retry_attempts,
                         budget=self.settings.tms_request_budget_seconds)

    def client_for_tenant(self, tenant_id, *, background=False):
        with self.factory() as db:
            tenant = get_tenant(db, tenant_id)
            if not tenant.tms_key_ciphertext:
                raise DomainError("TMS_CREDENTIAL_MISSING")
            key = self.privacy.decrypt(tenant.tms_key_ciphertext)
        return self.client_for_key(key, background=background)

    def register_key(self, slug, name, key):
        # Validate before persistence. Key never goes to a model, log, or API response.
        with self.client_for_key(key) as client:
            client.list_ndr(status="open", per_page=1)
        fingerprint = self.privacy.fingerprint("tms-key", key)
        with self.factory.begin() as db:
            other = db.scalar(select(Tenant).where(Tenant.tms_key_fingerprint == fingerprint))
            tenant = db.scalar(select(Tenant).where(Tenant.slug == slug).with_for_update())
            if other and (tenant is None or other.id != tenant.id):
                raise DomainError("KEY_ALREADY_REGISTERED")
            if tenant is None:
                tenant = Tenant(slug=slug, name=name)
                db.add(tenant)
            elif tenant.tms_key_fingerprint and tenant.tms_key_fingerprint != fingerprint:
                # Never attach a tenant to a different dataset accidentally.
                raise DomainError("TENANT_KEY_CHANGE_FORBIDDEN")
            elif not tenant.tms_key_fingerprint:
                if db.scalar(select(Shipment.id).where(Shipment.tenant_id == tenant.id).limit(1)):
                    raise DomainError("TENANT_ALREADY_HAS_LOCAL_DATA")
            tenant.tms_key_ciphertext = self.privacy.encrypt(key)
            tenant.tms_key_fingerprint = fingerprint
            db.flush()
            return tenant.id

    def create_sandbox_tenant(self, slug, name):
        # POST creation has no documented idempotency; never auto-retry.
        with self.factory() as db:
            if db.scalar(select(Tenant.id).where(Tenant.slug == slug)):
                raise DomainError("TENANT_SLUG_EXISTS")
        try:
            with httpx.Client(base_url=self.settings.tms_base_url, timeout=15, follow_redirects=False) as client:
                r = client.post("/v1/sandbox/tenants", json={"name": name})
                if not r.is_success:
                    raise TMSError("TENANT_CREATE_HTTP_" + str(r.status_code), ambiguous=r.status_code >= 500)
                key = r.json()["api_key"]
                if not isinstance(key, str) or not key:
                    raise ValueError()
        except (httpx.RequestError, ValueError, KeyError, TypeError):
            raise TMSError("TENANT_CREATE_UNKNOWN", ambiguous=True) from None
        return self.register_key(slug, name, key)

    def ingest_page(self, tenant_id, data, status, result: PollResult):
        # One short transaction per page, serialized per tenant.
        with self.factory.begin() as db:
            tenant = get_tenant(db, tenant_id, lock=True)
            for item in data:
                existing = db.scalar(select(NDREvent.id).where(NDREvent.tenant_id == tenant_id,
                                                               NDREvent.source_ndr_id == item.ndr_id))
                ndr = ingest_new_ndr(db, tenant, item, self.privacy)
                if ndr.shipment.awb != item.awb:
                    raise DomainError("NDR_ID_CONFLICT")
                result.received += 1
                if not existing: result.inserted += 1
                # Closed feed is authoritative. A stale open page must not reopen.
                if status == "closed":
                    ndr.source_status = "closed"
                    # Closed feed alone does not establish the outcome. Stop new AI work;
                    # leave an active operation for authoritative read-back/reconciliation.
                    if ndr.conversation and ndr.conversation.state in {
                        ConversationState.NEW, ConversationState.AWAITING_CUSTOMER,
                        ConversationState.COLLECTING_DETAILS, ConversationState.AWAITING_CONFIRMATION,
                    }:
                        ndr.conversation.state = ConversationState.HUMAN_HANDOFF
                if ndr.source_status != "closed" and status == "open":
                    conv = db.scalar(select(Conversation).where(Conversation.tenant_id == tenant_id,
                                                                Conversation.ndr_event_id == ndr.id))
                    if not conv:
                        state = ConversationState.OPTED_OUT if ndr.shipment.opted_out else ConversationState.NEW
                        db.add(Conversation(tenant_id=tenant_id, ndr_event_id=ndr.id, state=state,
                                            language=ndr.shipment.preferred_language))
                        db.flush()
                        result.conversations_created += 1

    def poll(self, tenant_id, *, statuses=("open",), max_pages=1000):
        result = PollResult()
        with self.client_for_tenant(tenant_id, background=True) as client:
            for status in statuses:
                for page in client.iter_ndr_pages(status=status, max_pages=max_pages):
                    self.ingest_page(tenant_id, page.data, status, result)
                    result.pages += 1
        return result

    def ingest_awb(self, tenant_id, awb):
        """Start a single shipment without scanning all 2,000 seeded NDRs."""
        result = PollResult()
        with self.client_for_tenant(tenant_id) as client:
            page = client.list_ndr(status="open", awb=awb)
            if not page.data:
                raise DomainError("OPEN_NDR_NOT_FOUND")
            if any(event.awb != awb for event in page.data):
                raise TMSError("TMS_AWB_MISMATCH")
            self.ingest_page(tenant_id, page.data, "open", result)
        return result

    def sync(self, tenant_id, awb):
        observed_at = utcnow()
        with self.client_for_tenant(tenant_id) as client:
            remote = client.shipment(awb)
        with self.factory.begin() as db:
            get_tenant(db, tenant_id, lock=True)
            shipment = get_shipment(db, tenant_id, awb, lock=True)
            merge_remote(db, shipment, remote, self.privacy, observed_at)
            return {"status": shipment.status, "payment_mode": shipment.payment_mode,
                    "opted_out": shipment.opted_out}
