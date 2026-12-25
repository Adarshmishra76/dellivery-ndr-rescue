from datetime import datetime, timezone
from uuid import uuid4
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from app.enums import Action, Reason
from app.models import (
    Conversation, CustomerOptOut, NDREvent, Reminder, Shipment, Tenant, TMSOperation,
)
from app.privacy import Privacy
from app.schemas import TMSNDREvent
from app.seed import seed_demo
from app.ingest import ingest_new_ndr


def sample_event():
    return {"ndr_id": "UNIT-NDR", "awb": "UNIT-AWB", "brand": "Synthetic", "reason_code": "ADDRESS_ISSUE",
            "courier_remark": "Synthetic data", "attempt_no": 2, "attempted_at": "2026-12-24T10:00:00Z",
            "payment_mode": "COD", "cod_amount": 499, "customer": {"name": "Dummy", "phone": "0000000099",
                                                                    "preferred_language": None},
            "address": {"line1": "Fictional address", "city": "Lucknow", "pincode": "12345"},
            "items": [{"name": "Dummy", "sku": "X", "qty": 1}]}


def test_source_schema():
    event = TMSNDREvent.model_validate(sample_event())
    assert event.customer.preferred_language is None
    assert event.address.pincode == "12345"  # accept bad *source* address
    invalid = {**sample_event(), "attempt_no": 0}
    with pytest.raises(ValidationError):
        TMSNDREvent.model_validate(invalid)
    with pytest.raises(ValidationError):
        TMSNDREvent.model_validate({**sample_event(), "attempted_at": "2026-12-24T10:00:00"})


def test_crypto(settings):
    privacy = Privacy(settings)
    tid = uuid4()
    encrypted = privacy.encrypt("Dummy confidential text")
    assert "Dummy" not in encrypted
    assert privacy.decrypt(encrypted) == "Dummy confidential text"
    assert privacy.contact_fingerprint(tid, "+91 0000000099") == privacy.contact_fingerprint(tid, "0000000099")
    assert privacy.contact_fingerprint(tid, "0000000099") != privacy.contact_fingerprint(uuid4(), "0000000099")


def test_ingestion_dedupe_and_suppression(migrated, settings):
    with migrated() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == "demo"))
        privacy = Privacy(settings)
        db.add(CustomerOptOut(tenant_id=tenant.id, customer_contact_hash=privacy.contact_fingerprint(tenant.id, "0000000099")))
        db.flush()
        event = TMSNDREvent.model_validate(sample_event())
        first = ingest_new_ndr(db, tenant, event, privacy)
        second = ingest_new_ndr(db, tenant, event, privacy)
        db.commit()
        assert first.id == second.id
        assert first.shipment.opted_out
        assert "Fictional address" not in first.shipment.address_ciphertext
        assert len(first.shipment.timeline) == 1


def test_seed_repeat_is_idempotent(migrated, settings):
    with migrated() as db:
        seed_demo(db, settings)
        assert db.scalar(select(func.count(Shipment.id))) == 5
        assert db.scalar(select(func.count(NDREvent.id))) == 5
        assert db.scalar(select(func.count(Conversation.id))) == 5


def test_unique_awb(migrated):
    with migrated() as db:
        original = db.scalar(select(Shipment).limit(1))
        db.add(Shipment(tenant_id=original.tenant_id, awb=original.awb, brand=original.brand,
                        city=original.city, payment_mode=original.payment_mode, cod_amount=original.cod_amount,
                        customer_contact_hash=original.customer_contact_hash,
                        customer_ciphertext=original.customer_ciphertext, address_ciphertext=original.address_ciphertext,
                        items_ciphertext=original.items_ciphertext))
        with pytest.raises(IntegrityError):
            db.commit()


def test_cross_tenant_fk(migrated):
    with migrated() as db:
        shipment = db.scalar(select(Shipment).limit(1))
        other = Tenant(slug="other", name="Other")
        db.add(other)
        db.flush()
        db.add(NDREvent(tenant_id=other.id, shipment_id=shipment.id, source_ndr_id="BAD-TENANT",
                        reason_code=Reason.ADDRESS, courier_remark_ciphertext="dummy",
                        attempt_no=1, attempted_at=datetime.now(timezone.utc)))
        with pytest.raises(IntegrityError):
            db.commit()


def test_logical_operation_uniqueness(migrated):
    with migrated() as db:
        c = db.scalar(select(Conversation).limit(1))
        for key in ["key-one", "key-two"]:
            db.add(TMSOperation(tenant_id=c.tenant_id, conversation_id=c.id, action=Action.REATTEMPT,
                                confirmation_version=1, idempotency_key=key, payload_ciphertext="dummy"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_one_reminder_per_conversation(migrated):
    with migrated() as db:
        c = db.scalar(select(Conversation).limit(1))
        for _ in range(2):
            db.add(Reminder(tenant_id=c.tenant_id, conversation_id=c.id, due_at=datetime.now(timezone.utc)))
        with pytest.raises(IntegrityError):
            db.commit()


def test_negative_cod_rejected(migrated):
    with migrated() as db:
        shipment = db.scalar(select(Shipment).limit(1))
        shipment.cod_amount = -1
        with pytest.raises(IntegrityError):
            db.commit()


def test_duplicate_ndr_rejected_by_database(migrated):
    with migrated() as db:
        e = db.scalar(select(NDREvent).limit(1))
        db.add(NDREvent(tenant_id=e.tenant_id, shipment_id=e.shipment_id, source_ndr_id=e.source_ndr_id,
                        reason_code=e.reason_code, courier_remark_ciphertext="dummy",
                        attempt_no=1, attempted_at=datetime.now(timezone.utc)))
        with pytest.raises(IntegrityError):
            db.commit()

def test_multiple_ndrs_same_shipment_timeline_order(migrated, settings):
    with migrated() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == "demo"))
        privacy = Privacy(settings)
        first = ingest_new_ndr(db, tenant, TMSNDREvent.model_validate(sample_event()), privacy)
        second = ingest_new_ndr(db, tenant, TMSNDREvent.model_validate({**sample_event(), "ndr_id": "UNIT-NDR-2", "attempt_no": 3}), privacy)
        db.commit()
        assert first.shipment_id == second.shipment_id
        assert sorted(e.sequence for e in first.shipment.timeline) == [1, 2]
