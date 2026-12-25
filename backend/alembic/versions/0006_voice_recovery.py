"""Virtual voice attempts and durable recovery scheduling."""
from alembic import op
import sqlalchemy as sa

revision="0006"
down_revision="0005"
branch_labels=None
depends_on=None


def upgrade():
    op.add_column("tms_operations",sa.Column("next_recovery_at",sa.DateTime(timezone=True)))
    op.create_table("voice_attempts",
        sa.Column("id",sa.Uuid(),primary_key=True),
        sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.Column("tenant_id",sa.Uuid(),nullable=False),
        sa.Column("conversation_id",sa.Uuid(),nullable=False),
        sa.Column("language",sa.String(16),nullable=False),
        sa.Column("status",sa.String(16),nullable=False),
        sa.Column("outcome",sa.String(24)),
        sa.Column("expires_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("finished_at",sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["tenant_id","conversation_id"],["conversations.tenant_id","conversations.id"]),
        sa.UniqueConstraint("tenant_id","conversation_id"),
        sa.CheckConstraint("status IN ('RINGING','ANSWERED','EXPIRED','CANCELLED','OPTED_OUT')",name="voice_status"),
        sa.CheckConstraint("outcome IS NULL OR outcome IN ('continue_chat','human','stop','no_answer','chat_reply','handoff','policy_changed','access_revoked','disabled','closed')",name="voice_outcome"))
    op.create_index("ix_voice_state_expiry","voice_attempts",["status","expires_at"])
    op.create_index("ix_voice_tenant_created","voice_attempts",["tenant_id","created_at"])


def downgrade():
    op.drop_index("ix_voice_tenant_created",table_name="voice_attempts")
    op.drop_index("ix_voice_state_expiry",table_name="voice_attempts")
    op.drop_table("voice_attempts")
    with op.batch_alter_table("tms_operations") as batch:batch.drop_column("next_recovery_at")
