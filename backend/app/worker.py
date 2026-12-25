"""Production worker: recover all due operations; poll only an explicitly configured tenant."""
import logging
from datetime import datetime, timezone, timedelta
from sqlalchemy import and_, or_, select
from app.enums import OperationState
from app.models import Tenant, TMSOperation
from app.tms.operations import MAX_AUTOMATIC_CLAIMS

logger = logging.getLogger("ndr")


def recover_due(agent, limit=20):
    now = datetime.now(timezone.utc)
    with agent.factory() as db:
        rows = list(db.execute(select(TMSOperation.tenant_id, TMSOperation.id)
            .where(or_(
                and_(TMSOperation.state == OperationState.PENDING,
                     TMSOperation.created_at <= now - timedelta(seconds=30),
                     TMSOperation.attempt_count < MAX_AUTOMATIC_CLAIMS),
                and_(TMSOperation.state == OperationState.UNKNOWN,
                     TMSOperation.attempt_count < MAX_AUTOMATIC_CLAIMS,
                     or_(TMSOperation.next_recovery_at.is_(None), TMSOperation.next_recovery_at <= now)),
                and_(TMSOperation.state == OperationState.IN_FLIGHT,
                     TMSOperation.lease_until <= now)))
            .order_by(TMSOperation.created_at, TMSOperation.id).limit(limit)))
    count = 0
    for tenant_id, operation_id in rows:
        try:
            agent.ops.execute(tenant_id, operation_id, automatic=True)
            count += 1
        except Exception:
            # No reason strings, payloads, IDs or credentials in logs.
            logger.error("recovery_operation_issue")
    return count


def poll_named(agent, slug):
    with agent.factory() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == slug,
            Tenant.tms_key_fingerprint.is_not(None)))
        if tenant is None:
            return None
        tenant_id = tenant.id
    # Never scan every evaluator tenant. They are accessed by specific AWB.
    return agent.tms.poll(tenant_id, statuses=("open", "closed"))
