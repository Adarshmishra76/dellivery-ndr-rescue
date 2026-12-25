"""Official TMS response shapes and permitted write payloads."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, StrictBool
from app.enums import Action
from app.tms.errors import DomainError


class RemoteAddress(BaseModel):
    line1: str
    city: str
    pincode: str
    landmark: str | None = None


class RemoteNextAttempt(BaseModel):
    date: date
    slot: Literal["morning", "afternoon", "evening"]


class RemoteTimeline(BaseModel):
    at: AwareDatetime
    event: str
    detail: Any = None


class RemoteShipment(BaseModel):
    awb: str
    brand: str
    status: str
    payment_mode: str
    cod_amount: Decimal
    address: RemoteAddress
    next_attempt: RemoteNextAttempt | None = None
    opted_out: bool
    timeline: list[RemoteTimeline] = Field(default_factory=list)


class PincodeResult(BaseModel):
    pincode: str
    valid: StrictBool
    serviceable: StrictBool


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Reattempt(Payload):
    date: date
    slot: Literal["morning", "afternoon", "evening"]
    note: str = "Customer confirmed delivery preference"


class Address(Payload):
    line1: str = Field(min_length=1, max_length=500)
    landmark: str = Field(min_length=1, max_length=250)
    city: str = Field(min_length=1, max_length=128)
    pincode: str = Field(pattern=r"^[1-9][0-9]{5}$")


class Prepaid(Payload):
    mode: Literal["prepaid"] = "prepaid"


class RTO(Payload):
    reason: str = Field(min_length=1, max_length=250)


class OptOut(Payload):
    pass


PAYLOADS = {Action.REATTEMPT: Reattempt, Action.ADDRESS_UPDATE: Address, Action.PREPAID: Prepaid,
            Action.RTO: RTO, Action.OPT_OUT: OptOut}
PATHS = {Action.REATTEMPT: "reattempt", Action.ADDRESS_UPDATE: "address", Action.PREPAID: "payment-mode",
         Action.RTO: "rto", Action.OPT_OUT: "opt-out"}


def validate_payload(action: Action, data: dict, *, today: date | None = None, check_date=True) -> dict:
    try:
        model = PAYLOADS[action].model_validate(data)
    except ValidationError:
        raise DomainError("INVALID_ACTION_PAYLOAD") from None
    if action == Action.REATTEMPT and check_date:
        today = today or datetime.now(ZoneInfo("Asia/Kolkata")).date()
        if not today <= model.date <= today + timedelta(days=3) or model.date.weekday() == 6:
            raise DomainError("INVALID_REATTEMPT_DATE")
    return model.model_dump(mode="json")


def outcome_matches(action: Action, payload: dict, shipment: RemoteShipment) -> bool:
    # A satisfactory already-existing state is enough; do not write again.
    if action == Action.REATTEMPT:
        return (shipment.status == "REATTEMPT_SCHEDULED" and shipment.next_attempt is not None
                and shipment.next_attempt.date.isoformat() == payload["date"]
                and shipment.next_attempt.slot == payload["slot"])
    if action == Action.ADDRESS_UPDATE:
        return all((getattr(shipment.address, k) or "").strip() == v.strip()
                   for k, v in payload.items())
    if action == Action.PREPAID:
        # Official sandbox returns PREPAID_PENDING, NOT payment completed.
        return shipment.payment_mode.upper() in {"PREPAID_PENDING", "PREPAID"}
    if action == Action.RTO:
        return shipment.status == "RTO_CONFIRMED"
    return shipment.opted_out
