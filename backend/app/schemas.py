"""Pydantic request/response contracts; API responses explicitly exclude ciphertext."""
from datetime import datetime
from decimal import Decimal
from typing import Generic, TypeVar
from uuid import UUID
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from app.enums import Actor, Action, ConversationState, Language, Owner, Reason


class TMSCustomer(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    phone: str = Field(min_length=1, max_length=32)
    preferred_language: Language | None = None


class TMSAddress(BaseModel):
    line1: str
    city: str = Field(min_length=1, max_length=128)
    pincode: str  # Inbound source pincode may be wrong; validate proposed corrections later.


class TMSItem(BaseModel):
    sku: str
    name: str
    qty: int = Field(ge=1)


class TMSNDREvent(BaseModel):
    ndr_id: str = Field(min_length=1, max_length=128)
    awb: str = Field(min_length=1, max_length=128)
    brand: str = Field(min_length=1, max_length=128)
    reason_code: Reason
    courier_remark: str
    attempt_no: int = Field(ge=1)
    attempted_at: AwareDatetime
    payment_mode: str = Field(min_length=1, max_length=32)
    cod_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    customer: TMSCustomer
    address: TMSAddress
    items: list[TMSItem]


class TMSPage(BaseModel):
    data: list[TMSNDREvent]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1)
    total: int = Field(ge=0)
    next_page: int | None = None


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ShipmentRead(ReadModel):
    id: UUID
    awb: str
    brand: str
    city: str
    status: str
    payment_mode: str
    cod_amount: Decimal
    preferred_language: Language | None
    opted_out: bool
    created_at: datetime
    last_synced_at: datetime | None
    next_attempt_date: str | None
    next_attempt_slot: str | None


class NDRRead(ReadModel):
    id: UUID
    source_ndr_id: str
    reason_code: Reason
    attempt_no: int
    attempted_at: datetime
    source_status: str


class ConversationRead(ReadModel):
    id: UUID
    ndr_event_id: UUID
    state: ConversationState
    owner: Owner
    version: int
    last_behavior: str | None
    language: Language | None
    contacted_at: datetime | None
    resolved_at: datetime | None
    outcome: Action | None


class MessageRead(BaseModel):
    id: UUID
    sequence: int
    actor: Actor
    text: str
    created_at: datetime


class TimelineRead(ReadModel):
    id: UUID
    sequence: int
    actor: Actor
    event_type: str
    detail_code: str | None
    created_at: datetime
    remote_at: datetime | None


class ConversationDetail(ConversationRead):
    awb: str
    reason_code: Reason
    messages: list[MessageRead]


class ShipmentDetail(ShipmentRead):
    ndr_events: list[NDRRead]


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    data: list[T]
    page: int
    per_page: int
    total: int
    next_page: int | None
