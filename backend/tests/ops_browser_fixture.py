"""Explicit synthetic browser fixture: no live TMS, data, or customer contact."""
import json
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import uvicorn
from app.agent.service import AgentService
from app.config import Settings
from app.database import Base,make_engine,make_session_factory
from app.evaluation.replay import ReplayTMS,REFERENCE_DATE
from app.main import create_app
from app.models import Conversation,Tenant,EvaluationRun,Reminder
from app.agent.reminders import tick
from sqlalchemy import select
from app.tms.service import TMSService,utcnow

def main():
    with TemporaryDirectory(prefix="ndr-ops-smoke-") as directory:
        setting=Settings(database_url="sqlite:///"+directory+"/fixture.db",ops_api_key=token_urlsafe(32),
            pii_hmac_secret=token_urlsafe(32),pii_encryption_key=Fernet.generate_key().decode(),
            enable_agent_reminders=False,enable_tms_ops_writes=True,
            enable_voice_sandbox=os.getenv("NDR_VOICE_FIXTURE")=="true")
        engine=make_engine(setting.database_url.get_secret_value());Base.metadata.create_all(engine)
        factory=make_session_factory(engine)
        cases=[
            ("CUSTOMER_NOT_REACHABLE","en","Juniper Home","Lucknow"),
            ("ADDRESS_ISSUE","hi","Cedar Store","Delhi"),
            ("FUTURE_DELIVERY_REQUESTED","en","Olive Living","Mumbai"),
            ("CUSTOMER_REFUSED","ta","Urban Nest","Chennai"),
            ("COD_NOT_READY","hinglish","Everyday Goods","Noida"),
            ("CUSTOMER_NOT_REACHABLE","en","Bluebird","Pune"),
            ("ADDRESS_ISSUE","en","Juniper Home","Jaipur"),
            ("CUSTOMER_NOT_REACHABLE","en","Cedar Store","Bengaluru"),
            ("CUSTOMER_REFUSED","en","Olive Living","Lucknow"),
            ("FUTURE_DELIVERY_REQUESTED","en","Bluebird","Delhi")]
        sandbox=ReplayTMS([{"reason_code":reason,"language":lang,"brand":brand,"city":city}
            for reason,lang,brand,city in cases])
        tms=TMSService(setting,factory,None,client_builder=sandbox.client)
        agent=AgentService(tms,today_provider=lambda:REFERENCE_DATE,now_provider=lambda:utcnow()-timedelta(minutes=12))
        app=create_app(setting)
        with TestClient(app) as client:
            app.state.agent_service=agent
            ids=[agent.start_eval("REPLAY-AWB-%04d"%i,sandbox.key)[0] for i in range(1,len(cases)+1)]
            with factory() as db:
                tid=db.get(Conversation,ids[0]).tenant_id
                slug=db.get(Tenant,tid).slug
            report_file=os.getenv("NDR_OPS_EVAL_REPORT")
            if report_file:
                # Explicit local aggregate fixture, no raw dataset or actual external traffic.
                with factory.begin() as db:
                    db.add(EvaluationRun(tenant_id=tid,report=json.loads(Path(report_file).read_text())))
            headers={"X-Ops-Key":setting.ops_api_key.get_secret_value(),"X-Tenant":slug}
            for i in [2,5]:
                agent.handle(ids[i],"Tomorrow evening");agent.handle(ids[i],"Yes correct")
            agent.handle(ids[8],"I never ordered this");agent.handle(ids[8],"Yes correct")
            agent.handle(ids[0],"Tomorrow evening")
            agent.handle(ids[7],"Tomorrow morning");sandbox.lost_response=True;sandbox.fail_read_after_write=True
            agent.handle(ids[7],"Yes correct");sandbox.fail_read_after_write=False
            sandbox.lost_response=False
            client.post(f"/api/ops/worklist/{ids[6]}/takeover",headers=headers,json={"expected_version":0})
            r=client.post(f"/api/ops/conversations/{ids[0]}/customer-access",headers=headers)
            assert r.status_code==200
            voice_tokens={}
            if setting.enable_voice_sandbox:
                setting.handoff_after_seconds=1
                now=utcnow()
                for index,language in [(1,"hi"),(3,"ta"),(9,"en")]:
                    token=client.post(f"/api/ops/conversations/{ids[index]}/customer-access",headers=headers).json()["access_token"]
                    voice_tokens[language]=token
                    with factory.begin() as db:
                        db.scalar(select(Reminder).where(Reminder.conversation_id==ids[index])).due_at=now-timedelta(seconds=10)
                tick(agent,now-timedelta(seconds=3));tick(agent,now-timedelta(seconds=1))
            path=Path(os.environ["NDR_OPS_FIXTURE_FILE"])
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,"w") as file:
                json.dump({"key":headers["X-Ops-Key"],"tenant":slug,"token":r.json()["access_token"],"voice_tokens":voice_tokens},file)
        previous=app.router.lifespan_context
        @asynccontextmanager
        async def lifespan(app):
            async with previous(app):
                app.state.agent_service=agent
                yield
        app.router.lifespan_context=lifespan
        uvicorn.run(app,host="127.0.0.1",port=8000,access_log=False)
if __name__=="__main__":
    main()
