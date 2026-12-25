"""Versioned brand configuration and aggregate evaluation history."""
from alembic import op
import sqlalchemy as sa

revision="0005"
down_revision="0004"
branch_labels=None
depends_on=None


def upgrade():
    op.add_column("brand_configs",sa.Column("version",sa.Integer(),nullable=False,server_default="0"))
    op.create_table("evaluation_runs",
        sa.Column("id",sa.Uuid(),primary_key=True),
        sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.Column("tenant_id",sa.Uuid(),sa.ForeignKey("tenants.id"),nullable=False),
        sa.Column("report",sa.JSON(),nullable=False))
    op.create_index("ix_evaluation_runs_tenant_created","evaluation_runs",["tenant_id","created_at"])


def downgrade():
    op.drop_index("ix_evaluation_runs_tenant_created",table_name="evaluation_runs")
    op.drop_table("evaluation_runs")
    with op.batch_alter_table("brand_configs") as batch:
        batch.drop_column("version")
