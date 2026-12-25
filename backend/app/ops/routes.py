"""Tenant-scoped ops workbench. Never return API credentials/ciphertext."""
from datetime import timedelta
from uuid import UUID
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Query,Request
from pydantic import BaseModel,Field
from sqlalchemy import select,func,case,or_
from sqlalchemy.orm import Session
from app.database import get_db
from app.dependencies import require_tenant
from app.enums import Action,Actor,ConversationState as State,Owner,Reason,OperationState
from app.models import Conversation,Message,NDREvent,Shipment,Tenant,TimelineEvent,TMSOperation
from app.schemas import ConversationRead,TimelineRead
from app.ops.service import transition,human_reply,RESOLUTION
from app.tms.operations import get_conversation, operation_dict, ACTIVE
from app.tms.service import aware,utcnow
from app.tms.errors import DomainError,TMSError
from app.tms.routes import translate

router=APIRouter(prefix="/api/ops",tags=["Operations workbench"])

RESCUE_ACTIONS={Action.REATTEMPT,Action.ADDRESS_UPDATE,Action.PREPAID}


class Version(BaseModel):
    expected_version:int=Field(ge=0)


class HumanMessage(Version):
    text:str=Field(min_length=1,max_length=3000)
    client_message_id:UUID


def case_row(conv,ndr,ship,op_state=None):
    return {**ConversationRead.model_validate(conv).model_dump(mode="json"),
        "awb":ship.awb,"brand":ship.brand,"city":ship.city,"shipment_status":ship.status,
        "payment_mode":ship.payment_mode,"reason":ndr.reason_code,"attempt_no":ndr.attempt_no,
        "attempted_at":aware(ndr.attempted_at).isoformat(),"source_status":ndr.source_status,
        "opted_out":ship.opted_out,"next_attempt_date":ship.next_attempt_date,
        "next_attempt_slot":ship.next_attempt_slot,"operation_state":op_state}


def joined():
    return select(Conversation,NDREvent,Shipment).join(NDREvent,NDREvent.id==Conversation.ndr_event_id
        ).join(Shipment,Shipment.id==NDREvent.shipment_id)


@router.get("/worklist")
def worklist(tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db),
             page:int=Query(1,ge=1,le=100000),per_page:int=Query(20,ge=1,le=100),
             q:str|None=Query(None,max_length=128),reason:Reason|None=None,state:State|None=None,
             owner:Owner|None=None,shipment_status:str|None=Query(None,max_length=64),
             operation_state:OperationState|None=None,source_status:Literal["open","closed"]|None=None):
    latest=select(TMSOperation.state).where(TMSOperation.tenant_id==tenant.id,
        TMSOperation.conversation_id==Conversation.id).order_by(TMSOperation.created_at.desc(),TMSOperation.id.desc()).limit(1).scalar_subquery()
    stmt=joined().add_columns(latest.label("operation_state")).where(Conversation.tenant_id==tenant.id)
    if q and q.strip():
        phrase=q.strip()
        stmt=stmt.where(or_(Shipment.awb.icontains(phrase,autoescape=True),Shipment.brand.icontains(phrase,autoescape=True),Shipment.city.icontains(phrase,autoescape=True)))
    for col,value in ((NDREvent.reason_code,reason),(Conversation.state,state),(Conversation.owner,owner),
                     (Shipment.status,shipment_status),(NDREvent.source_status,source_status),(latest,operation_state)):
        if value is not None: stmt=stmt.where(col==value)
    total=db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows=db.execute(stmt.order_by(NDREvent.attempted_at.desc(),Conversation.id).offset((page-1)*per_page).limit(per_page)).all()
    return {"data":[case_row(*r) for r in rows],"total":total,"page":page,"per_page":per_page,
            "next_page":page+1 if page*per_page<total else None}


@router.get("/metrics")
def metrics(tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db),
            days:Literal["all","7","30"]="all"):
    # A contacted-case cohort; count each NDR conversation once. Verified delivery
    # operations only (not STOP or administrative chat closure). No invented RTO savings.
    base=select(Conversation.id,Conversation.contacted_at,Conversation.owner,
        Conversation.state,NDREvent.reason_code).join(NDREvent,NDREvent.id==Conversation.ndr_event_id).where(Conversation.tenant_id==tenant.id)
    if days!="all": base=base.where(Conversation.contacted_at>=utcnow()-timedelta(days=int(days)))
    cases=list(db.execute(base))
    ids={r.id for r in cases}
    contacted={r.id:aware(r.contacted_at) for r in cases if r.contacted_at}
    # Aggregate per case in SQL, then compute duration portably in Python.
    ops_stmt=select(TMSOperation.conversation_id,
        func.min(TMSOperation.verified_at).label("first_verified"),
        func.max(case((TMSOperation.action.in_(RESCUE_ACTIONS),1),else_=0)).label("rescue"),
        func.max(case((TMSOperation.action==Action.RTO,1),else_=0)).label("rto")
        ).join(Conversation,Conversation.id==TMSOperation.conversation_id).where(
        TMSOperation.tenant_id==tenant.id,TMSOperation.state==OperationState.SUCCEEDED,
        TMSOperation.action.in_(RESOLUTION),TMSOperation.verified_at.is_not(None),
        Conversation.contacted_at.is_not(None),TMSOperation.verified_at>=Conversation.contacted_at)
    if days!="all": ops_stmt=ops_stmt.where(Conversation.contacted_at>=utcnow()-timedelta(days=int(days)))
    outcomes=list(db.execute(ops_stmt.group_by(TMSOperation.conversation_id)))
    durations=[max(0,(aware(r.first_verified)-contacted[r.conversation_id]).total_seconds())
               for r in outcomes if r.conversation_id in contacted]
    rescued=sum(bool(r.rescue and not r.rto) for r in outcomes)
    rto=sum(bool(r.rto) for r in outcomes)
    by_reason={reason.value:0 for reason in Reason}
    by_state={}
    for r in cases:
        by_reason[r.reason_code.value]+=1
        by_state[r.state.value]=by_state.get(r.state.value,0)+1
    # Active-operation and handoff queue are live tenant-wide, independent of date cohort.
    active=db.scalar(select(func.count(TMSOperation.id)).where(TMSOperation.tenant_id==tenant.id,TMSOperation.state.in_(ACTIVE))) or 0
    unknown=db.scalar(select(func.count(TMSOperation.id)).where(TMSOperation.tenant_id==tenant.id,TMSOperation.state==OperationState.UNKNOWN)) or 0
    handoffs=db.scalar(select(func.count(Conversation.id)).where(Conversation.tenant_id==tenant.id,
        Conversation.state==State.HUMAN_HANDOFF)) or 0
    return {"period":days,"cases":len(ids),"contacted":len(contacted),"resolved":len(outcomes),
        "rescued":rescued,"rto_confirmed":rto,
        "rescue_percent":round(100*rescued/len(contacted),2) if contacted else None,
        "avg_resolution_seconds":round(sum(durations)/len(durations),1) if durations else None,
        "human_handoff":handoffs,"active_operations":active,"unknown_operations":unknown,
        "by_reason":by_reason,"by_state":by_state,"generated_at":utcnow().isoformat()}


def history_page(db,request,tenant_id,conv,kind,before=None,limit=100):
    if kind=="messages":
        model=Message
        stmt=select(model).where(model.tenant_id==tenant_id,model.conversation_id==conv.id)
    else:
        model=TimelineEvent
        stmt=select(model).where(model.tenant_id==tenant_id,model.shipment_id==conv.ndr_event.shipment_id)
    if before is not None: stmt=stmt.where(model.sequence<before)
    rows=list(db.scalars(stmt.order_by(model.sequence.desc()).limit(limit+1)))
    more=len(rows)>limit; rows=rows[:limit]; rows.reverse()
    if kind=="messages":
        data=[{"id":str(m.id),"sequence":m.sequence,"actor":m.actor,"created_at":aware(m.created_at).isoformat(),
               "text":request.app.state.privacy.decrypt(m.body_ciphertext)} for m in rows]
    else:
        data=[TimelineRead.model_validate(m).model_dump(mode="json") for m in rows]
    return {"data":data,"has_older":more,"before":rows[0].sequence if rows else None}


@router.get("/worklist/{id}")
def detail(id:UUID,request:Request,tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db)):
    try: conv=get_conversation(db,tenant.id,id)
    except DomainError as exc: raise translate(exc) from None
    ndr=conv.ndr_event;ship=ndr.shipment
    ops=list(db.scalars(select(TMSOperation).where(TMSOperation.tenant_id==tenant.id,
        TMSOperation.conversation_id==id).order_by(TMSOperation.created_at.desc(),TMSOperation.id.desc()).limit(100)))
    # Same shipment can have several NDR cases; detect active work across them all.
    active=db.scalar(select(TMSOperation.id).join(Conversation,Conversation.id==TMSOperation.conversation_id)
        .join(NDREvent,NDREvent.id==Conversation.ndr_event_id).where(TMSOperation.tenant_id==tenant.id,
            NDREvent.shipment_id==ship.id,TMSOperation.state.in_(ACTIVE)).limit(1)) is not None
    return {"case":case_row(conv,ndr,ship,ops[0].state if ops else None),
        "messages":history_page(db,request,tenant.id,conv,"messages"),
        "timeline":history_page(db,request,tenant.id,conv,"timeline"),
        "operations":[{**operation_dict(op),"created_at":aware(op.created_at).isoformat()} for op in ops],
        "active_operation":active,"reconciliation_enabled":request.app.state.settings.enable_tms_ops_writes}


@router.get("/worklist/{id}/history")
def history(id:UUID,request:Request,kind:Literal["messages","timeline"],before:int|None=Query(None,ge=1),
            limit:int=Query(100,ge=1,le=200),tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db)):
    try: conv=get_conversation(db,tenant.id,id)
    except DomainError as exc: raise translate(exc) from None
    return history_page(db,request,tenant.id,conv,kind,before,limit)


@router.post("/worklist/{id}/takeover")
def takeover(id:UUID,body:Version,request:Request,tenant:Tenant=Depends(require_tenant)):
    try: return transition(request.app.state.agent_service,tenant.id,id,"takeover",body.expected_version)
    except DomainError as exc: raise translate(exc) from None


@router.post("/worklist/{id}/resume")
def resume(id:UUID,body:Version,request:Request,tenant:Tenant=Depends(require_tenant)):
    try: return transition(request.app.state.agent_service,tenant.id,id,"resume",body.expected_version)
    except DomainError as exc: raise translate(exc) from None


@router.post("/worklist/{id}/messages")
def send_human(id:UUID,body:HumanMessage,request:Request,tenant:Tenant=Depends(require_tenant)):
    try: return human_reply(request.app.state.agent_service,tenant.id,id,body.expected_version,body.client_message_id,body.text)
    except DomainError as exc: raise translate(exc) from None


@router.post("/worklist/{id}/sync")
def sync(id:UUID,request:Request,tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db)):
    try:
        conv=get_conversation(db,tenant.id,id)
        return request.app.state.agent_service.tms.sync(tenant.id,conv.ndr_event.shipment.awb)
    except (DomainError,TMSError) as exc: raise translate(exc) from None


@router.get("/operations")
def operations(request:Request,tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db),
               state:OperationState|None=None,page:int=Query(1,ge=1,le=100000),per_page:int=Query(20,ge=1,le=100)):
    stmt=select(TMSOperation,Shipment.awb,Conversation.id).join(Conversation,Conversation.id==TMSOperation.conversation_id
        ).join(NDREvent,NDREvent.id==Conversation.ndr_event_id).join(Shipment,Shipment.id==NDREvent.shipment_id
        ).where(TMSOperation.tenant_id==tenant.id)
    if state: stmt=stmt.where(TMSOperation.state==state)
    total=db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows=db.execute(stmt.order_by(TMSOperation.created_at.desc(),TMSOperation.id.desc()).offset((page-1)*per_page).limit(per_page)).all()
    return {"data":[{**operation_dict(o),"awb":awb,"conversation_id":str(cid),
        "created_at":aware(o.created_at).isoformat()} for o,awb,cid in rows],
        "total":total,"page":page,"per_page":per_page,"next_page":page+1 if total>page*per_page else None,
        "reconciliation_enabled":request.app.state.settings.enable_tms_ops_writes}


@router.post("/operations/{id}/reconcile")
def reconcile(id:UUID,request:Request,tenant:Tenant=Depends(require_tenant)):
    # Existing guarded diagnostic flag; always the current operation, never a new key.
    if not request.app.state.settings.enable_tms_ops_writes: raise HTTPException(404,detail="Not found")
    try: return request.app.state.agent_service.ops.execute(tenant.id,id)
    except (DomainError,TMSError) as exc: raise translate(exc) from None
