"""Tenant and brand scoped knowledge articles with portable local vectors."""
from alembic import op
import sqlalchemy as sa

revision="0007"
down_revision="0006"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("knowledge_articles",
        sa.Column("id",sa.Uuid(),primary_key=True),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.Column("tenant_id",sa.Uuid(),sa.ForeignKey("tenants.id"),nullable=False),
        sa.Column("brand",sa.String(128),nullable=False),
        sa.Column("slug",sa.String(64),nullable=False),
        sa.Column("topic",sa.String(32),nullable=False),
        sa.Column("language",sa.String(16),nullable=False),
        sa.Column("title",sa.String(160),nullable=False),
        sa.Column("body",sa.Text(),nullable=False),
        sa.Column("source",sa.String(160),nullable=False),
        sa.Column("vector",sa.JSON(),nullable=False),
        sa.Column("version",sa.Integer(),nullable=False),
        sa.UniqueConstraint("tenant_id","brand","slug","language"),
        sa.CheckConstraint("version >= 1",name="positive_version"),
        sa.CheckConstraint("language IN ('en','hi','hinglish','ta')",name="knowledge_language"))
    op.create_index("ix_knowledge_tenant_brand","knowledge_articles",["tenant_id","brand"])

def downgrade():
    op.drop_index("ix_knowledge_tenant_brand",table_name="knowledge_articles")
    op.drop_table("knowledge_articles")
