"""Opt-in verification of the actual official mock TMS with a fresh sandbox.

Only use a disposable database and a local running server of this project.
Creates one sandbox tenant and one synthetic NDR. Never prints keys, AWBs,
customer data or API bodies. Not part of pytest or CI.
"""
from argparse import ArgumentParser
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from secrets import token_hex
import httpx
from redis import Redis
from sqlalchemy import select
from sqlalchemy.engine import make_url
from app.config import Settings
from app.database import make_engine,make_session_factory
from app.models import Tenant,TMSOperation
from app.tms.service import TMSService
from app.enums import OperationState

def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--allow-new-sandbox",action="store_true",required=True)
    parser.add_argument("--port",type=int,default=18000)
    args=parser.parse_args()
    cfg=Settings()
    dburl=cfg.database_url.get_secret_value()
    if not (make_url(dburl).database or "").endswith("_test"):
        raise SystemExit("Use a disposable DB ending _test")
    if cfg.tms_base_url!="https://d2fx6o52qv8n2b.cloudfront.net":
        raise SystemExit("Official TMS sandbox only")
    engine=make_engine(dburl);factory=make_session_factory(engine)
    cache=Redis.from_url(cfg.redis_url.get_secret_value(),socket_connect_timeout=2,socket_timeout=2)
    service=TMSService(cfg,factory,cache)
    try:
        tid=service.create_sandbox_tenant("phase9-"+token_hex(6),"NDR Phase 9 synthetic verification")
        print("PASS: fresh official sandbox tenant created",flush=True)
        with factory() as db:
            key=service.privacy.decrypt(db.get(Tenant,tid).tms_key_ciphertext)
        with service.client_for_tenant(tid) as client:
            event=client.create_test_ndr("CUSTOMER_NOT_REACHABLE","en","Synthetic QA")
            awb=event.awb
            pin=client.pincode("110001")
            assert pin.pincode=="110001"
            initial=client.shipment(awb)
        print("PASS: synthetic NDR and official serviceability read",flush=True)
        base=f"http://127.0.0.1:{args.port}"
        with httpx.Client(base_url=base,timeout=180,trust_env=False) as api:
            assert api.get("/health/ready").status_code==200
            response=api.post("/api/eval/conversations",json={"awb":awb,"tms_api_key":key})
            assert response.status_code==200 and set(response.json())=={"conversation_id","messages"}
            data=response.json()
            assert data["messages"] and all(set(m)=={"text"} for m in data["messages"])
            path="/api/eval/conversations/"+data["conversation_id"]+"/messages"
            now=datetime.now(ZoneInfo("Asia/Kolkata")).date()
            target=now+timedelta(days=1)
            if target.weekday()==6:target+=timedelta(days=1)
            r=api.post(path,json={"text":target.isoformat()+" evening"})
            assert r.status_code==200 and set(r.json())=={"messages"}
            with service.client_for_tenant(tid) as client:
                before=client.shipment(awb)
                assert before.next_attempt==initial.next_attempt
            print("PASS: official evaluator start and no mutation before confirmation",flush=True)
            r=api.post(path,json={"text":"Yes correct"})
            assert r.status_code==200 and set(r.json())=={"messages"}
            with service.client_for_tenant(tid) as client:
                verified=client.shipment(awb)
                assert verified.next_attempt and verified.next_attempt.date==target and verified.next_attempt.slot=="evening"
            with factory() as db:
                ops=list(db.scalars(select(TMSOperation).where(TMSOperation.tenant_id==tid)))
                assert len(ops)==1 and ops[0].state==OperationState.SUCCEEDED
            r=api.post(path,json={"text":"Yes correct"})
            assert r.status_code==200
            with service.client_for_tenant(tid) as client:
                repeated=client.shipment(awb)
                assert repeated.next_attempt==verified.next_attempt
                assert len(repeated.timeline)==len(verified.timeline)
            print("PASS: confirmed reattempt verified in official TMS; duplicate confirmation has no extra remote event",flush=True)
    except Exception:
        # Some exceptions may include PII or provider body; don't echo them.
        raise SystemExit("Live sandbox verification interrupted; inspect private state, do not blindly repeat creation") from None
    finally:
        cache.close();engine.dispose()

if __name__=="__main__":
    main()
