"""Read-only ops foundation. TMS writes and customer chat are intentionally not wired yet."""
from typing import TypeVar
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_tenant
from app.enums import ConversationState, Owner, Reason
from app.models import Conversation, Message, NDREvent, Shipment, Tenant, TimelineEvent
from app.schemas import (
    ConversationDetail, ConversationRead, MessageRead, NDRRead, Page,
    ShipmentDetail, ShipmentRead, TimelineRead,
)

router = APIRouter(prefix="/api/ops", tags=["Operations"])
T = TypeVar("T")


def page_of(db: Session, stmt, schema, page: int, per_page: int) -> Page:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = db.scalars(stmt.offset((page - 1) * per_page).limit(per_page)).all()
    return Page[schema](data=[schema.model_validate(row) for row in rows], page=page,
                        per_page=per_page, total=total, next_page=page + 1 if page * per_page < total else None)


def find_shipment(db: Session, tenant: Tenant, awb: str) -> Shipment:
    shipment = db.scalar(select(Shipment).where(Shipment.tenant_id == tenant.id, Shipment.awb == awb))
    if shipment is None:
        raise HTTPException(404, detail="Shipment not found")
    return shipment


@router.get("/shipments", response_model=Page[ShipmentRead])
def shipments(
    tenant: Tenant = Depends(require_tenant),
    db: Session = Depends(get_db),
    page: int = Query(1, ge=1, le=100000),
    per_page: int = Query(50, ge=1, le=100),
    status: str | None = Query(None, max_length=64),
    brand: str | None = Query(None, max_length=128),
    city: str | None = Query(None, max_length=128),
    reason: Reason | None = None,
):
    stmt = select(Shipment).where(Shipment.tenant_id == tenant.id)
    if status is not None:
        stmt = stmt.where(Shipment.status == status)
    if brand is not None:
        stmt = stmt.where(Shipment.brand == brand)
    if city is not None:
        stmt = stmt.where(Shipment.city == city)
    if reason is not None:
        stmt = stmt.where(Shipment.ndr_events.any(NDREvent.reason_code == reason))
    stmt = stmt.order_by(Shipment.created_at.desc(), Shipment.id)
    return page_of(db, stmt, ShipmentRead, page, per_page)


@router.get("/shipments/{awb}", response_model=ShipmentDetail)
def shipment_detail(awb: str, tenant: Tenant = Depends(require_tenant), db: Session = Depends(get_db)):
    shipment = find_shipment(db, tenant, awb)
    events = db.scalars(select(NDREvent).where(NDREvent.tenant_id == tenant.id,
                                             NDREvent.shipment_id == shipment.id)
                       .order_by(NDREvent.attempted_at.desc(), NDREvent.id)).all()
    return ShipmentDetail(**ShipmentRead.model_validate(shipment).model_dump(),
                          ndr_events=[NDRRead.model_validate(event) for event in events])


@router.get("/shipments/{awb}/timeline", response_model=Page[TimelineRead])
def timeline(
    awb: str,
    tenant: Tenant = Depends(require_tenant),
    db: Session = Depends(get_db),
    page: int = Query(1, ge=1, le=100000),
    per_page: int = Query(50, ge=1, le=100),
):
    shipment = find_shipment(db, tenant, awb)
    stmt = select(TimelineEvent).where(TimelineEvent.tenant_id == tenant.id,
                                       TimelineEvent.shipment_id == shipment.id).order_by(
                                           TimelineEvent.sequence)
    return page_of(db, stmt, TimelineRead, page, per_page)


@router.get("/conversations", response_model=Page[ConversationRead])
def conversations(
    tenant: Tenant = Depends(require_tenant),
    db: Session = Depends(get_db),
    page: int = Query(1, ge=1, le=100000),
    per_page: int = Query(50, ge=1, le=100),
    state: ConversationState | None = None,
    owner: Owner | None = None,
    reason: Reason | None = None,
):
    stmt = select(Conversation).where(Conversation.tenant_id == tenant.id)
    if state is not None:
        stmt = stmt.where(Conversation.state == state)
    if owner is not None:
        stmt = stmt.where(Conversation.owner == owner)
    if reason is not None:
        stmt = stmt.where(Conversation.ndr_event.has(NDREvent.reason_code == reason))
    stmt = stmt.order_by(Conversation.created_at.desc(), Conversation.id)
    return page_of(db, stmt, ConversationRead, page, per_page)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def conversation_detail(
    conversation_id: UUID,
    request: Request,
    tenant: Tenant = Depends(require_tenant),
    db: Session = Depends(get_db),
):
    conversation = db.scalar(select(Conversation).where(Conversation.tenant_id == tenant.id,
                                                        Conversation.id == conversation_id))
    if conversation is None:
        raise HTTPException(404, detail="Conversation not found")
    messages = db.scalars(select(Message).where(Message.tenant_id == tenant.id,
                                                Message.conversation_id == conversation.id)
                          .order_by(Message.sequence)).all()
    # Only this privileged detail response decrypts chat bodies.
    privacy = request.app.state.privacy
    return ConversationDetail(**ConversationRead.model_validate(conversation).model_dump(),
                              awb=conversation.ndr_event.shipment.awb,
                              reason_code=conversation.ndr_event.reason_code,
                              messages=[MessageRead(id=m.id, sequence=m.sequence, actor=m.actor,
                                                    text=privacy.decrypt(m.body_ciphertext),
                                                    created_at=m.created_at) for m in messages])


@router.get("/summary")
def summary(tenant: Tenant = Depends(require_tenant), db: Session = Depends(get_db)):
    # Counts only; no invented rescue rate while orchestration is unimplemented.
    return {
        "shipments": db.scalar(select(func.count(Shipment.id)).where(Shipment.tenant_id == tenant.id)),
        "ndr_events": db.scalar(select(func.count(NDREvent.id)).where(NDREvent.tenant_id == tenant.id)),
        "conversations": db.scalar(select(func.count(Conversation.id)).where(Conversation.tenant_id == tenant.id)),
        "contacted": db.scalar(select(func.count(Conversation.id)).where(Conversation.tenant_id == tenant.id,
                                                                        Conversation.contacted_at.is_not(None))),
    }
