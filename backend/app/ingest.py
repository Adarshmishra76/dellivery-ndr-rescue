"""Insert-only NDR persistence; caller owns the transaction."""
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from app.enums import Actor
from app.models import CustomerOptOut, NDREvent, Shipment, Tenant, TimelineEvent
from app.privacy import Privacy
from app.schemas import TMSNDREvent


def ingest_new_ndr(db: Session, tenant: Tenant, event: TMSNDREvent, privacy: Privacy) -> NDREvent:
    # Caller owns transaction. Repeated input is a no-op; DB uniqueness also
    # guards concurrency. Future workers must roll back/retry on an insert race.
    existing = db.scalar(select(NDREvent).where(NDREvent.tenant_id == tenant.id,
                                               NDREvent.source_ndr_id == event.ndr_id))
    if existing:
        return existing
    shipment = db.scalar(select(Shipment).where(Shipment.tenant_id == tenant.id, Shipment.awb == event.awb).with_for_update())
    if shipment is None:
        contact_hash = privacy.contact_fingerprint(tenant.id, event.customer.phone)
        suppressed = db.scalar(select(CustomerOptOut.id).where(CustomerOptOut.tenant_id == tenant.id,
                                                               CustomerOptOut.customer_contact_hash == contact_hash))
        shipment = Shipment(tenant_id=tenant.id, awb=event.awb, brand=event.brand,
                            city=event.address.city, payment_mode=event.payment_mode,
                            cod_amount=event.cod_amount, preferred_language=event.customer.preferred_language,
                            customer_contact_hash=contact_hash,
                            customer_ciphertext=privacy.encrypt_json(event.customer.model_dump(mode="json")),
                            address_ciphertext=privacy.encrypt_json(event.address.model_dump(mode="json")),
                            items_ciphertext=privacy.encrypt_json({"items": [i.model_dump(mode="json") for i in event.items]}),
                            opted_out=suppressed is not None)
        db.add(shipment)
        db.flush()
    elif db.scalar(select(CustomerOptOut.id).where(CustomerOptOut.tenant_id == tenant.id,
                                                   CustomerOptOut.customer_contact_hash == shipment.customer_contact_hash)):
        shipment.opted_out = True
    # Existing shipment attributes are not overwritten here: a subsequent sync
    # must reconcile fresh TMS state instead of reverting confirmed actions.
    ndr = NDREvent(tenant_id=tenant.id, shipment_id=shipment.id, source_ndr_id=event.ndr_id,
                   reason_code=event.reason_code, courier_remark_ciphertext=privacy.encrypt(event.courier_remark),
                   attempt_no=event.attempt_no, attempted_at=event.attempted_at)
    db.add(ndr)
    db.flush()
    # Sequence is unique per shipment. Future concurrent writers must lock
    # the shipment/allocate atomically and retry on uniqueness conflict.
    last_sequence = db.scalar(select(func.max(TimelineEvent.sequence)).where(
        TimelineEvent.tenant_id == tenant.id, TimelineEvent.shipment_id == shipment.id)) or 0
    db.add(TimelineEvent(tenant_id=tenant.id, shipment_id=shipment.id, sequence=last_sequence + 1,
                         actor=Actor.SYSTEM, event_type="NDR_RECEIVED", detail_code=event.reason_code.value))
    db.flush()
    return ndr
