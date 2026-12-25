from datetime import timedelta
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.agent.service import AgentService
from app.agent.reminders import tick
from app.enums import Action,Actor,ConversationState as State,Owner,OperationState
from app.evaluation.replay import ReplayTMS,REFERENCE_DATE,REFERENCE_TIME
from app.main import create_app
from app.models import Conversation,Message,TMSOperation,TimelineEvent,Tenant
from app.tms.service import TMSService,utcnow

@pytest.fixture
def ops(migrated,settings):
    sandbox=ReplayTMS([{"reason_code":"CUSTOMER_NOT_REACHABLE","language":"en"},
        {"reason_code":"ADDRESS_ISSUE","language":"hi"},{"reason_code":"CUSTOMER_REFUSED","language":"ta"}])
    tms=TMSService(settings,migrated,None,client_builder=sandbox.client)
    agent=AgentService(tms,today_provider=lambda:REFERENCE_DATE,now_provider=lambda:utcnow()-timedelta(minutes=10))
    ids=[agent.start_eval("REPLAY-AWB-%04d"%i,sandbox.key)[0] for i in range(1,4)]
    with migrated() as db:
        tenant_id=db.get(Conversation,ids[0]).tenant_id
        slug=db.get(Tenant,tenant_id).slug
    with TestClient(create_app(settings.model_copy(update={"enable_agent_reminders":False,"enable_tms_ops_writes":True}))) as api:
        api.app.state.agent_service=agent
        headers={"X-Ops-Key":settings.ops_api_key.get_secret_value(),"X-Tenant":slug}
        yield api,agent,sandbox,ids,headers,tenant_id
    sandbox.close()

def detail(api,h,cid):
    r=api.get(f"/api/ops/worklist/{cid}",headers=h)
    assert r.status_code==200,r.text
    return r.json()

def take(api,h,cid,version,action="takeover"):
    return api.post(f"/api/ops/worklist/{cid}/{action}",headers=h,json={"expected_version":version})

def send(api,h,cid,version,text,mid=None):
    return api.post(f"/api/ops/worklist/{cid}/messages",headers=h,json={"expected_version":version,
        "text":text,"client_message_id":str(mid or uuid4())})

def test_worklist_filters_pagination_isolation(ops):
    api,_,_,ids,h,_=ops
    assert api.get("/api/ops/worklist").status_code==401
    assert api.get(f"/api/ops/worklist/{ids[0]}",headers={**h,"X-Tenant":"demo"}).status_code==404
    r=api.get("/api/ops/worklist?per_page=1",headers=h)
    assert r.status_code==200,r.text
    assert r.json()["total"]==3 and r.json()["next_page"]==2
    data=api.get("/api/ops/worklist?q=REPLAY-AWB-0002&reason=ADDRESS_ISSUE&owner=AGENT",headers=h).json()
    assert data["total"]==1 and data["data"][0]["id"]==str(ids[1])
    assert api.get("/api/ops/worklist?q=%25",headers=h).json()["total"]==0 # literal wildcard
    assert api.get("/api/ops/worklist?state=HUMAN_HANDOFF",headers=h).json()["total"]==0
    case=detail(api,h,ids[0])
    assert case["messages"]["data"][0]["actor"]=="AGENT"
    assert "ciphertext" not in str(case) and "tms_key" not in str(case)

def test_takeover_invalidates_proposal_and_resume(ops):
    api,agent,sandbox,ids,h,_=ops;cid=ids[0]
    agent.handle(cid,"Tomorrow evening")
    old=detail(api,h,cid)["case"]["version"]
    assert take(api,h,cid,old).status_code==200
    d=detail(api,h,cid)
    assert d["case"]["owner"]=="HUMAN" and d["case"]["state"]=="HUMAN_HANDOFF"
    assert d["case"]["version"]==old+1
    assert agent.handle(cid,"Yes correct")==[]
    assert sandbox.effects["REPLAY-AWB-0001"]==0
    assert take(api,h,cid,old,"resume").status_code==409
    assert take(api,h,cid,d["case"]["version"],"resume").status_code==200
    new=detail(api,h,cid)
    assert new["case"]["owner"]=="AGENT" and new["case"]["state"]=="AWAITING_CUSTOMER"
    agent.handle(cid,"Yes correct")
    assert sandbox.effects["REPLAY-AWB-0001"]==0
    events=[x["event_type"] for x in detail(api,h,cid)["timeline"]["data"]]
    assert "HUMAN_TAKEOVER" in events and "AGENT_RESUMED" in events

def test_human_messages_encrypted_dedup_and_visible_to_customer(ops,migrated):
    api,agent,_,ids,h,_=ops;cid=ids[0]
    assert send(api,h,cid,0,"Checking delivery").status_code==409
    v=take(api,h,cid,0).json()["version"]
    access=api.post(f"/api/ops/conversations/{cid}/customer-access",headers=h).json()["access_token"]
    mid=uuid4()
    assert send(api,h,cid,v,"I can help check the delivery.",mid).status_code==200
    assert send(api,h,cid,v,"I can help check the delivery.",mid).json()["duplicate"]
    assert send(api,h,cid,v,"Different",mid).status_code==409
    assert send(api,h,cid,v,"We guarantee a refund and discount").status_code==409
    s=api.get("/api/customer/chat",headers={"Authorization":"Bearer "+access}).json()
    assert [m["actor"] for m in s["messages"]].count("HUMAN")==1
    with migrated() as db:
        row=db.scalar(select(Message).where(Message.client_message_id==mid))
        assert row.body_ciphertext!="I can help check the delivery."
        assert db.scalar(select(TimelineEvent).where(TimelineEvent.event_type=="HUMAN_MESSAGE")).actor==Actor.HUMAN
    agent.handle(cid,"STOP")
    assert send(api,h,cid,v,"Still there?").status_code==409
    assert take(api,h,cid,v,"resume").status_code==409

def test_reminder_cancelled_on_human_takeover(ops):
    api,agent,_,ids,h,_=ops
    cid=ids[0];take(api,h,cid,0)
    tick(agent,REFERENCE_TIME+timedelta(hours=2))
    d=detail(api,h,cid)
    assert len(d["messages"]["data"])==1 and d["case"]["owner"]=="HUMAN"

def test_verified_resolution_metrics_and_no_secret_operations(ops):
    api,agent,sandbox,ids,h,_=ops
    agent.handle(ids[0],"Tomorrow evening");agent.handle(ids[0],"Yes correct")
    agent.handle(ids[2],"I never ordered this");agent.handle(ids[2],"Yes correct")
    result=api.get("/api/ops/metrics",headers=h)
    assert result.status_code==200,result.text
    m=result.json()
    assert (m["contacted"],m["resolved"],m["rescued"],m["rto_confirmed"])==(3,2,1,1)
    assert m["rescue_percent"]==33.33 and m["avg_resolution_seconds"]>=0
    op=api.get("/api/ops/operations?state=SUCCEEDED",headers=h).json()
    assert op["total"]==2 and "idempotency_key" not in str(op) and "payload" not in str(op)
    assert api.get("/api/ops/worklist?operation_state=SUCCEEDED",headers=h).json()["total"]==2
    empty=api.get("/api/ops/metrics",headers={**h,"X-Tenant":"demo"}).json()
    assert empty["contacted"]==0 and empty["rescue_percent"] is None

def test_unknown_operation_takeover_blocks_resume_and_same_key_reconciliation(ops):
    api,agent,sandbox,ids,h,tid=ops;cid=ids[0]
    agent.handle(cid,"Tomorrow evening")
    sandbox.lost_response=True;sandbox.fail_read_after_write=True
    agent.handle(cid,"Yes correct")
    d=detail(api,h,cid)
    assert d["active_operation"] and d["operations"][0]["state"]=="UNKNOWN"
    assert take(api,h,cid,d["case"]["version"]).status_code==200
    d=detail(api,h,cid)
    assert take(api,h,cid,d["case"]["version"],"resume").status_code==409
    sandbox.fail_read_after_write=False
    opid=d["operations"][0]["operation_id"]
    r=api.post(f"/api/ops/operations/{opid}/reconcile",headers=h)
    assert r.status_code==200 and r.json()["state"]=="SUCCEEDED"
    d=detail(api,h,cid);assert d["case"]["owner"]=="HUMAN"
    r=take(api,h,cid,d["case"]["version"],"resume")
    assert r.status_code==200 and r.json()["state"]=="RESOLVED"
    assert sandbox.effects["REPLAY-AWB-0001"]==1
    assert len({key for _,key,_ in sandbox.post_requests})==1

def test_history_cursor_and_remote_sync(ops):
    api,agent,_,ids,h,_=ops
    cid=ids[0]
    agent.handle(cid,"Tomorrow evening")
    result=api.get(f"/api/ops/worklist/{cid}/history?kind=messages&limit=1",headers=h).json()
    assert result["has_older"] and len(result["data"])==1
    next_page=api.get(f"/api/ops/worklist/{cid}/history?kind=messages&limit=10&before={result['before']}",headers=h).json()
    assert len(next_page["data"])==2 and all(x["sequence"]<result["before"] for x in next_page["data"])
    assert api.post(f"/api/ops/worklist/{cid}/sync",headers=h).status_code==200
    assert api.get(f"/api/ops/worklist/{cid}/history?kind=timeline",headers=h).status_code==200
