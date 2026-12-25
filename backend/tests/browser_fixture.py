"""Offline synthetic browser fixture. Run explicitly; never use a live DB or real customers."""
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from secrets import token_urlsafe
from cryptography.fernet import Fernet
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.config import Settings
from app.database import Base,make_engine,make_session_factory
from app.agent.service import AgentService
from app.evaluation.replay import ReplayTMS,REFERENCE_DATE,REFERENCE_TIME
from app.main import create_app
from app.models import Conversation
from app.tms.service import TMSService
with TemporaryDirectory() as directory:
    settings=Settings(database_url='sqlite:///'+directory+'/demo.db',ops_api_key=token_urlsafe(32),pii_hmac_secret=token_urlsafe(32),pii_encryption_key=Fernet.generate_key().decode(),enable_agent_reminders=False)
    engine=make_engine(settings.database_url.get_secret_value());Base.metadata.create_all(engine)
    factory=make_session_factory(engine)
    sandbox=ReplayTMS([{"reason_code":"CUSTOMER_NOT_REACHABLE","language":"en","brand":"Juniper Home","city":"Lucknow"},{"reason_code":"ADDRESS_ISSUE","language":"hi","brand":"Cedar Store","city":"Delhi"}])
    tms=TMSService(settings,factory,None,client_builder=sandbox.client)
    agent=AgentService(tms,today_provider=lambda:REFERENCE_DATE,now_provider=lambda:REFERENCE_TIME)
    app=create_app(settings)
    with TestClient(app) as client:
        app.state.agent_service=agent
        ids=[]
        for awb in ["REPLAY-AWB-0001","REPLAY-AWB-0002"]:
            cid,_=agent.start_eval(awb,sandbox.key)
            with factory() as db:
                slug=db.get(Conversation,cid).ndr_event.shipment.tenant.slug
            r=client.post(f"/api/ops/conversations/{cid}/customer-access",headers={"X-Ops-Key":settings.ops_api_key.get_secret_value(),"X-Tenant":slug})
            assert r.status_code==200,r.text
            ids.append(r.json()["access_token"])
        path=Path(os.environ["NDR_E2E_TOKEN_FILE"])
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,"w") as f: f.write("\n".join(ids))
    # Start normal lifespan and replace agent only for isolated fixture.
    old=app.router.lifespan_context
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def lifespan(app):
        async with old(app):
            app.state.agent_service=agent
            yield
    app.router.lifespan_context=lifespan
    uvicorn.run(app,host="127.0.0.1",port=8000,access_log=False)
