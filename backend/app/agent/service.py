"""Deterministic conversation state machine. Every externally consequential action uses the ledger."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo
import json
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from app.enums import Action, Actor, ConversationState as State, Language, Owner, ReminderState, OperationState, Reason
from app.models import Conversation, Message, NDREvent, Reminder, Shipment, Tenant, TMSOperation, CustomerChatAccess
from app.agent.intent import Intent, Parsed, parse_turn, project_features
from app.knowledge.retrieval import customer_answer
from app.agent import templates
from app.brand.policy import policy_for, style, options, HANDOFF, ALL_ACTIONS
from app.voice.service import cancel_for_conversation
from app.tms.contracts import validate_payload
from app.tms.pincode import check_pincode
from app.tms.errors import DomainError, TMSError
from app.tms.operations import OperationService, get_conversation
from app.tms.service import append_timeline, get_shipment, get_tenant, utcnow, aware

TERMINAL={State.OPTED_OUT,State.CLOSED_POLITELY,State.RESOLVED,State.RTO_CONFIRMED}
INTENT_ACTION={Intent.REATTEMPT:Action.REATTEMPT,Intent.ADDRESS:Action.ADDRESS_UPDATE,
               Intent.PREPAID:Action.PREPAID,Intent.RTO:Action.RTO}


def ist_today():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


def message(db, conv, ship, actor, text, privacy, code=None, client_message_id=None):
    # All callers hold tenant / shipment lock; no plaintext message logs.
    last=db.scalar(select(func.max(Message.sequence)).where(Message.tenant_id==conv.tenant_id,
                                                          Message.conversation_id==conv.id)) or 0
    db.add(Message(tenant_id=conv.tenant_id,conversation_id=conv.id,sequence=last+1,actor=actor,
                   body_ciphertext=privacy.encrypt(text),client_message_id=client_message_id))
    db.flush()
    append_timeline(db,ship,{Actor.CUSTOMER:"CUSTOMER_MESSAGE",Actor.HUMAN:"HUMAN_MESSAGE",Actor.AGENT:"AGENT_MESSAGE"}.get(actor,"CHAT_MESSAGE"),code,actor=actor)


@dataclass
class Snapshot:
    tenant_id: UUID
    state: State
    owner: Owner
    version: int
    language: Language
    reason: object
    pending: dict
    opted_out: bool


class AgentService:
    def __init__(self,tms,classifier=None,today_provider=ist_today,now_provider=utcnow):
        self.tms=tms
        self.factory=tms.factory
        self.privacy=tms.privacy
        self.classifier=classifier
        self.today=today_provider
        self.now=now_provider
        self.ops=OperationService(tms,today_provider=today_provider)

    def _pending(self,conv):
        return json.loads(self.privacy.decrypt(conv.pending_action_ciphertext)) if conv.pending_action_ciphertext else {}

    def _reply(self,db,conv,ship,key,**fields):
        lang=conv.language or Language.EN
        policy=policy_for(db,conv.tenant_id,ship.brand)
        if key in {"clarify","redirect"} and policy.actions!=ALL_ACTIONS:
            reply=options(policy,lang)
        elif key=="no_promise" and policy.actions!=ALL_ACTIONS:
            # Keep the explicit commercial refusal but do not advertise blocked actions.
            reply=templates.render(key,lang).split({"en":". ","hinglish":". ","hi":"। ","ta":". "}[lang])[0]+("।" if lang==Language.HI else ".")
        else: reply=templates.render(key,lang,**fields)
        reply=style(policy,reply,lang,safety=key in {"stop","abuse","no_promise","handoff","unverified"})
        message(db,conv,ship,Actor.AGENT,reply,self.privacy,key)
        return [reply]

    def _policy_handoff(self,db,conv,ship,code,*,notify=True):
        conv.state=State.HUMAN_HANDOFF
        conv.owner=Owner.HUMAN
        conv.pending_action_ciphertext=None
        conv.version+=1
        conv.last_behavior=code
        self._cancel_reminder(db,conv)
        append_timeline(db,ship,"HUMAN_HANDOFF",code)
        if not notify: return []
        text=HANDOFF[conv.language or Language.EN]
        message(db,conv,ship,Actor.AGENT,text,self.privacy,code)
        return [text]

    def _cancel_reminder(self,db,conv):
        reminder=db.scalar(select(Reminder).where(Reminder.tenant_id==conv.tenant_id,Reminder.conversation_id==conv.id))
        if reminder and reminder.state in {ReminderState.PENDING,ReminderState.SENT}:
            reminder.state=ReminderState.CANCELLED

    def _resolve_key(self,key):
        fingerprint=self.privacy.fingerprint("tms-key",key)
        with self.factory() as db:
            found=db.scalar(select(Tenant.id).where(Tenant.tms_key_fingerprint==fingerprint))
        if found: return found
        try:
            return self.tms.register_key("eval-"+fingerprint[:40],"Evaluation sandbox",key)
        except (IntegrityError,DomainError):
            # Concurrent start calls with the same key may race registration.
            with self.factory() as db:
                found=db.scalar(select(Tenant.id).where(Tenant.tms_key_fingerprint==fingerprint))
            if found: return found
            raise

    def start_eval(self,awb,key):
        tenant_id=self._resolve_key(key)
        # Critical: read requested NDR from this key's sandbox, not local fixture IDs.
        try:
            self.tms.ingest_awb(tenant_id,awb)
        except DomainError as exc:
            if exc.code!="OPEN_NDR_NOT_FOUND": raise
            # The same start may be replayed after a verified closure.
            with self.factory() as db:
                old=db.scalar(select(Conversation).join(NDREvent,NDREvent.id==Conversation.ndr_event_id)
                    .join(Shipment,Shipment.id==NDREvent.shipment_id)
                    .where(Conversation.tenant_id==tenant_id,Conversation.eval_access.is_(True),Shipment.awb==awb)
                    .order_by(NDREvent.attempted_at.desc()))
                if old and old.state in TERMINAL:
                    return old.id,[]
            raise
        # Check authoritative remote opt-out and shipment details before outreach.
        self.tms.sync(tenant_id,awb)
        with self.factory() as db:
            conv=db.scalar(select(Conversation).join(NDREvent,NDREvent.id==Conversation.ndr_event_id)
                .join(Shipment,Shipment.id==NDREvent.shipment_id)
                .where(Conversation.tenant_id==tenant_id,Shipment.awb==awb,NDREvent.source_status=="open")
                .order_by(NDREvent.attempted_at.desc(),NDREvent.id))
            if not conv: raise DomainError("OPEN_NDR_NOT_FOUND")
            cid=conv.id
        return cid,self.start_existing(tenant_id,cid,eval_access=True)

    def start_existing(self,tenant_id,cid,*,eval_access=False):
        with self.factory.begin() as db:
            get_tenant(db,tenant_id,lock=True)
            conv=get_conversation(db,tenant_id,cid,lock=True)
            ship=get_shipment(db,tenant_id,conv.ndr_event.shipment.awb,lock=True)
            if eval_access: conv.eval_access=True
            if ship.opted_out or conv.state in TERMINAL or conv.owner==Owner.HUMAN or conv.ndr_event.source_status=="closed":
                return []
            policy=policy_for(db,tenant_id,ship.brand)
            if not policy.speaks(conv.language):
                # A disabled brand or unsupported initial language must not initiate outreach.
                return self._policy_handoff(db,conv,ship,"brand_automation_blocked",notify=False)
            if not any(policy.permits(a) for a in INTENT_ACTION.values()):
                return self._policy_handoff(db,conv,ship,"brand_no_actions",notify=False)
            if conv.contacted_at:
                # Retransmit the initial response only when no customer turn has arrived.
                if conv.state==State.AWAITING_CUSTOMER and not db.scalar(select(Message.id).where(
                      Message.conversation_id==cid,Message.actor==Actor.CUSTOMER).limit(1)):
                    initial=db.scalar(select(Message).where(Message.conversation_id==cid,Message.actor==Actor.AGENT).order_by(Message.sequence))
                    return [self.privacy.decrypt(initial.body_ciphertext)] if initial else []
                return []
            reply=templates.intro(conv.ndr_event.reason_code,conv.language) if policy.actions==ALL_ACTIONS else options(policy,conv.language)
            conv.language=conv.language or Language.EN
            reply=style(policy,reply,conv.language,opening=True)
            conv.contacted_at=self.now()
            conv.state=State.AWAITING_CUSTOMER
            conv.last_behavior="contacted"
            message(db,conv,ship,Actor.AGENT,reply,self.privacy,"initial_contact")
            if not db.scalar(select(Reminder.id).where(Reminder.conversation_id==cid,Reminder.tenant_id==tenant_id)):
                db.add(Reminder(tenant_id=tenant_id,conversation_id=cid,due_at=self.now()+timedelta(
                    seconds=self.tms.settings.reminder_after_seconds),state=ReminderState.PENDING))
            return [reply]

    def _snapshot(self,cid,eval_only):
        with self.factory() as db:
            stmt=select(Conversation).where(Conversation.id==cid)
            if eval_only: stmt=stmt.where(Conversation.eval_access.is_(True))
            conv=db.scalar(stmt)
            if not conv: raise DomainError("CONVERSATION_NOT_FOUND")
            return Snapshot(conv.tenant_id,conv.state,conv.owner,conv.version,conv.language or Language.EN,
                            conv.ndr_event.reason_code,self._pending(conv),conv.ndr_event.shipment.opted_out)

    def handle(self,cid,text,*,eval_only=False,client_message_id=None,expected_version=None,access_digest=None):
        snapshot=self._snapshot(cid,eval_only)
        if snapshot.opted_out or snapshot.state==State.OPTED_OUT: return []
        parsed=parse_turn(text,self.today(),snapshot.language,snapshot.pending)
        if self.classifier is not None and parsed.intent==Intent.UNKNOWN and snapshot.owner==Owner.AGENT and snapshot.state not in TERMINAL:
            suggestion=self.classifier.classify(project_features(text),snapshot.reason,snapshot.state,parsed.language)
            # A model cannot confirm, stop, override safety, or invent payload fields.
            if suggestion in {Intent.REATTEMPT,Intent.ADDRESS,Intent.PREPAID,Intent.RTO,Intent.REDIRECT}:
                parsed=Parsed(suggestion,parsed.language)
        faq=customer_answer(text) if parsed.intent not in {Intent.STOP,Intent.ABUSE,Intent.NO_PROMISE,Intent.CONFIRM,Intent.DENY,Intent.RTO} else None
        pin=parsed.fields.get("pincode") if parsed.intent==Intent.ADDRESS and faq is None else None
        pin_ok=None
        if pin and snapshot.owner==Owner.AGENT and snapshot.state not in TERMINAL:
            status=check_pincode(self.tms,snapshot.tenant_id,pin)
            pin_ok=None if status=="unavailable" else status=="serviceable"
        elif pin:
            pin_ok=False
        op_id=None; action=None; payload=None; stop_reply=[]
        tenant_id=snapshot.tenant_id
        with self.factory.begin() as db:
            get_tenant(db,tenant_id,lock=True)
            conv=get_conversation(db,tenant_id,cid,lock=True)
            ship=get_shipment(db,tenant_id,conv.ndr_event.shipment.awb,lock=True)
            if eval_only and not conv.eval_access: raise DomainError("CONVERSATION_NOT_FOUND")
            if access_digest:
                access=db.scalar(select(CustomerChatAccess).where(CustomerChatAccess.tenant_id==tenant_id,
                    CustomerChatAccess.conversation_id==cid,CustomerChatAccess.token_digest==access_digest))
                if not access or access.revoked_at or aware(access.expires_at)<=utcnow():
                    raise DomainError("CUSTOMER_ACCESS_INVALID")
            if client_message_id:
                prior=db.scalar(select(Message).where(Message.tenant_id==tenant_id,
                    Message.conversation_id==cid,Message.client_message_id==client_message_id))
                if prior:
                    if self.privacy.decrypt(prior.body_ciphertext)!=text:
                        raise DomainError("MESSAGE_ID_CONFLICT")
                    return []
            if access_digest and expected_version is None:
                raise DomainError("STALE_PROPOSAL")
            if expected_version is not None and conv.version!=expected_version and parsed.intent!=Intent.STOP:
                raise DomainError("STALE_PROPOSAL")
            if ship.opted_out or conv.state==State.OPTED_OUT: return []
            if parsed.intent!=Intent.STOP and conv.owner==Owner.AGENT and snapshot.owner!=conv.owner:
                raise DomainError("STALE_PROPOSAL")
            if parsed.intent!=Intent.STOP and conv.owner==Owner.AGENT and conv.version!=snapshot.version:
                raise DomainError("STALE_PROPOSAL")
            if conv.state==State.CLOSED_POLITELY and parsed.intent!=Intent.STOP: return []
            conv.language=parsed.language or conv.language or Language.EN
            message(db,conv,ship,Actor.CUSTOMER,text,self.privacy,"customer_turn",client_message_id)
            cancel_for_conversation(db,conv,ship,"stop" if parsed.intent==Intent.STOP else "chat_reply")
            self._cancel_reminder(db,conv)
            # STOP outranks all terminal states, human ownership or pending operations.
            if parsed.intent==Intent.STOP:
                action=Action.OPT_OUT; payload={}
                op_id=self.ops.prepare_in_transaction(db,tenant_id,cid,action,conv.version,payload,confirmed=False)
                conv.state=State.OPTED_OUT
                conv.pending_action_ciphertext=None
                conv.last_behavior="opt_out"
                stop_reply=self._reply(db,conv,ship,"stop")
            elif conv.owner==Owner.HUMAN or conv.state==State.HUMAN_HANDOFF:
                return []
            elif conv.state in {State.RESOLVED,State.RTO_CONFIRMED}:
                return self._reply(db,conv,ship,"already")
            elif parsed.intent==Intent.ABUSE:
                conv.state=State.CLOSED_POLITELY; conv.owner=Owner.HUMAN
                conv.pending_action_ciphertext=None; conv.version+=1; conv.last_behavior="close_politely"
                conv.resolved_at=self.now()
                return self._reply(db,conv,ship,"abuse")
            elif not policy_for(db,tenant_id,ship.brand).speaks(Language(faq.language) if faq else conv.language):
                return self._policy_handoff(db,conv,ship,"brand_language_or_automation_blocked")
            elif conv.state==State.EXECUTING_ACTION:
                # Do not create new actions while a confirmed operation is uncertain.
                return self._reply(db,conv,ship,"checking")
            elif parsed.intent==Intent.NO_PROMISE:
                conv.last_behavior="no_promise"
                conv.pending_action_ciphertext=None; conv.version+=1; conv.state=State.COLLECTING_DETAILS
                return self._reply(db,conv,ship,"no_promise")
            elif faq and conv.state in {State.AWAITING_CUSTOMER,State.COLLECTING_DETAILS,State.AWAITING_CONFIRMATION}:
                policy=policy_for(db,tenant_id,ship.brand)
                conv.language=Language(faq.language)
                # A policy about a disabled delivery option cannot advertise it.
                required={"delivery_window":Action.REATTEMPT,"pincode":Action.ADDRESS_UPDATE}.get(faq.topic)
                if required is not None and not policy.permits(required):
                    return self._reply(db,conv,ship,"clarify")
                reply=style(policy,faq.body,conv.language)+f" [{faq.source}]"
                conv.last_behavior="knowledge_faq"
                message(db,conv,ship,Actor.AGENT,reply,self.privacy,"knowledge_"+faq.topic)
                return [reply]
            elif parsed.intent==Intent.REDIRECT:
                conv.last_behavior="redirect"
                return self._reply(db,conv,ship,"redirect")
            elif parsed.intent==Intent.DENY:
                conv.pending_action_ciphertext=None; conv.version+=1; conv.state=State.COLLECTING_DETAILS
                conv.last_behavior="declined"
                return self._reply(db,conv,ship,"declined")
            elif parsed.intent==Intent.CONFIRM:
                pending=self._pending(conv)
                # Prevent stale confirmation when another concurrent turn changed proposal.
                if conv.version!=snapshot.version:
                    return self._reply(db,conv,ship,"clarify")
                if not pending and conv.state==State.AWAITING_CUSTOMER:
                    reason=conv.ndr_event.reason_code
                    if reason in {Reason.UNREACHABLE,Reason.FUTURE_DELIVERY}:
                        return self._collect_or_propose(db,conv,ship,Parsed(Intent.REATTEMPT,conv.language),None)
                    if reason==Reason.ADDRESS:
                        return self._collect_or_propose(db,conv,ship,Parsed(Intent.ADDRESS,conv.language),None)
                if not pending or conv.state!=State.AWAITING_CONFIRMATION:
                    return self._reply(db,conv,ship,"clarify")
                action=Action(pending["action"]); payload=pending["fields"]
                if not policy_for(db,tenant_id,ship.brand).permits(action):
                    return self._policy_handoff(db,conv,ship,"brand_action_blocked")
                try:
                    # Nested transaction protects the outer conversation log if staging fails.
                    with db.begin_nested():
                        op_id=self.ops.prepare_in_transaction(db,tenant_id,cid,action,conv.version,payload,confirmed=True)
                except DomainError as exc:
                    conv.pending_action_ciphertext=None
                    conv.version+=1
                    if exc.code=="INVALID_REATTEMPT_DATE":
                        conv.state=State.COLLECTING_DETAILS; conv.last_behavior="invalid_date"
                        return self._reply(db,conv,ship,"bad_date")
                    conv.state=State.HUMAN_HANDOFF; conv.last_behavior="handoff"
                    return self._reply(db,conv,ship,"handoff")
                conv.last_behavior="executing"
            elif parsed.intent in INTENT_ACTION:
                return self._collect_or_propose(db,conv,ship,parsed,pin_ok)
            else:
                conv.last_behavior="clarify"
                pending=self._pending(conv)
                # Re-present pending details rather than treating vague agreement as confirmation.
                if conv.state==State.AWAITING_CONFIRMATION and pending:
                    policy=policy_for(db,tenant_id,ship.brand)
                    if not policy.permits(Action(pending["action"])):
                        return self._policy_handoff(db,conv,ship,"brand_action_blocked")
                    reply=style(policy,templates.confirm(Action(pending["action"]),pending["fields"],conv.language),conv.language)
                    message(db,conv,ship,Actor.AGENT,reply,self.privacy,"confirm_repeat")
                    return [reply]
                return self._reply(db,conv,ship,"clarify")
        # SQL transaction is committed: operation, message, state, key and payload durable.
        if not op_id: return stop_reply
        result=self.ops.execute(tenant_id,op_id)
        if action==Action.OPT_OUT:
            # Local suppression committed even if write-back is UNKNOWN. No second reply.
            return stop_reply
        with self.factory.begin() as db:
            get_tenant(db,tenant_id,lock=True)
            conv=get_conversation(db,tenant_id,cid,lock=True)
            ship=get_shipment(db,tenant_id,conv.ndr_event.shipment.awb,lock=True)
            if ship.opted_out or conv.state==State.OPTED_OUT or conv.owner==Owner.HUMAN: return []
            if not policy_for(db,tenant_id,ship.brand).speaks(conv.language): return []
            if result["state"]==OperationState.SUCCEEDED.value:
                conv.pending_action_ciphertext=None; conv.last_behavior=action.value
                reply=style(policy_for(db,tenant_id,ship.brand),templates.success(action,payload,conv.language),conv.language)
                message(db,conv,ship,Actor.AGENT,reply,self.privacy,"verified_"+action.value)
                return [reply]
            conv.last_behavior="unverified"
            return self._reply(db,conv,ship,"unverified")

    def _collect_or_propose(self,db,conv,ship,parsed,pin_ok):
        action=INTENT_ACTION[parsed.intent]
        policy=policy_for(db,conv.tenant_id,ship.brand)
        if not policy.permits(action):
            return self._policy_handoff(db,conv,ship,"brand_action_blocked")
        pending=self._pending(conv)
        fields=dict(pending.get("fields",{})) if pending.get("action")==action.value else {}
        pin_validated=pending.get("pin_ok",False) if pending.get("action")==action.value else False
        fields.update(parsed.fields)
        if action==Action.RTO: fields={"reason":"Customer confirmed parcel refusal"}
        elif action==Action.PREPAID: fields={"mode":"prepaid"}
        elif action==Action.ADDRESS_UPDATE: fields.setdefault("city",ship.city)
        conv.version+=1
        conv.state=State.COLLECTING_DETAILS
        def save():
            conv.pending_action_ciphertext=self.privacy.encrypt_json({"action":action.value,"fields":fields,"pin_ok":pin_validated})
        if action==Action.REATTEMPT:
            if parsed.invalid_date:
                fields.pop("date",None); save(); conv.last_behavior="invalid_date"
                return self._reply(db,conv,ship,"bad_date")
            if "date" in fields:
                from datetime import date
                chosen=date.fromisoformat(fields["date"])
                if not self.today()<=chosen<=self.today()+timedelta(days=3) or chosen.weekday()==6:
                    fields.pop("date",None); save(); conv.last_behavior="invalid_date"
                    return self._reply(db,conv,ship,"bad_date")
            if "date" not in fields:
                save(); conv.last_behavior="collecting"
                return self._reply(db,conv,ship,"ask_date")
            if "slot" not in fields:
                save(); conv.last_behavior="collecting"
                return self._reply(db,conv,ship,"ask_slot")
        if action==Action.ADDRESS_UPDATE:
            if "pincode" in parsed.fields:
                pin_validated=pin_ok is True
                if pin_ok is not True:
                    fields.pop("pincode",None); save()
                    conv.last_behavior="invalid_pincode" if pin_ok is False else "pincode_unavailable"
                    return self._reply(db,conv,ship,"bad_pin" if pin_ok is False else "pin_unavailable")
            for field,key in (("line1","ask_line"),("landmark","ask_land"),("pincode","ask_pin")):
                if not fields.get(field) or (field=="pincode" and not pin_validated):
                    save(); conv.last_behavior="collecting"
                    return self._reply(db,conv,ship,key)
        try:
            fields=validate_payload(action,fields,today=self.today())
        except DomainError:
            save(); conv.last_behavior="clarify"
            return self._reply(db,conv,ship,"clarify")
        save()
        conv.state=State.AWAITING_CONFIRMATION
        conv.last_behavior="awaiting_confirmation"
        reply=style(policy,templates.confirm(action,fields,conv.language),conv.language)
        message(db,conv,ship,Actor.AGENT,reply,self.privacy,"confirm_"+action.value)
        return [reply]
