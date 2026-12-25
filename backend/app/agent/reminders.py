"""Durable one-reminder then handoff worker. Writes to persisted chat outbox."""
from datetime import timedelta
from sqlalchemy import select,or_
from app.enums import Actor,ConversationState as State,Owner,ReminderState
from app.models import Conversation,Message,Reminder
from app.tms.service import aware,get_tenant,get_shipment,append_timeline,utcnow
from app.tms.operations import get_conversation
from app.agent.service import message
from app.agent.templates import render
from app.brand.policy import policy_for,style,ALL_ACTIONS,options
from app.voice.service import invite,sweep


def tick(service, now=None, limit=100):
    now=now or utcnow()
    settings=service.tms.settings
    cutoff=now-timedelta(seconds=settings.handoff_after_seconds)
    with service.factory() as db:
        ids=list(db.execute(select(Reminder.tenant_id,Reminder.id).where(or_(
            (Reminder.state==ReminderState.PENDING)&(Reminder.due_at<=now),
            (Reminder.state==ReminderState.SENT)&(Reminder.sent_at<=cutoff))).limit(limit)))
    reminded=0;handed=sweep(service,now,limit)
    for tid,rid in ids:
        with service.factory.begin() as db:
            get_tenant(db,tid,lock=True)
            r=db.scalar(select(Reminder).where(Reminder.id==rid,Reminder.tenant_id==tid).with_for_update())
            if r is None: continue
            conv=get_conversation(db,tid,r.conversation_id,lock=True)
            ship=get_shipment(db,tid,conv.ndr_event.shipment.awb,lock=True)
            if (ship.opted_out or conv.owner==Owner.HUMAN or conv.state!=State.AWAITING_CUSTOMER or
                conv.ndr_event.source_status=="closed" or db.scalar(select(Message.id).where(
                    Message.conversation_id==conv.id,Message.actor==Actor.CUSTOMER).limit(1))):
                if r.state in {ReminderState.PENDING,ReminderState.SENT}: r.state=ReminderState.CANCELLED
                continue
            policy=policy_for(db,tid,ship.brand)
            if not policy.speaks(conv.language) or not (policy.actions-{ "opt_out" }):
                service._policy_handoff(db,conv,ship,"brand_automation_blocked",notify=False)
                continue
            if r.state==ReminderState.PENDING and aware(r.due_at)<=now:
                message(db,conv,ship,Actor.AGENT,style(policy,render("reminder",conv.language),conv.language),service.privacy,"reminder")
                r.state=ReminderState.SENT; r.sent_at=now; conv.last_behavior="reminded"; reminded+=1
            elif r.state==ReminderState.SENT and r.sent_at and aware(r.sent_at)<=cutoff:
                if invite(db,service,conv,ship,now):
                    r.state=ReminderState.CANCELLED
                    continue
                conv.state=State.HUMAN_HANDOFF; conv.owner=Owner.HUMAN
                conv.last_behavior="no_reply"; r.state=ReminderState.CANCELLED
                append_timeline(db,ship,"HUMAN_HANDOFF","no_reply"); handed+=1
    return {"reminded":reminded,"handed_off":handed}
