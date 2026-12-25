"""Opt-in live evaluator smoke: creates an isolated sandbox and one synthetic NDR."""
import argparse
from datetime import timedelta
from uuid import uuid4
from fastapi.testclient import TestClient
from redis import Redis
from app.agent.service import ist_today
from app.config import Settings
from app.database import make_engine, make_session_factory
from app.main import create_app
from app.models import Tenant
from app.tms.service import TMSService
from app.tms.errors import DomainError, TMSError


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",action="store_true")
    if not parser.parse_args().run:
        raise SystemExit("Explicit --run required. Creates a separate sandbox and synthetic shipment.")
    settings=Settings().model_copy(update={"enable_eval_hooks":True,"enable_agent_reminders":False,"gemini_api_key":None})
    engine=make_engine(settings.database_url.get_secret_value())
    factory=make_session_factory(engine)
    redis=Redis.from_url(settings.redis_url.get_secret_value(),socket_timeout=3,socket_connect_timeout=3)
    svc=TMSService(settings,factory,redis)
    try:
        tid=svc.create_sandbox_tenant("eval-smoke-"+uuid4().hex[:12],"Isolated Phase 4 evaluator test")
        with factory() as db:
            key=svc.privacy.decrypt(db.get(Tenant,tid).tms_key_ciphertext)
        with svc.client_for_tenant(tid) as client:
            event=client.create_test_ndr("CUSTOMER_NOT_REACHABLE","en")
        day=ist_today()+timedelta(days=1)
        if day.weekday()==6: day+=timedelta(days=1)
        with TestClient(create_app(settings)) as api:
            r=api.post("/api/eval/conversations",json={"awb":event.awb,"tms_api_key":key})
            if not r.is_success: raise SystemExit("Evaluator start failed: HTTP "+str(r.status_code))
            body=r.json()
            assert set(body)=={"conversation_id","messages"} and body["messages"]
            path="/api/eval/conversations/"+body["conversation_id"]+"/messages"
            r=api.post(path,json={"text":day.isoformat()+" evening"})
            assert r.is_success and "confirm" in r.json()["messages"][0]["text"].lower()
            with svc.client_for_tenant(tid) as client:
                remote=client.shipment(event.awb)
            assert not any(e.event=="REATTEMPT_SCHEDULED" for e in remote.timeline)
            r=api.post(path,json={"text":"Yes, correct"})
            assert r.is_success and set(r.json())=={"messages"}
            r=api.post(path,json={"text":"Yes, correct"})
            assert r.is_success
        with svc.client_for_tenant(tid) as client:
            remote=client.shipment(event.awb)
        assert remote.next_attempt and remote.next_attempt.date==day
        assert remote.next_attempt.slot=="evening"
        assert sum(e.event=="REATTEMPT_SCHEDULED" for e in remote.timeline)==1
        print("LIVE_EVAL_SMOKE_OK: exact endpoints, no early write, one verified schedule, no duplicate")
    except (TMSError,DomainError) as exc:
        raise SystemExit(exc.code) from None
    finally:
        redis.close()
        engine.dispose()


if __name__=="__main__":
    main()
