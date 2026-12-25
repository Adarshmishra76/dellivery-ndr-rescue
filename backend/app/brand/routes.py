"""Operations brand editor with explicit finite policies and optimistic concurrency."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session
from typing import Literal
from app.database import get_db
from app.dependencies import require_tenant
from app.enums import Action, Language, Owner, ConversationState as State, ReminderState
from app.models import BrandConfig, Shipment, Tenant, Conversation, NDREvent, Reminder
from app.tms.service import get_tenant, get_shipment, append_timeline
from app.brand.policy import policy_for
from app.voice.service import cancel_for_conversation

router=APIRouter(prefix="/api/ops/brands",tags=["Brand policy"])


class BrandUpdate(BaseModel):
    model_config=ConfigDict(extra="forbid")
    brand:str=Field(min_length=1,max_length=128)
    expected_version:int=Field(ge=0)
    tone:Literal["polite","formal","concise"]
    allowed_actions:list[Action]=Field(max_length=5)
    languages:list[Language]=Field(min_length=1,max_length=4)
    enabled:bool

    @field_validator("allowed_actions","languages")
    @classmethod
    def unique_values(cls,v):
        if len(set(v))!=len(v): raise ValueError("Duplicate values")
        return v


def display(db,tid,brand,row=None):
    p=policy_for(db,tid,brand)
    return {"brand":brand,"version":row.version if row else 0,"configured":row is not None,
            "tone":p.tone,"allowed_actions":sorted(p.actions),"languages":sorted(p.languages),"enabled":p.enabled}


@router.get("")
def list_brands(tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db)):
    rows={r.brand:r for r in db.scalars(select(BrandConfig).where(BrandConfig.tenant_id==tenant.id))}
    names=set(db.scalars(select(Shipment.brand).where(Shipment.tenant_id==tenant.id).distinct()))|set(rows)
    return {"data":[display(db,tenant.id,b,rows.get(b)) for b in sorted(names)]}


@router.post("")
def save_brand(body:BrandUpdate,tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db)):
    tid=tenant.id
    get_tenant(db,tid,lock=True)
    row=db.scalar(select(BrandConfig).where(BrandConfig.tenant_id==tid,BrandConfig.brand==body.brand).with_for_update())
    # Only configure an observed or existing brand, not arbitrary prompt strings.
    if row is None and not db.scalar(select(Shipment.id).where(Shipment.tenant_id==tid,Shipment.brand==body.brand).limit(1)):
        raise HTTPException(404,detail="BRAND_NOT_FOUND")
    if (row.version if row else 0)!=body.expected_version: raise HTTPException(409,detail="STALE_BRAND_POLICY")
    previous=policy_for(db,tid,body.brand)
    if row is None:
        row=BrandConfig(tenant_id=tid,brand=body.brand,version=0)
        db.add(row)
    row.tone=body.tone;row.allowed_actions=sorted(set(body.allowed_actions)|{Action.OPT_OUT})
    row.languages=sorted(body.languages);row.enabled=body.enabled;row.version+=1
    db.flush()
    current=policy_for(db,tid,body.brand)
    if (previous.actions,previous.languages,previous.enabled)!=(current.actions,current.languages,current.enabled):
        # Invalidate open proposals atomically with the policy change. Never cancel
        # an already-submitted write or reopen terminal cases.
        cases=list(db.scalars(select(Conversation).join(NDREvent,NDREvent.id==Conversation.ndr_event_id)
            .join(Shipment,Shipment.id==NDREvent.shipment_id).where(Conversation.tenant_id==tid,
            Shipment.brand==body.brand,Conversation.owner==Owner.AGENT,
            Conversation.state.in_([State.NEW,State.AWAITING_CUSTOMER,State.COLLECTING_DETAILS,State.AWAITING_CONFIRMATION]))
            .with_for_update(of=Conversation)))
        for conv in cases:
            ship=get_shipment(db,tid,conv.ndr_event.shipment.awb,lock=True)
            conv.version+=1;conv.pending_action_ciphertext=None
            cancelled_voice=cancel_for_conversation(db,conv,ship,"policy_changed")
            if cancelled_voice or not current.speaks(conv.language) or not (current.actions-{Action.OPT_OUT.value}):
                conv.owner=Owner.HUMAN;conv.state=State.HUMAN_HANDOFF
                reminder=db.scalar(select(Reminder).where(Reminder.tenant_id==tid,Reminder.conversation_id==conv.id))
                if reminder and reminder.state in {ReminderState.PENDING,ReminderState.SENT}: reminder.state=ReminderState.CANCELLED
                conv.last_behavior="brand_automation_blocked"
            elif conv.state in {State.COLLECTING_DETAILS,State.AWAITING_CONFIRMATION}:
                conv.state=State.AWAITING_CUSTOMER;conv.last_behavior="brand_policy_changed"
            append_timeline(db,ship,"BRAND_POLICY_CHANGED","fresh_confirmation_required")
    result=display(db,tid,body.brand,row)
    db.commit()
    return result
