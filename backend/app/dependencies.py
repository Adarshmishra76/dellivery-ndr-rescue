"""A development-only ops access gate and tenant lookup."""
import hmac
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Tenant


def require_tenant(
    request: Request,
    db: Session = Depends(get_db),
    ops_key: str | None = Header(None, alias="X-Ops-Key"),
    tenant_slug: str | None = Header(None, alias="X-Tenant"),
) -> Tenant:
    expected = request.app.state.settings.ops_api_key.get_secret_value()
    if not ops_key or not hmac.compare_digest(ops_key.encode(), expected.encode()):
        raise HTTPException(401, detail="Unauthorized")
    if not tenant_slug or len(tenant_slug) > 64:
        raise HTTPException(400, detail="A valid X-Tenant header is required")
    tenant = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
    if tenant is None:
        raise HTTPException(404, detail="Tenant not found")
    return tenant
