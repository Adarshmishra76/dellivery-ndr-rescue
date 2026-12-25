"""Production wiring and security regressions; no external sandbox credentials."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from uuid import UUID
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from app.config import Settings
from app.database import make_engine
from app.http_security import SafeHTTPMiddleware
from app.main import create_app
from app.models import TMSOperation
from app.tms.service import utcnow
from app.worker import recover_due,poll_named
from test_ops import ops,detail


def test_prod_config_rejects_unsafe_origins_and_sqlite(settings):
    args = dict(app_env="production", database_url="postgresql://localhost/test_db",
        ops_api_key=settings.ops_api_key, pii_hmac_secret=settings.pii_hmac_secret,
        pii_encryption_key=Fernet.generate_key().decode(), allowed_origins="")
    cfg=Settings(**args)
    assert cfg.database_url.get_secret_value().startswith("postgresql+psycopg://")
    for bad in ({"allowed_origins":"*"},{"allowed_origins":"http://example.com"},
               {"database_url":"sqlite:///test.db"},
               {"tms_base_url":"https://example.com"},
               {"pii_hmac_secret":settings.ops_api_key}):
        with pytest.raises(ValidationError):Settings(**{**args,**bad})


def test_frontend_mount_preserves_api_and_rejects_disabled_eval(settings,migrated,tmp_path):
    (tmp_path/"assets").mkdir();(tmp_path/"voice").mkdir()
    (tmp_path/"index.html").write_text("<html><title>Test UI</title></html>")
    (tmp_path/"assets"/"app.js").write_text("console.log('demo')")
    (tmp_path/"voice"/"demo-en.mp3").write_bytes(b"fixture")
    cfg=settings.model_copy(update={"serve_frontend":True,"frontend_dir":str(tmp_path),"app_env":"production","allowed_origins":""})
    with TestClient(create_app(cfg)) as api:
        for path in ("/","/ops"):
            r=api.get(path)
            assert r.status_code==200 and "Test UI" in r.text
            assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
            assert r.headers["strict-transport-security"]=="max-age=31536000"
            assert "microphone=()" in r.headers["permissions-policy"]
        assert api.get("/assets/app.js").status_code==200
        assert api.get("/voice/demo-en.mp3").status_code==200
        assert api.get("/api/unknown").status_code==404
        assert api.post("/api/eval/conversations",json={}).status_code==404
        assert api.get("/docs").status_code==404
        assert api.get("/health/live").json()=={"status":"ok"}
        api.app.state.redis.ping=lambda:True
        assert api.get("/health/ready").status_code==200
        with migrated.begin() as db:db.execute(text("UPDATE alembic_version SET version_num='0005'"))
        try:
            assert api.get("/health/ready").status_code==503
        finally:
            with migrated.begin() as db:db.execute(text("UPDATE alembic_version SET version_num='0007'"))


def test_missing_frontend_errors(settings,tmp_path):
    with pytest.raises(RuntimeError,match="Frontend build"):
        create_app(settings.model_copy(update={"serve_frontend":True,"frontend_dir":str(tmp_path)}))


def test_large_and_invalid_body_redacted(client):
    secret="SECRET_MARKER_42"
    r=client.post("/api/customer/messages",content=secret*10000,headers={"Content-Type":"application/json"})
    assert r.status_code==413 and secret not in r.text
    assert r.headers["cache-control"]=="no-store"
    r=client.post("/api/customer/messages",content=secret,headers={"Content-Type":"application/json"})
    assert r.status_code in {401,422} and secret not in r.text


def test_chunked_body_is_bounded_without_dispatch():
    async def run():
        called=[];sent=[]
        async def inner(*_):called.append(True)
        events=iter([{"type":"http.request","body":b"x"*9,"more_body":True},
                     {"type":"http.request","body":b"y"*9,"more_body":False}])
        async def receive():return next(events)
        async def send(event):sent.append(event)
        scope={"type":"http","method":"POST","headers":[],"path":"/api/demo"}
        await SafeHTTPMiddleware(inner,max_body_bytes=16)(scope,receive,send)
        assert not called and sent[0]["status"]==413
    asyncio.run(run())


def test_error_wrapper_prevents_secret_exception_leak():
    async def run():
        sent=[]
        async def inner(*_):raise RuntimeError("SECRET_MARKER")
        async def receive():return {"type":"http.disconnect"}
        async def send(event):sent.append(event)
        await SafeHTTPMiddleware(inner,production=True)({"type":"http","method":"GET","headers":[]},receive,send)
        assert sent[0]["status"]==500 and b"SECRET_MARKER" not in sent[1]["body"]
    asyncio.run(run())


def test_recovery_worker_due_only_and_isolated_named_poll(ops,migrated):
    api,agent,sandbox,ids,h,tid=ops
    agent.handle(ids[0],"Tomorrow evening")
    sandbox.lost_response=True;sandbox.fail_read_after_write=True
    agent.handle(ids[0],"Yes correct")
    result=detail(api,h,ids[0])["operations"][0]
    opid=UUID(result["operation_id"])
    assert recover_due(agent)==0
    with migrated.begin() as db:db.get(TMSOperation,opid).next_recovery_at=utcnow()-timedelta(seconds=1)
    sandbox.fail_read_after_write=False
    assert recover_due(agent)==1
    assert sandbox.effects["REPLAY-AWB-0001"]==1
    assert recover_due(agent)==0
    assert poll_named(agent,"missing")==None


def test_concurrent_duplicate_confirmations(ops,migrated):
    # PostgreSQL tenant/operation locks are the production guarantee.
    with migrated() as db:
        if db.bind.dialect.name!="postgresql":pytest.skip("requires PostgreSQL transaction locks")
    api,agent,sandbox,ids,h,tid=ops
    agent.handle(ids[0],"Tomorrow evening")
    def turn():
        from app.tms.errors import DomainError
        try:agent.handle(ids[0],"Yes correct")
        except DomainError as e:
            assert e.code in {"STALE_PROPOSAL","UNRESOLVED_OPERATION_EXISTS","STALE_CONFIRMATION"}
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda n:turn(),range(4)))
    assert sandbox.effects["REPLAY-AWB-0001"]==1
    assert detail(api,h,ids[0])["operations"][0]["state"]=="SUCCEEDED"


def test_recovery_worker_gives_new_foreground_operation_grace(ops,migrated):
    from app.enums import Action,OperationState
    from app.evaluation.replay import REFERENCE_DATE
    api,agent,sandbox,ids,h,tid=ops;cid=ids[0]
    agent.handle(cid,"Tomorrow evening")
    d=detail(api,h,cid)
    oid=agent.ops.prepare(tid,cid,Action.REATTEMPT,d["case"]["version"],
        {"date":(REFERENCE_DATE+timedelta(days=1)).isoformat(),"slot":"evening"},confirmed=True)
    assert recover_due(agent)==0
    assert sandbox.effects["REPLAY-AWB-0001"]==0
    with migrated.begin() as db:db.get(TMSOperation,oid).created_at=utcnow()-timedelta(seconds=40)
    assert recover_due(agent)==1
    assert sandbox.effects["REPLAY-AWB-0001"]==1
