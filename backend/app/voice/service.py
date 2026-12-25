"""Durable, consent-scoped virtual outbound invitation. No telephony or speech collection."""
from datetime import timedelta
from sqlalchemy import select
from app.enums import Actor,ConversationState as State,Language,Owner
from app.models import CustomerChatAccess,Conversation,Message,VoiceAttempt
from app.brand.policy import policy_for
from app.tms.service import aware,utcnow,get_tenant,get_shipment,append_timeline
from app.tms.operations import get_conversation
from app.tms.errors import DomainError

PROMPTS={
 "en":"Hello. This is a simulated Dellivery support call. Choose continue chat, speak to an operator, or stop messages. No delivery changes are made on this call.",
 "hinglish":"Namaste. Yeh Dellivery support ki simulated call hai. Chat continue karein, operator se baat karein ya messages band karein. Is call se delivery mein badlav nahi hoga.",
 "hi":"नमस्ते। यह डेलिवरी सहायता की डेमो कॉल है। चैट जारी रखें, ऑपरेटर की मदद लें या संदेश बंद करें। इस कॉल से डिलीवरी में कोई बदलाव नहीं होगा।",
 "ta":"வணக்கம். இது டெலிவரி உதவியின் சோதனை அழைப்பு. உரையாடலைத் தொடரவும், மனித உதவியைத் தேர்வு செய்யவும் அல்லது செய்திகளை நிறுத்தவும். இந்த அழைப்பால் டெலிவரியில் மாற்றம் செய்யப்படாது.",
}
CHOICES={
 "en":("Continue chat","Speak to an operator","Stop messages","Please share your delivery preference. We will confirm changes with you."),
 "hinglish":("Chat continue karein","Operator se baat karein","Messages band karein","Delivery ki preference batayein. Badlav se pehle confirm karenge."),
 "hi":("चैट जारी रखें","ऑपरेटर की मदद लें","संदेश बंद करें","डिलीवरी की पसंद बताएं। बदलाव से पहले आपकी पुष्टि लेंगे।"),
 "ta":("உரையாடலைத் தொடரவும்","மனித உதவி பெறவும்","செய்திகளை நிறுத்தவும்","உங்கள் டெலிவரி விருப்பத்தை தெரிவிக்கவும். மாற்றத்திற்கு முன் உறுதி பெறுவோம்."),
}


def access_active(db,conv,now):
    row=db.scalar(select(CustomerChatAccess).where(CustomerChatAccess.tenant_id==conv.tenant_id,
        CustomerChatAccess.conversation_id==conv.id))
    return bool(row and not row.revoked_at and aware(row.expires_at)>now)


def eligible(db,conv,ship,now):
    policy=policy_for(db,conv.tenant_id,ship.brand)
    return (conv.owner==Owner.AGENT and conv.state==State.AWAITING_CUSTOMER and bool(conv.contacted_at)
        and not ship.opted_out and conv.ndr_event.source_status=="open"
        and policy.speaks(conv.language) and bool(policy.actions-{"opt_out"})
        and access_active(db,conv,now)
        and not db.scalar(select(Message.id).where(Message.tenant_id==conv.tenant_id,
            Message.conversation_id==conv.id,Message.actor==Actor.CUSTOMER).limit(1)))


def invite(db,service,conv,ship,now):
    # Caller holds tenant/conversation/shipment locks; only invoked after one reminder.
    if not service.tms.settings.enable_voice_sandbox or not eligible(db,conv,ship,now):return False
    if db.scalar(select(VoiceAttempt.id).where(VoiceAttempt.tenant_id==conv.tenant_id,VoiceAttempt.conversation_id==conv.id)):
        return False
    row=VoiceAttempt(tenant_id=conv.tenant_id,conversation_id=conv.id,language=(conv.language or Language.EN).value,
        status="RINGING",expires_at=now+timedelta(seconds=service.tms.settings.voice_sandbox_expiry_seconds))
    db.add(row);db.flush()
    conv.last_behavior="voice_sandbox_ringing"
    append_timeline(db,ship,"VOICE_SANDBOX_QUEUED","virtual_call")
    return True


def finish(db,row,ship,status,outcome,now=None):
    if row.status!="RINGING":return False
    row.status=status;row.outcome=outcome;row.finished_at=now or utcnow()
    append_timeline(db,ship,"VOICE_SANDBOX_"+status,outcome)
    return True


def cancel_for_conversation(db,conv,ship,outcome):
    row=db.scalar(select(VoiceAttempt).where(VoiceAttempt.tenant_id==conv.tenant_id,
        VoiceAttempt.conversation_id==conv.id,VoiceAttempt.status=="RINGING"))
    return bool(row and finish(db,row,ship,"OPTED_OUT" if outcome=="stop" else "CANCELLED",outcome))


def sweep(service,now=None,limit=100):
    now=now or utcnow()
    with service.factory() as db:
        ids=list(db.execute(select(VoiceAttempt.tenant_id,VoiceAttempt.conversation_id,VoiceAttempt.id)
            .where(VoiceAttempt.status=="RINGING").order_by(VoiceAttempt.expires_at).limit(limit)))
    count=0
    for tid,cid,rid in ids:
        with service.factory.begin() as db:
            get_tenant(db,tid,lock=True);conv=get_conversation(db,tid,cid,lock=True)
            ship=get_shipment(db,tid,conv.ndr_event.shipment.awb,lock=True)
            row=db.scalar(select(VoiceAttempt).where(VoiceAttempt.id==rid,VoiceAttempt.tenant_id==tid).with_for_update())
            if not row or row.status!="RINGING":continue
            if not service.tms.settings.enable_voice_sandbox:
                finish(db,row,ship,"CANCELLED","disabled",now)
            elif ship.opted_out or conv.state==State.OPTED_OUT:
                finish(db,row,ship,"OPTED_OUT","stop",now)
            elif conv.owner!=Owner.AGENT:
                finish(db,row,ship,"CANCELLED","handoff",now)
            elif not eligible(db,conv,ship,now):
                finish(db,row,ship,"CANCELLED","access_revoked" if not access_active(db,conv,now) else "closed",now)
            elif aware(row.expires_at)<=now:
                finish(db,row,ship,"EXPIRED","no_answer",now)
            else:continue
            if (conv.owner==Owner.AGENT and conv.state==State.AWAITING_CUSTOMER and not ship.opted_out and
                not db.scalar(select(Message.id).where(Message.tenant_id==tid,Message.conversation_id==cid,Message.actor==Actor.CUSTOMER).limit(1))):
                conv.owner=Owner.HUMAN;conv.state=State.HUMAN_HANDOFF;conv.version+=1;conv.last_behavior="voice_no_answer"
                append_timeline(db,ship,"HUMAN_HANDOFF","voice_no_answer")
            count+=1
    return count


def public_invitation(db,conv,ship,settings,now):
    if not settings.enable_voice_sandbox:return None
    row=db.scalar(select(VoiceAttempt).where(VoiceAttempt.tenant_id==conv.tenant_id,
        VoiceAttempt.conversation_id==conv.id,VoiceAttempt.status=="RINGING"))
    if not row or aware(row.expires_at)<=now or not eligible(db,conv,ship,now):return None
    lang=row.language if row.language in PROMPTS else "en"
    return {"id":str(row.id),"language":lang,"status":"RINGING","expires_at":aware(row.expires_at).isoformat(),
            "prompt":PROMPTS[lang],"choices":dict(zip(("continue_chat","human","stop"),CHOICES[lang][:3])),
            "expected_version":conv.version,"mode":"virtual_sandbox"}


def respond(service,digest,call_id,action,expected_version):
    from app.agent.service import message
    from app.customer.routes import authorized
    # Read initial scope; authorize again inside tenant lock for mutating choices.
    with service.factory() as db:
        access=authorized(db,digest);tid=access.tenant_id;cid=access.conversation_id
        if not db.scalar(select(VoiceAttempt.id).where(VoiceAttempt.id==call_id,
                    VoiceAttempt.tenant_id==tid,VoiceAttempt.conversation_id==cid)):
            raise DomainError("VOICE_ATTEMPT_NOT_FOUND")
    if action=="stop":
        # STOP uses actual agent suppression + durable OPT_OUT. It remains valid
        # for this authorized case even if the virtual call already expired.
        service.handle(cid,"STOP",client_message_id=call_id,expected_version=expected_version,access_digest=digest)
        return {"accepted":True,"outcome":"stop"}
    with service.factory.begin() as db:
        get_tenant(db,tid,lock=True); access=authorized(db,digest)
        if access.conversation_id!=cid or access.tenant_id!=tid:raise DomainError("VOICE_ATTEMPT_NOT_FOUND")
        conv=get_conversation(db,tid,cid,lock=True);ship=get_shipment(db,tid,conv.ndr_event.shipment.awb,lock=True)
        row=db.scalar(select(VoiceAttempt).where(VoiceAttempt.id==call_id,VoiceAttempt.tenant_id==tid,
            VoiceAttempt.conversation_id==cid).with_for_update())
        if not row:raise DomainError("VOICE_ATTEMPT_NOT_FOUND")
        if row.status=="ANSWERED" and row.outcome==action:return {"accepted":True,"outcome":action}
        now=utcnow()
        if not service.tms.settings.enable_voice_sandbox or row.status!="RINGING" or aware(row.expires_at)<=now or not eligible(db,conv,ship,now):
            raise DomainError("VOICE_ATTEMPT_CLOSED")
        if conv.version!=expected_version:raise DomainError("STALE_PROPOSAL")
        lang=row.language if row.language in CHOICES else "en"
        finish(db,row,ship,"ANSWERED",action,now)
        message(db,conv,ship,Actor.CUSTOMER,CHOICES[lang][0 if action=="continue_chat" else 1],service.privacy,"voice_sandbox_choice")
        conv.version+=1;conv.pending_action_ciphertext=None
        if action=="human":
            conv.owner=Owner.HUMAN;conv.state=State.HUMAN_HANDOFF;conv.last_behavior="voice_human"
            append_timeline(db,ship,"HUMAN_HANDOFF","voice_requested_human")
        else:
            conv.state=State.AWAITING_CUSTOMER;conv.last_behavior="voice_continue_chat"
            message(db,conv,ship,Actor.AGENT,CHOICES[lang][3],service.privacy,"voice_sandbox_continue")
    return {"accepted":True,"outcome":action}
