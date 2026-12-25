"""Conversation-scoped customer access, history and turns; no TMS/ops key in the browser."""
from datetime import timedelta
from secrets import token_urlsafe
from uuid import UUID
import json
import re
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from app.dependencies import require_tenant
from app.enums import ConversationState as State, Owner
from app.models import Conversation, CustomerChatAccess, Message, Tenant
from app.tms.errors import DomainError, TMSError
from app.tms.service import aware, get_tenant, get_shipment, utcnow, append_timeline
from app.voice.service import public_invitation,cancel_for_conversation
from app.tms.operations import get_conversation
from app.agent.eval_routes import translate

router=APIRouter(prefix="/api/customer",tags=["Customer chat"])
ops_router=APIRouter(prefix="/api/ops",tags=["Customer access administration"])

class Turn(BaseModel):
    text: str=Field(min_length=1,max_length=3000)
    client_message_id: UUID
    expected_version: int=Field(ge=0)


def digest_from(request, authorization):
    if not authorization or not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}",authorization):
        raise HTTPException(401,detail="Invalid or expired chat access")
    return request.app.state.privacy.fingerprint("customer-chat",authorization[7:])


def authorized(db,digest):
    access=db.scalar(select(CustomerChatAccess).where(CustomerChatAccess.token_digest==digest))
    if not access or access.revoked_at or aware(access.expires_at)<=utcnow():
        raise HTTPException(401,detail="Invalid or expired chat access")
    return access


def get_snapshot(request,digest,after,limit):
    with request.app.state.session_factory() as db:
        access=authorized(db,digest)
        conv=get_conversation(db,access.tenant_id,access.conversation_id)
        ship=conv.ndr_event.shipment
        privacy=request.app.state.privacy
        rows=list(db.scalars(select(Message).where(Message.tenant_id==access.tenant_id,
            Message.conversation_id==conv.id,Message.sequence>after).order_by(Message.sequence).limit(limit+1)))
        has_more=len(rows)>limit
        rows=rows[:limit]
        proposal=None
        if (conv.state==State.AWAITING_CONFIRMATION and conv.owner==Owner.AGENT and
                not ship.opted_out and conv.pending_action_ciphertext):
            pending=json.loads(privacy.decrypt(conv.pending_action_ciphertext))
            proposal={"action":pending["action"],"fields":{k:v for k,v in pending["fields"].items() if k in {"date","slot","line1","landmark","city","pincode","mode"}},"version":conv.version}
        return {
            "conversation_id":str(conv.id), "state":conv.state, "owner":conv.owner,
            "language":conv.language or "en", "version":conv.version, "outcome":conv.outcome,
            "shipment":{"awb":ship.awb,"brand":ship.brand,"city":ship.city,
                        "status":ship.status,"payment_mode":ship.payment_mode,
                        "next_attempt_date":ship.next_attempt_date,"next_attempt_slot":ship.next_attempt_slot,
                        "reason":conv.ndr_event.reason_code,"opted_out":ship.opted_out},
            "proposal":proposal, "expires_at":aware(access.expires_at).isoformat(),
            "voice_attempt":public_invitation(db,conv,ship,request.app.state.settings,utcnow()),
            "messages":[{"id":str(m.id),"sequence":m.sequence,"actor":m.actor,
                         "text":privacy.decrypt(m.body_ciphertext),"created_at":aware(m.created_at).isoformat()}
                        for m in rows],
            "next_after":rows[-1].sequence if rows else after,"has_more":has_more,
        }


@ops_router.post("/conversations/{id}/customer-access")
def issue(id:UUID,request:Request,tenant:Tenant=Depends(require_tenant)):
    agent=request.app.state.agent_service
    factory=request.app.state.session_factory
    with factory() as db:
        try:
            conv=get_conversation(db,tenant.id,id)
        except DomainError as exc: raise translate(exc) from None
        awb=conv.ndr_event.shipment.awb
        needs_start=conv.state==State.NEW
    try:
        if needs_start:
            # Read authoritative opt-out before an initial message is created.
            agent.tms.sync(tenant.id,awb)
            agent.start_existing(tenant.id,id)
        token=token_urlsafe(32)
        digest=request.app.state.privacy.fingerprint("customer-chat",token)
        expiry=utcnow()+timedelta(hours=request.app.state.settings.customer_access_hours)
        with factory.begin() as db:
            get_tenant(db,tenant.id,lock=True)
            get_conversation(db,tenant.id,id,lock=True)
            row=db.scalar(select(CustomerChatAccess).where(CustomerChatAccess.tenant_id==tenant.id,
                CustomerChatAccess.conversation_id==id))
            if row:
                row.token_digest=digest; row.expires_at=expiry; row.revoked_at=None
            else:
                db.add(CustomerChatAccess(tenant_id=tenant.id,conversation_id=id,
                    token_digest=digest,expires_at=expiry))
        # Token is returned only once. The caller must deliver it through a verified private channel.
        return {"access_token":token,"expires_at":expiry.isoformat()}
    except (DomainError,TMSError) as exc: raise translate(exc) from None


@ops_router.post("/conversations/{id}/customer-access/revoke")
def revoke(id:UUID,request:Request,tenant:Tenant=Depends(require_tenant)):
    with request.app.state.session_factory.begin() as db:
        try:
            get_tenant(db,tenant.id,lock=True)
            conv=get_conversation(db,tenant.id,id,lock=True)
            ship=get_shipment(db,tenant.id,conv.ndr_event.shipment.awb,lock=True)
        except DomainError as exc: raise translate(exc) from None
        row=db.scalar(select(CustomerChatAccess).where(CustomerChatAccess.tenant_id==tenant.id,
            CustomerChatAccess.conversation_id==id))
        if row: row.revoked_at=utcnow()
        if cancel_for_conversation(db,conv,ship,"access_revoked") and conv.owner==Owner.AGENT and conv.state==State.AWAITING_CUSTOMER:
            conv.owner=Owner.HUMAN;conv.state=State.HUMAN_HANDOFF;conv.version+=1;conv.last_behavior="voice_access_revoked"
            append_timeline(db,ship,"HUMAN_HANDOFF","voice_access_revoked")
    return {"revoked":True}


@router.get("/chat")
def chat(request:Request,authorization:str|None=Header(None),
         after:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=200)):
    return get_snapshot(request,digest_from(request,authorization),after,limit)


@router.post("/messages")
def send(body:Turn,request:Request,authorization:str|None=Header(None)):
    digest=digest_from(request,authorization)
    with request.app.state.session_factory() as db:
        access=authorized(db,digest)
        cid=access.conversation_id
    if not body.text.strip(): raise HTTPException(422,detail="Message required")
    try:
        request.app.state.agent_service.handle(cid,body.text,client_message_id=body.client_message_id,
            expected_version=body.expected_version,access_digest=digest)
    except DomainError as exc:
        if exc.code=="CUSTOMER_ACCESS_INVALID": raise HTTPException(401,detail="Invalid or expired chat access") from None
        raise translate(exc) from None
    except TMSError as exc: raise translate(exc) from None
    return {"accepted":True}


class PinCheck(BaseModel):
    pincode:str=Field(min_length=1,max_length=32)


@router.post("/pincode")
def serviceability(body:PinCheck,request:Request,authorization:str|None=Header(None)):
    from app.tms.pincode import check_pincode
    from app.brand.policy import policy_for
    from app.enums import Action
    digest=digest_from(request,authorization)
    agent=request.app.state.agent_service
    with agent.factory() as db:
        access=authorized(db,digest)
        conv=get_conversation(db,access.tenant_id,access.conversation_id)
        ship=conv.ndr_event.shipment
        if (ship.opted_out or conv.owner!=Owner.AGENT or conv.ndr_event.source_status=="closed" or
            conv.state not in {State.AWAITING_CUSTOMER,State.COLLECTING_DETAILS,State.AWAITING_CONFIRMATION} or
            not policy_for(db,access.tenant_id,ship.brand).permits(Action.ADDRESS_UPDATE)):
            raise HTTPException(409,detail="PINCODE_CHECK_NOT_AVAILABLE")
        tid=access.tenant_id
    return {"status":check_pincode(agent.tms,tid,body.pincode),"advisory":True}
