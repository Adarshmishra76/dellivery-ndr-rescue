"""Synthetic local fixture, deliberately no external shipment writes."""
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import Settings
from app.database import make_engine, make_session_factory
from app.enums import Actor, ConversationState, Reason, Language
from app.ingest import ingest_new_ndr
from app.models import BrandConfig, Conversation, Message, Tenant
from app.privacy import Privacy
from app.schemas import TMSNDREvent


def seed_demo(db: Session, settings: Settings) -> None:
    tenant = db.scalar(select(Tenant).where(Tenant.slug == "demo"))
    if tenant is None:
        tenant = Tenant(slug="demo", name="Synthetic demonstration tenant")
        db.add(tenant)
        db.flush()
        db.add(BrandConfig(tenant_id=tenant.id, brand="Demo Brand"))

    privacy = Privacy(settings)
    for index, reason in enumerate(Reason, 1):
        event = TMSNDREvent.model_validate({
            "ndr_id": f"DEMO-NDR-{index:03}", "awb": f"DEMO-AWB-{index:03}",
            "brand": "Demo Brand", "reason_code": reason, "courier_remark": "Synthetic fixture",
            "attempt_no": 1, "attempted_at": datetime.now(timezone.utc),
            "payment_mode": "COD", "cod_amount": 499,
            "customer": {"name": "Fictional customer", "phone": f"00000000{index:02}",
                         "preferred_language": None if index == 5 else Language.EN},
            "address": {"line1": "Fictional address", "city": "Lucknow", "pincode": "000000"},
            "items": [{"sku": "DEMO", "name": "Example item", "qty": 1}],
        })
        ndr = ingest_new_ndr(db, tenant, event, privacy)
        existing = db.scalar(select(Conversation).where(Conversation.tenant_id == tenant.id,
                                                        Conversation.ndr_event_id == ndr.id))
        if existing is None:
            conversation = Conversation(tenant_id=tenant.id, ndr_event_id=ndr.id,
                                        state=ConversationState.NEW, language=None)
            db.add(conversation)
            db.flush()
            db.add(Message(tenant_id=tenant.id, conversation_id=conversation.id, sequence=1,
                           actor=Actor.SYSTEM, body_ciphertext=privacy.encrypt("Synthetic demonstration; no message sent.")))
    db.commit()


def main():
    settings = Settings()
    engine = make_engine(settings.database_url.get_secret_value())
    try:
        with make_session_factory(engine)() as db:
            seed_demo(db, settings)
        print("Synthetic demo fixture ready (X-Tenant: demo).")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
