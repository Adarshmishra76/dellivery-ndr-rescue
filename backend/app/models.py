"""Tenant-aware relational schema; raw customer data is ciphertext, not plaintext."""
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Enum as SAEnum, ForeignKey,
    ForeignKeyConstraint, Index, Integer, JSON, Numeric, String, Text,
    UniqueConstraint, Uuid, false, func, true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base
from app.enums import (
    Action, Actor, ConversationState, Language, OperationState, Owner,
    Reason, ReminderState,
)


def enum_type(enum, name):
    return SAEnum(enum, name=name, native_enum=False, create_constraint=True,
                  validate_strings=True, values_callable=lambda cls: [item.value for item in cls])


class RecordMixin:
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                  server_default=func.now())


class Tenant(RecordMixin, Base):
    __tablename__ = "tenants"
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Encrypted TMS credential, never returned by ops routes.
    tms_key_ciphertext: Mapped[str | None] = mapped_column(Text)
    tms_key_fingerprint: Mapped[str | None] = mapped_column(String(64), unique=True)
    shipments: Mapped[list["Shipment"]] = relationship(back_populates="tenant")


class Shipment(RecordMixin, Base):
    __tablename__ = "shipments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "awb"),
        CheckConstraint("cod_amount >= 0", name="nonnegative_cod"),
        Index("ix_shipments_tenant_status", "tenant_id", "status"),
        Index("ix_shipments_tenant_contact", "tenant_id", "customer_contact_hash"),
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    awb: Mapped[str] = mapped_column(String(128), nullable=False)
    brand: Mapped[str] = mapped_column(String(128), nullable=False)
    city: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, default="NDR")
    payment_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    cod_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    preferred_language: Mapped[Language | None] = mapped_column(enum_type(Language, "shipment_language"))
    customer_contact_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    address_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    items_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    opted_out: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                  server_default=func.now(), onupdate=func.now())
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_date: Mapped[str | None] = mapped_column(String(10))
    next_attempt_slot: Mapped[str | None] = mapped_column(String(16))
    tenant: Mapped[Tenant] = relationship(back_populates="shipments")
    ndr_events: Mapped[list["NDREvent"]] = relationship(back_populates="shipment")
    timeline: Mapped[list["TimelineEvent"]] = relationship(back_populates="shipment")


class NDREvent(RecordMixin, Base):
    __tablename__ = "ndr_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "source_ndr_id"),
        ForeignKeyConstraint(["tenant_id", "shipment_id"], ["shipments.tenant_id", "shipments.id"]),
        CheckConstraint("attempt_no >= 1", name="positive_attempt"),
        CheckConstraint("source_status IN ('open', 'closed')", name="source_status"),
        Index("ix_ndr_tenant_shipment", "tenant_id", "shipment_id"),
        Index("ix_ndr_tenant_reason_time", "tenant_id", "reason_code", "attempted_at"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    shipment_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_ndr_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reason_code: Mapped[Reason] = mapped_column(enum_type(Reason, "ndr_reason"), nullable=False)
    courier_remark_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source_status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    shipment: Mapped[Shipment] = relationship(back_populates="ndr_events")
    conversation: Mapped["Conversation | None"] = relationship(back_populates="ndr_event")


class Conversation(RecordMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "ndr_event_id"),
        ForeignKeyConstraint(["tenant_id", "ndr_event_id"], ["ndr_events.tenant_id", "ndr_events.id"]),
        CheckConstraint("version >= 0", name="nonnegative_version"),
        Index("ix_conversation_tenant_state", "tenant_id", "state"),
        Index("ix_conversation_tenant_owner", "tenant_id", "owner"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    ndr_event_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    state: Mapped[ConversationState] = mapped_column(enum_type(ConversationState, "conversation_state"),
                                                     nullable=False, default=ConversationState.NEW)
    owner: Mapped[Owner] = mapped_column(enum_type(Owner, "conversation_owner"), nullable=False,
                                         default=Owner.AGENT)
    language: Mapped[Language | None] = mapped_column(enum_type(Language, "conversation_language"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pending_action_ciphertext: Mapped[str | None] = mapped_column(Text)
    eval_access: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    last_behavior: Mapped[str | None] = mapped_column(String(48))
    contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[Action | None] = mapped_column(enum_type(Action, "conversation_outcome"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                  server_default=func.now(), onupdate=func.now())
    ndr_event: Mapped[NDREvent] = relationship(back_populates="conversation")
    messages: Mapped[list["Message"]] = relationship(back_populates="conversation")
    operations: Mapped[list["TMSOperation"]] = relationship(back_populates="conversation")
    reminder: Mapped["Reminder | None"] = relationship(back_populates="conversation")


class Message(RecordMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "conversation_id"], ["conversations.tenant_id", "conversations.id"]),
        UniqueConstraint("tenant_id", "conversation_id", "sequence"),
        UniqueConstraint("tenant_id", "conversation_id", "client_message_id"),
        CheckConstraint("sequence >= 1", name="positive_sequence"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    actor: Mapped[Actor] = mapped_column(enum_type(Actor, "message_actor"), nullable=False)
    client_message_id: Mapped[UUID | None] = mapped_column(Uuid)
    # Raw messages are encrypted; listing endpoints deliberately do not return them.
    body_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class TimelineEvent(RecordMixin, Base):
    __tablename__ = "shipment_timeline"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "shipment_id"], ["shipments.tenant_id", "shipments.id"]),
        UniqueConstraint("tenant_id", "shipment_id", "sequence"),
        UniqueConstraint("tenant_id", "shipment_id", "remote_fingerprint"),
        CheckConstraint("sequence >= 1", name="positive_sequence"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    shipment_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    actor: Mapped[Actor] = mapped_column(enum_type(Actor, "timeline_actor"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # Only server-generated status codes here; put raw details in ciphertext.
    detail_code: Mapped[str | None] = mapped_column(String(128))
    detail_ciphertext: Mapped[str | None] = mapped_column(Text)
    remote_fingerprint: Mapped[str | None] = mapped_column(String(64))
    remote_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shipment: Mapped[Shipment] = relationship(back_populates="timeline")


class TMSOperation(RecordMixin, Base):
    __tablename__ = "tms_operations"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "conversation_id"], ["conversations.tenant_id", "conversations.id"]),
        UniqueConstraint("tenant_id", "idempotency_key"),
        UniqueConstraint("tenant_id", "conversation_id", "action", "confirmation_version"),
        CheckConstraint("attempt_count >= 0", name="nonnegative_attempts"),
        CheckConstraint("confirmation_version >= 0", name="nonnegative_confirmation"),
        Index("ix_operations_tenant_status", "tenant_id", "state"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    action: Mapped[Action] = mapped_column(enum_type(Action, "operation_action"), nullable=False)
    confirmation_version: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, default=lambda: str(uuid4()))
    payload_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[OperationState] = mapped_column(enum_type(OperationState, "operation_state"),
                                                  nullable=False, default=OperationState.PENDING)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_recovery_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claim_token: Mapped[UUID | None] = mapped_column(Uuid)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                  server_default=func.now(), onupdate=func.now())
    conversation: Mapped[Conversation] = relationship(back_populates="operations")


class Reminder(RecordMixin, Base):
    __tablename__ = "reminders"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "conversation_id"], ["conversations.tenant_id", "conversations.id"]),
        UniqueConstraint("tenant_id", "conversation_id"),
        Index("ix_reminders_state_due", "state", "due_at"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    state: Mapped[ReminderState] = mapped_column(enum_type(ReminderState, "reminder_state"),
                                                nullable=False, default=ReminderState.PENDING)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    conversation: Mapped[Conversation] = relationship(back_populates="reminder")


class CustomerOptOut(RecordMixin, Base):
    __tablename__ = "customer_opt_outs"
    __table_args__ = (UniqueConstraint("tenant_id", "customer_contact_hash"),)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    customer_contact_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # This is intentionally persistent in SQL. Redis is not the consent source of truth.


class BrandConfig(RecordMixin, Base):
    __tablename__ = "brand_configs"
    __table_args__ = (UniqueConstraint("tenant_id", "brand"),)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    brand: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    tone: Mapped[str] = mapped_column(String(80), nullable=False, default="polite")
    allowed_actions: Mapped[list[str]] = mapped_column(JSON, nullable=False,
                                                      default=lambda: [a.value for a in Action])
    languages: Mapped[list[str]] = mapped_column(JSON, nullable=False,
                                                default=lambda: [lang.value for lang in Language])
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())


class CustomerChatAccess(RecordMixin, Base):
    """One revocable, expiring, conversation-scoped customer capability."""
    __tablename__ = "customer_chat_access"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "conversation_id"], ["conversations.tenant_id", "conversations.id"]),
        UniqueConstraint("tenant_id", "conversation_id"),
        UniqueConstraint("token_digest"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    token_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EvaluationRun(RecordMixin, Base):
    """Aggregate-only trusted local replay result, never customer turns or raw payloads."""
    __tablename__ = "evaluation_runs"
    __table_args__ = (Index("ix_evaluation_runs_tenant_created", "tenant_id", "created_at"),)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    report: Mapped[dict] = mapped_column(JSON, nullable=False)

    
class VoiceAttempt(RecordMixin, Base):
    """One authenticated virtual voice invitation per NDR case; no phone or audio recording."""
    __tablename__ = "voice_attempts"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id","conversation_id"],["conversations.tenant_id","conversations.id"]),
        UniqueConstraint("tenant_id","conversation_id"),
        CheckConstraint("status IN ('RINGING','ANSWERED','EXPIRED','CANCELLED','OPTED_OUT')",name="voice_status"),
        CheckConstraint("outcome IS NULL OR outcome IN ('continue_chat','human','stop','no_answer','chat_reply','handoff','policy_changed','access_revoked','disabled','closed')",name="voice_outcome"),
        Index("ix_voice_state_expiry","status","expires_at"),
        Index("ix_voice_tenant_created","tenant_id","created_at"),
    )
    tenant_id: Mapped[UUID] = mapped_column(Uuid,nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid,nullable=False)
    language: Mapped[str] = mapped_column(String(16),nullable=False)
    status: Mapped[str] = mapped_column(String(16),nullable=False,default="RINGING")
    outcome: Mapped[str | None] = mapped_column(String(24))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KnowledgeArticle(RecordMixin, Base):
    """Operator-curated non-PII reference; never executable policy."""
    __tablename__ = "knowledge_articles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "brand", "slug", "language"),
        CheckConstraint("version >= 1", name="positive_version"),
        CheckConstraint("language IN ('en','hi','hinglish','ta')", name="knowledge_language"),
        Index("ix_knowledge_tenant_brand","tenant_id","brand"),
    )
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    brand: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    topic: Mapped[str] = mapped_column(String(32), nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(160), nullable=False)
    vector: Mapped[list] = mapped_column(JSON, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
