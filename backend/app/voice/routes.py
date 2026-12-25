"""Only tenant ops and conversation-scoped customers can access the virtual call."""
from typing import Literal
from uuid import UUID
from fastapi import APIRouter,Depends,Header,Query,Request,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import VoiceAttempt,Conversation,NDREvent,Shipment,Tenant
from app.database import get_db
from app.dependencies import require_tenant
from app.customer.routes import digest_from
from app.tms.service import aware
from app.tms.errors import DomainError,TMSError
from app.agent.eval_routes import translate
from app.voice.service import respond

customer_router=APIRouter(prefix="/api/customer/voice",tags=["Virtual voice sandbox"])
ops_router=APIRouter(prefix="/api/ops/voice",tags=["Virtual voice sandbox"])

class Choice(BaseModel):
    action:Literal["continue_chat","human","stop"]
    expected_version:int=Field(ge=0)

@customer_router.post("/{id}/respond")
def response(id:UUID,body:Choice,request:Request,authorization:str|None=Header(None)):
    digest=digest_from(request,authorization)
    try:return respond(request.app.state.agent_service,digest,id,body.action,body.expected_version)
    except (DomainError,TMSError) as exc:
        if isinstance(exc,DomainError) and exc.code=="CUSTOMER_ACCESS_INVALID":raise HTTPException(401,detail="Invalid or expired chat access") from None
        raise translate(exc) from None

@ops_router.get("")
def list_attempts(request:Request,tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db),
                  limit:int=Query(100,ge=1,le=200),
                  status:Literal["RINGING","ANSWERED","EXPIRED","CANCELLED","OPTED_OUT"]|None=None):
    stmt=select(VoiceAttempt,Shipment.awb,Shipment.brand).join(Conversation,Conversation.id==VoiceAttempt.conversation_id
        ).join(NDREvent,NDREvent.id==Conversation.ndr_event_id).join(Shipment,Shipment.id==NDREvent.shipment_id
        ).where(VoiceAttempt.tenant_id==tenant.id)
    if status:stmt=stmt.where(VoiceAttempt.status==status)
    rows=db.execute(stmt.order_by(VoiceAttempt.created_at.desc(),VoiceAttempt.id.desc()).limit(limit)).all()
    return {"mode":"virtual_sandbox","enabled":request.app.state.settings.enable_voice_sandbox,
        "data":[{"id":str(r.id),"conversation_id":str(r.conversation_id),"awb":awb,"brand":brand,
            "language":r.language,"status":r.status,"outcome":r.outcome,"created_at":aware(r.created_at).isoformat(),
            "expires_at":aware(r.expires_at).isoformat(),"finished_at":aware(r.finished_at).isoformat() if r.finished_at else None}
            for r,awb,brand in rows]}
