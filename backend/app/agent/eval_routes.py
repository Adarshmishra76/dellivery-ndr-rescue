"""Exact competition evaluator contract. Router is mounted only when enabled."""
from uuid import UUID
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, field_validator
from app.agent.service import AgentService
from app.tms.errors import DomainError, TMSError

router=APIRouter(prefix="/api/eval",tags=["Evaluation hooks"])


class Start(BaseModel):
    awb: str=Field(min_length=1,max_length=128)
    tms_api_key: SecretStr
    @field_validator("tms_api_key")
    @classmethod
    def key_length(cls,v):
        if not 1<=len(v.get_secret_value())<=512: raise ValueError("Invalid credential")
        return v


class Turn(BaseModel):
    text: str=Field(min_length=1,max_length=3000)


class TextMessage(BaseModel):
    text: str


class TurnResponse(BaseModel):
    messages: list[TextMessage]


class StartResponse(TurnResponse):
    conversation_id: UUID


def to_messages(items):
    return [{"text":text} for text in items]


def translate(exc):
    if isinstance(exc,TMSError):
        status=401 if exc.status==401 else 404 if exc.status==404 else 503
    else:
        status=404 if exc.code.endswith("NOT_FOUND") else 409
    return HTTPException(status,detail=exc.code)


@router.post("/conversations",response_model=StartResponse)
def start(body:Start,request:Request):
    try:
        cid,msg=request.app.state.agent_service.start_eval(body.awb,body.tms_api_key.get_secret_value())
        return {"conversation_id":cid,"messages":to_messages(msg)}
    except (DomainError,TMSError) as exc:
        raise translate(exc) from None


@router.post("/conversations/{id}/messages",response_model=TurnResponse)
def send(id:UUID,body:Turn,request:Request):
    try:
        msg=request.app.state.agent_service.handle(id,body.text,eval_only=True)
        return {"messages":to_messages(msg)}
    except (DomainError,TMSError) as exc:
        raise translate(exc) from None
