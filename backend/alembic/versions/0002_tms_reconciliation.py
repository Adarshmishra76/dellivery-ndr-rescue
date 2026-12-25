"""Persist TMS remote state, reconciliation dedupe, and fenced operation leases."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("shipments", sa.Column("last_synced_at", sa.DateTime(timezone=True)))
    op.add_column("shipments", sa.Column("next_attempt_date", sa.String(10)))
    op.add_column("shipments", sa.Column("next_attempt_slot", sa.String(16)))
    with op.batch_alter_table("shipment_timeline") as batch:
        batch.add_column(sa.Column("remote_fingerprint", sa.String(64)))
        batch.add_column(sa.Column("remote_at", sa.DateTime(timezone=True)))
        batch.create_unique_constraint("uq_shipment_timeline_tenant_id_shipment_id_remote_fingerprint",
                                       ["tenant_id", "shipment_id", "remote_fingerprint"])
    op.add_column("tms_operations", sa.Column("lease_until", sa.DateTime(timezone=True)))
    op.add_column("tms_operations", sa.Column("claim_token", sa.Uuid()))


def downgrade():
    op.drop_column("tms_operations", "claim_token")
    op.drop_column("tms_operations", "lease_until")
    with op.batch_alter_table("shipment_timeline") as batch:
        batch.drop_constraint("uq_shipment_timeline_tenant_id_shipment_id_remote_fingerprint", type_="unique")
        batch.drop_column("remote_at")
        batch.drop_column("remote_fingerprint")
    op.drop_column("shipments", "next_attempt_slot")
    op.drop_column("shipments", "next_attempt_date")
    op.drop_column("shipments", "last_synced_at")
