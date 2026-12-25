"""Revocable customer chat access and deduplicated customer turns."""
from alembic import op
import sqlalchemy as sa
revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("customer_chat_access",
        sa.Column("id",sa.Uuid(),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.Column("tenant_id",sa.Uuid(),nullable=False),
        sa.Column("conversation_id",sa.Uuid(),nullable=False),
        sa.Column("token_digest",sa.String(64),nullable=False),
        sa.Column("expires_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("revoked_at",sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id","conversation_id"],["conversations.tenant_id","conversations.id"]),
        sa.UniqueConstraint("tenant_id","conversation_id"),
        sa.UniqueConstraint("token_digest"))
    with op.batch_alter_table("messages") as batch:
        batch.add_column(sa.Column("client_message_id",sa.Uuid()))
        batch.create_unique_constraint("uq_messages_tenant_id_conversation_id_client_message_id",
            ["tenant_id","conversation_id","client_message_id"])


def downgrade():
    with op.batch_alter_table("messages") as batch:
        batch.drop_constraint("uq_messages_tenant_id_conversation_id_client_message_id",type_="unique")
        batch.drop_column("client_message_id")
    op.drop_table("customer_chat_access")
