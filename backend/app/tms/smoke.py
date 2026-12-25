"""Opt-in live sandbox smoke. Always creates its own tenant and synthetic shipment."""
import argparse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from uuid import uuid4
from redis import Redis
from sqlalchemy import select
from app.config import Settings
from app.database import make_engine, make_session_factory
from app.enums import Action
from app.models import Conversation, NDREvent
from app.tms.errors import DomainError, TMSError
from app.tms.service import TMSService
from app.tms.operations import OperationService


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",action="store_true",help="Create isolated sandbox tenant and reschedule one synthetic shipment")
    if not parser.parse_args().run:
        raise SystemExit("Explicit --run required; no remote mutations otherwise.")
    settings=Settings()
    engine=make_engine(settings.database_url.get_secret_value())
    redis=Redis.from_url(settings.redis_url.get_secret_value(),socket_timeout=3,socket_connect_timeout=3)
    factory=make_session_factory(engine)
    svc=TMSService(settings,factory,redis)
    try:
        tid=svc.create_sandbox_tenant("smoke-"+uuid4().hex[:12],"Isolated Phase 3 smoke test")
        print("Tenant created, credential encrypted",flush=True)
        with svc.client_for_tenant(tid) as client:
            pages=client.iter_ndr_pages(per_page=50)
            first,second=next(pages),next(pages)
            assert first.page==1 and second.page==2
            print("Two live feed pages verified",flush=True)
            event=client.create_test_ndr("CUSTOMER_NOT_REACHABLE","en")
        svc.ingest_awb(tid,event.awb)
        with factory() as db:
            conv=db.scalar(select(Conversation).join(NDREvent,NDREvent.id==Conversation.ndr_event_id)
                           .where(Conversation.tenant_id==tid,NDREvent.source_ndr_id==event.ndr_id))
            cid=conv.id
        day=datetime.now(ZoneInfo("Asia/Kolkata")).date()
        if day.weekday()==6: day+=timedelta(days=1)
        operations=OperationService(svc)
        data={"date":day.isoformat(),"slot":"evening"}
        op=operations.prepare(tid,cid,Action.REATTEMPT,0,data,confirmed=True,manual=True)
        result=operations.execute(tid,op)
        if result["state"]!="SUCCEEDED":
            result=operations.execute(tid,op)
        assert result["state"]=="SUCCEEDED", "Write not verified; operation preserved for inspection"
        assert operations.prepare(tid,cid,Action.REATTEMPT,0,data,confirmed=True,manual=True)==op
        assert operations.execute(tid,op)["state"]=="SUCCEEDED"
        with svc.client_for_tenant(tid) as client:
            remote=client.shipment(event.awb)
        assert sum(e.event=="REATTEMPT_SCHEDULED" for e in remote.timeline)==1
        print("Verified genuine sandbox update and exactly one remote re-attempt event",flush=True)
    except (DomainError,TMSError) as exc:
        raise SystemExit(exc.code) from None
    finally:
        redis.close(); engine.dispose()


if __name__=="__main__":
    main()
