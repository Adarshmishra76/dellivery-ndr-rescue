from datetime import timedelta
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.agent.service import AgentService
from app.agent.reminders import tick
from app.evaluation.replay import ReplayTMS,REFERENCE_DATE,REFERENCE_TIME
from app.main import create_app
from app.models import Conversation,CustomerChatAccess,Message,Tenant
from app.tms.service import TMSService,utcnow


@pytest.fixture
def web(migrated,settings):
    sandbox=ReplayTMS([{"reason_code":"CUSTOMER_NOT_REACHABLE","language":"en"},
                       {"reason_code":"ADDRESS_ISSUE","language":"hi"}])
    tms=TMSService(settings,migrated,None,client_builder=sandbox.client)
    agent=AgentService(tms,today_provider=lambda:REFERENCE_DATE,now_provider=lambda:REFERENCE_TIME)
    tid=tms.register_key("customer-test","Customer test",sandbox.key)
    ids=[]
    for awb in ["REPLAY-AWB-0001","REPLAY-AWB-0002"]:
        tms.ingest_awb(tid,awb)
    with migrated() as db:
        from app.models import NDREvent,Shipment
        ids=[db.scalar(select(Conversation.id).join(NDREvent).join(Shipment).where(
            Conversation.tenant_id==tid,Shipment.awb==awb)) for awb in ["REPLAY-AWB-0001","REPLAY-AWB-0002"]]
    with TestClient(create_app(settings.model_copy(update={"enable_agent_reminders":False}))) as api:
        api.app.state.agent_service=agent
        ops={"X-Tenant":"customer-test","X-Ops-Key":settings.ops_api_key.get_secret_value()}
        yield api,agent,sandbox,ids,ops
    sandbox.close()


def issue(web,index=0):
    api,_,_,ids,ops=web
    r=api.post(f"/api/ops/conversations/{ids[index]}/customer-access",headers=ops)
    assert r.status_code==200,r.text
    return {"Authorization":"Bearer "+r.json()["access_token"]}


def send(api,headers,text,version,mid=None):
    return api.post("/api/customer/messages",headers=headers,json={
        "text":text,"expected_version":version,"client_message_id":str(mid or uuid4())})


def snapshot(api,headers,after=0,limit=100):
    r=api.get(f"/api/customer/chat?after={after}&limit={limit}",headers=headers)
    assert r.status_code==200,r.text
    return r.json()


def test_scoped_access_initial_message_and_hash(web,migrated):
    api,_,_,ids,ops=web
    assert api.get("/api/customer/chat").status_code==401
    assert api.post(f"/api/ops/conversations/{ids[0]}/customer-access").status_code==401
    assert api.post(f"/api/ops/conversations/{ids[0]}/customer-access",headers={**ops,"X-Tenant":"demo"}).status_code==404
    h=issue(web)
    data=snapshot(api,h)
    assert data["conversation_id"]==str(ids[0]) and data["state"]=="AWAITING_CUSTOMER"
    assert data["messages"][0]["actor"]=="AGENT" and "REPLAY-AWB-0001"==data["shipment"]["awb"]
    assert "phone" not in data["shipment"] and "tms_api_key" not in str(data)
    other=snapshot(api,issue(web,1))
    assert other["conversation_id"]==str(ids[1]) and other["language"]=="hi"
    with migrated() as db:
        rows=db.scalars(select(CustomerChatAccess)).all()
        assert all(len(r.token_digest)==64 and h["Authorization"][7:]!=r.token_digest for r in rows)


def test_confirmation_dedup_and_cursor(web):
    api,_,sandbox,_,_=web
    h=issue(web);s=snapshot(api,h)
    mid=uuid4()
    assert send(api,h,"Tomorrow evening",s["version"],mid).status_code==200
    assert send(api,h,"Tomorrow evening",s["version"],mid).status_code==200
    assert send(api,h,"Different content",s["version"],mid).status_code==409
    p=snapshot(api,h)
    assert p["proposal"]["fields"]=={"date":"2026-12-25","slot":"evening"}
    assert len([m for m in p["messages"] if m["actor"]=="CUSTOMER"])==1
    assert sandbox.effects["REPLAY-AWB-0001"]==0
    assert send(api,h,"Yes, correct",s["version"]).status_code==409
    confirmed=uuid4()
    assert send(api,h,"Yes, correct",p["proposal"]["version"],confirmed).status_code==200
    assert send(api,h,"Yes, correct",p["proposal"]["version"],confirmed).status_code==200
    data=snapshot(api,h)
    assert data["state"]=="RESOLVED" and data["proposal"] is None
    assert sandbox.effects["REPLAY-AWB-0001"]==1 and data["shipment"]["next_attempt_slot"]=="evening"
    first=snapshot(api,h,limit=1)
    assert first["has_more"] and first["next_after"]==1
    rest=snapshot(api,h,after=first["next_after"])
    assert len(first["messages"])+len(rest["messages"])==len(data["messages"])


def test_rotate_revoke_expire(web,migrated):
    api,_,_,ids,ops=web
    a=issue(web);b=issue(web)
    assert api.get("/api/customer/chat",headers=a).status_code==401
    assert api.get("/api/customer/chat",headers=b).status_code==200
    assert api.post(f"/api/ops/conversations/{ids[0]}/customer-access/revoke",headers=ops).status_code==200
    assert api.get("/api/customer/chat",headers=b).status_code==401
    c=issue(web)
    with migrated.begin() as db:
        row=db.scalar(select(CustomerChatAccess).where(CustomerChatAccess.conversation_id==ids[0]))
        row.expires_at=utcnow()-timedelta(seconds=1)
    assert api.get("/api/customer/chat",headers=c).status_code==401
    assert send(api,c,"STOP",0).status_code==401


def test_stop_and_reminder(web):
    api,agent,sandbox,_,_=web
    h=issue(web);s=snapshot(api,h)
    tick(agent,REFERENCE_TIME+timedelta(hours=1))
    p=snapshot(api,h,after=s["next_after"])
    assert len(p["messages"])==1
    tick(agent,REFERENCE_TIME+timedelta(hours=1,seconds=5))
    assert snapshot(api,h,after=p["next_after"])["messages"]==[]
    assert send(api,h,"STOP",9999).status_code==200
    data=snapshot(api,h)
    assert data["shipment"]["opted_out"] and data["state"]=="OPTED_OUT"
    assert send(api,h,"Hello",data["version"]).status_code==200
    assert snapshot(api,h,after=data["next_after"])["messages"]==[]
    assert sandbox.effects["REPLAY-AWB-0001"]==1


def test_stale_confirmation_after_correction(web):
    api,_,sandbox,_,_=web
    h=issue(web);s=snapshot(api,h)
    send(api,h,"Tomorrow evening",s["version"])
    p=snapshot(api,h)
    send(api,h,"Tomorrow morning",p["version"])
    assert send(api,h,"Yes, correct",p["version"]).status_code==409
    current=snapshot(api,h)
    assert current["proposal"]["fields"]["slot"]=="morning"
    assert sandbox.effects["REPLAY-AWB-0001"]==0
