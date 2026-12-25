"""Authenticated sandbox diagnostics/manual confirmation, disabled by default for writes."""
from dataclasses import asdict
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from app.dependencies import require_tenant
from app.enums import Action
from app.models import Tenant
from app.tms.errors import DomainError, TMSError
from app.tms.operations import OperationService
from app.tms.service import TMSService

router = APIRouter(prefix="/api/ops/tms", tags=["TMS diagnostics"])


class AWBInput(BaseModel):
    awb: str = Field(min_length=1, max_length=128)


class ConfirmedAction(BaseModel):
    action: Action
    confirmation_version: int = Field(ge=0)
    payload: dict
    confirmed: bool = False


def service(request):
    return TMSService(request.app.state.settings, request.app.state.session_factory,
                      request.app.state.redis, request.app.state.privacy)


def enabled(request):
    if not request.app.state.settings.enable_tms_ops_writes:
        raise HTTPException(404, detail="Not found")


def translate(exc):
    if isinstance(exc, TMSError):
        return HTTPException(503, detail=exc.code)
    if exc.code.endswith("NOT_FOUND"):
        return HTTPException(404, detail=exc.code)
    return HTTPException(409, detail=exc.code)


@router.post("/ingest-awb")
def ingest_awb(body: AWBInput, request: Request, tenant: Tenant = Depends(require_tenant)):
    try:
        return asdict(service(request).ingest_awb(tenant.id, body.awb))
    except (DomainError, TMSError) as exc:
        raise translate(exc) from None


@router.post("/sync")
def sync(body: AWBInput, request: Request, tenant: Tenant = Depends(require_tenant)):
    try:
        return service(request).sync(tenant.id, body.awb)
    except (DomainError, TMSError) as exc:
        raise translate(exc) from None


@router.post("/conversations/{conversation_id}/operations")
def confirmed_operation(conversation_id: UUID, body: ConfirmedAction, request: Request,
                        tenant: Tenant = Depends(require_tenant)):
    enabled(request)
    try:
        operations = OperationService(service(request))
        op_id = operations.prepare(tenant.id, conversation_id, body.action, body.confirmation_version,
                                   body.payload, confirmed=body.confirmed, manual=True)
        return operations.execute(tenant.id, op_id)
    except (DomainError, TMSError) as exc:
        raise translate(exc) from None


@router.get("/operations/{operation_id}")
def operation_status(operation_id: UUID, request: Request, tenant: Tenant = Depends(require_tenant)):
    try:
        return OperationService(service(request)).status(tenant.id, operation_id)
    except (DomainError, TMSError) as exc:
        raise translate(exc) from None


@router.post("/operations/{operation_id}/retry")
def retry_operation(operation_id: UUID, request: Request, tenant: Tenant = Depends(require_tenant)):
    enabled(request)
    try:
        return OperationService(service(request)).execute(tenant.id, operation_id)
    except (DomainError, TMSError) as exc:
        raise translate(exc) from None
