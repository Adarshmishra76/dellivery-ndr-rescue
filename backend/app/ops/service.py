"""Ownership transitions under the same tenant/conversation locks as the agent."""
from uuid import UUID
from sqlalchemy import select
from app.agent.intent import has,normalize,NO_PROMISE
from app.agent.service import message
from app.agent.templates import intro
from app.brand.policy import policy_for,style,options,ALL_ACTIONS
from app.voice.service import cancel_for_conversation
from app.enums import Action,Actor,ConversationState as State,Language,Owner
from app.models import Conversation,Message,NDREvent,TMSOperation
from app.tms.errors import DomainError
from app.tms.operations import ACTIVE,get_conversation
from app.tms.service import append_timeline,get_shipment,get_tenant,utcnow

TERMINAL={State.OPTED_OUT,State.CLOSED_POLITELY,State.RESOLVED,State.RTO_CONFIRMED}
RESOLUTION={Action.REATTEMPT,Action.ADDRESS_UPDATE,Action.PREPAID,Action.RTO}
RESUME_TEXT={
 Language.EN:"Delivery assistance has resumed. Please tell us how we can help with your delivery. We'll confirm any changes with you.",
 Language.HINGLISH:"Delivery assistance phir se shuru hai. Batayein delivery mein kaise madad karein. Badlav se pehle confirm karenge.",
 Language.HI:"डिलीवरी सहायता फिर से शुरू है। बताएं हम कैसे मदद करें। किसी भी बदलाव से पहले आपकी पुष्टि लेंगे।",
 Language.TA:"டெலிவரி உதவி மீண்டும் தொடங்கியது. எப்படி உதவ வேண்டும் என்று தெரிவிக்கவும். மாற்றத்திற்கு முன் உங்களிடம் உறுதி பெறுவோம்.",
}


def active_for_shipment(db,tid,shipment_id):
    return db.scalar(select(TMSOperation.id).join(Conversation,Conversation.id==TMSOperation.conversation_id)
        .join(NDREvent,NDREvent.id==Conversation.ndr_event_id).where(TMSOperation.tenant_id==tid,
        NDREvent.shipment_id==shipment_id,TMSOperation.state.in_(ACTIVE)).limit(1)) is not None


def status(conv,ship,active):
    return {"conversation_id":str(conv.id),"owner":conv.owner,"state":conv.state,
            "version":conv.version,"active_operation":active,"opted_out":ship.opted_out}


def transition(agent,tid,cid,action,expected_version):
    with agent.factory.begin() as db:
        get_tenant(db,tid,lock=True)
        conv=get_conversation(db,tid,cid,lock=True)
        ship=get_shipment(db,tid,conv.ndr_event.shipment.awb,lock=True)
        active=active_for_shipment(db,tid,ship.id)
        if ship.opted_out or conv.state in TERMINAL: raise DomainError("CONVERSATION_TERMINAL")
        if conv.version!=expected_version: raise DomainError("STALE_PROPOSAL")
        if action=="takeover":
            if conv.owner==Owner.HUMAN: return status(conv,ship,active)
            # Do not cancel or fabricate the result of any in-flight TMS mutation.
            conv.owner=Owner.HUMAN;conv.state=State.HUMAN_HANDOFF
            conv.version+=1;conv.pending_action_ciphertext=None;conv.last_behavior="human_takeover"
            agent._cancel_reminder(db,conv)
            cancel_for_conversation(db,conv,ship,"handoff")
            append_timeline(db,ship,"HUMAN_TAKEOVER","active_operation" if active else "operator")
        elif action=="resume":
            if conv.owner!=Owner.HUMAN: raise DomainError("HUMAN_OWNERSHIP_REQUIRED")
            if active: raise DomainError("UNRESOLVED_OPERATION_EXISTS")
            # A confirmed write may have finished during takeover. Never reopen it.
            if conv.outcome in RESOLUTION and conv.resolved_at:
                conv.state=State.RTO_CONFIRMED if conv.outcome==Action.RTO else State.RESOLVED
                conv.owner=Owner.AGENT;conv.version+=1
                conv.pending_action_ciphertext=None;conv.last_behavior="verified_before_resume"
                append_timeline(db,ship,"HUMAN_REVIEW_COMPLETED","verified_outcome")
                return status(conv,ship,active)
            if conv.ndr_event.source_status=="closed" or ship.status=="RTO_CONFIRMED":
                raise DomainError("NDR_ALREADY_CLOSED")
            policy=policy_for(db,tid,ship.brand)
            if not policy.speaks(conv.language) or not (policy.actions-{Action.OPT_OUT.value}):
                raise DomainError("BRAND_POLICY_BLOCKED")
            conv.owner=Owner.AGENT;conv.version+=1;conv.pending_action_ciphertext=None
            agent._cancel_reminder(db,conv)
            conv.state=State.AWAITING_CUSTOMER;conv.last_behavior="agent_resumed"
            lang=conv.language or Language.EN
            text=RESUME_TEXT[lang] if conv.contacted_at else (intro(conv.ndr_event.reason_code,lang) if policy.actions==ALL_ACTIONS else options(policy,lang))
            text=style(policy,text,lang,opening=not conv.contacted_at)
            if not conv.contacted_at: conv.contacted_at=utcnow()
            message(db,conv,ship,Actor.AGENT,text,agent.privacy,"agent_resumed")
            append_timeline(db,ship,"AGENT_RESUMED","new_confirmation_required")
        else:
            raise DomainError("INVALID_OWNERSHIP_ACTION")
        return status(conv,ship,active)


def human_reply(agent,tid,cid,version,client_id,text):
    with agent.factory.begin() as db:
        get_tenant(db,tid,lock=True)
        conv=get_conversation(db,tid,cid,lock=True)
        ship=get_shipment(db,tid,conv.ndr_event.shipment.awb,lock=True)
        old=db.scalar(select(Message).where(Message.tenant_id==tid,Message.conversation_id==cid,
            Message.client_message_id==client_id))
        if old:
            if old.actor!=Actor.HUMAN or agent.privacy.decrypt(old.body_ciphertext)!=text:
                raise DomainError("MESSAGE_ID_CONFLICT")
            return {"accepted":True,"duplicate":True}
        if conv.owner!=Owner.HUMAN: raise DomainError("HUMAN_OWNERSHIP_REQUIRED")
        if conv.version!=version: raise DomainError("STALE_PROPOSAL")
        if ship.opted_out or conv.state in TERMINAL: raise DomainError("CONVERSATION_TERMINAL")
        if not text.strip(): raise DomainError("EMPTY_MESSAGE")
        # Operator chat is not a TMS action route. Block refund/discount claims conservatively.
        if has(normalize(text),NO_PROMISE): raise DomainError("COMMERCIAL_PROMISE_NOT_ALLOWED")
        agent._cancel_reminder(db,conv)
        if not conv.contacted_at: conv.contacted_at=utcnow()
        message(db,conv,ship,Actor.HUMAN,text,agent.privacy,"operator_reply",client_id)
        conv.last_behavior="human_reply"
        return {"accepted":True,"duplicate":False}
