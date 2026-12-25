"""Read the tenant's saved aggregate reports. Only the private CLI can publish."""
from fastapi import APIRouter,Depends,Query
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database import get_db
from app.dependencies import require_tenant
from app.models import EvaluationRun,Tenant
from app.tms.service import aware

router=APIRouter(prefix="/api/ops/evaluations",tags=["Offline evaluation"])


@router.get("")
def reports(tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db),limit:int=Query(5,ge=1,le=20)):
    rows=db.scalars(select(EvaluationRun).where(EvaluationRun.tenant_id==tenant.id)
        .order_by(EvaluationRun.created_at.desc(),EvaluationRun.id.desc()).limit(limit))
    return {"data":[{"id":str(r.id),"created_at":aware(r.created_at).isoformat(),"report":r.report} for r in rows]}
