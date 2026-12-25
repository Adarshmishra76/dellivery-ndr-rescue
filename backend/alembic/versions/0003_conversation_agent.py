"""Store evaluation capability and last behavioral classification."""
from alembic import op
import sqlalchemy as sa
revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("conversations", sa.Column("eval_access", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("conversations", sa.Column("last_behavior", sa.String(48)))


def downgrade():
    op.drop_column("conversations", "last_behavior")
    op.drop_column("conversations", "eval_access")
