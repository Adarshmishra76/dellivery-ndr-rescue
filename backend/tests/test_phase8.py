from datetime import timedelta
from uuid import UUID
import pytest
from sqlalchemy import select
from app.agent.intent import extract_pin,parse_turn,Intent
from app.agent.reminders import tick
from app.enums import ConversationState as State,OperationState,Owner,Language
from app.evaluation.replay import REFERENCE_DATE
from app.models import Conversation,Reminder,TMSOperation,VoiceAttempt
from app.tms.pincode import canonical_pin,check_pincode
from app.tms.service import utcnow
from test_ops import ops,detail,take

def access(api,h,cid):
    r=api.post(f"/api/ops/conversations/{cid}/customer-access",headers=h)
    assert r.status_code==200,r.text
    return {"Authorization":"Bearer "+r.json()["access_token"]}

def ring(ops,migrated,index=0):
    api,agent,sandbox,ids,h,tid=ops
    agent.tms.settings.enable_voice_sandbox=True
    api.app.state.settings.enable_voice_sandbox=True
    agent.tms.settings.handoff_after_seconds=1
    cid=ids[index]; auth=access(api,h,cid);now=utcnow()
    with migrated.begin() as db:
        r=db.scalar(select(Reminder).where(Reminder.conversation_id==cid))
        r.due_at=now-timedelta(seconds=10)
    assert tick(agent,now-timedelta(seconds=3))["reminded"]>=1
    tick(agent,now-timedelta(seconds=1))
    snap=api.get("/api/customer/chat",headers=auth)
    assert snap.status_code==200,snap.text
    call=snap.json()["voice_attempt"];assert call and call["mode"]=="virtual_sandbox"
    return api,agent,sandbox,cid,h,tid,auth,call

def choose(api,auth,call,action,version=None):
    return api.post("/api/customer/voice/"+call["id"]+"/respond",headers=auth,
                    json={"action":action,"expected_version":call["expected_version"] if version is None else version})

@pytest.mark.parametrize("value,expected",[("110001","110001"),("११०००१","110001"),("௬௦௦௦௦௧","600001"),("010001",None),("110 001",None),("1100012",None),("٠١٠٠٠١",None),("１２３４５６","123456")])
def test_pin_shape(value,expected): assert canonical_pin(value)==expected

def test_native_pin_and_ambiguity():
    assert extract_pin("अंचल, पिनकोड ११०००१")=="110001"
    assert extract_pin("அஞ்சல் குறியீடு ௬௦௦௦௦௧")=="600001"
    assert extract_pin("pincode 110001 or pincode 110002")=="AMBIGUOUS"
    assert parse_turn("கால் வேண்டாம்",REFERENCE_DATE,Language.TA).language==Language.TA
    assert parse_turn("அழைக்க வேண்டாம்",REFERENCE_DATE,Language.TA).intent==Intent.STOP
    assert parse_turn("कॉल मत करो",REFERENCE_DATE,Language.HI).intent==Intent.STOP

def test_virtual_call_authorization_dedup_no_write(ops,migrated):
    api,agent,sandbox,cid,h,tid,auth,call=ring(ops,migrated)
    assert api.get("/api/ops/voice").status_code==401
    assert choose(api,{},call,"continue_chat").status_code==401
    other=access(api,h,ops[3][1]);assert choose(api,other,call,"continue_chat").status_code==404
    tick(agent,utcnow())
    assert len(api.get("/api/ops/voice",headers=h).json()["data"])==1
    assert choose(api,auth,call,"continue_chat",call["expected_version"]+1).status_code==409
    assert choose(api,auth,call,"continue_chat").status_code==200
    assert choose(api,auth,call,"continue_chat").status_code==200
    assert api.get("/api/customer/chat",headers=auth).json()["voice_attempt"] is None
    assert sandbox.effects["REPLAY-AWB-0001"]==0
    assert api.get("/api/ops/voice?status=ANSWERED",headers=h).json()["data"][0]["outcome"]=="continue_chat"
    assert any(e["event_type"]=="VOICE_SANDBOX_ANSWERED" for e in detail(api,h,cid)["timeline"]["data"])

def test_virtual_call_hindi_and_handoff(ops,migrated):
    api,agent,sandbox,cid,h,tid,auth,call=ring(ops,migrated,1)
    assert call["language"]=="hi" and "नमस्ते" in call["prompt"]
    assert choose(api,auth,call,"human").status_code==200
    assert detail(api,h,cid)["case"]["owner"]=="HUMAN"
    assert sandbox.effects["REPLAY-AWB-0002"]==0

def test_virtual_stop_is_durable_even_with_stale_version(ops,migrated):
    api,agent,sandbox,cid,h,tid,auth,call=ring(ops,migrated,2)
    assert call["language"]=="ta" and "வணக்கம்" in call["prompt"]
    assert choose(api,auth,call,"stop",999).status_code==200
    assert choose(api,auth,call,"stop",999).status_code==200
    assert sandbox.effects["REPLAY-AWB-0003"]==1
    assert sandbox.shipments["REPLAY-AWB-0003"]["opted_out"]
    assert api.get("/api/ops/voice",headers=h).json()["data"][0]["status"]=="OPTED_OUT"
    assert detail(api,h,cid)["case"]["state"]=="OPTED_OUT"

@pytest.mark.parametrize("mode",["expiry","takeover","chat","revocation"])
def test_voice_cancellation_and_expiry(ops,migrated,mode):
    api,agent,sandbox,cid,h,tid,auth,call=ring(ops,migrated)
    if mode=="expiry":tick(agent,utcnow()+timedelta(hours=1))
    elif mode=="takeover":assert take(api,h,cid,call["expected_version"]).status_code==200
    elif mode=="chat":agent.handle(cid,"Tomorrow evening")
    else:assert api.post(f"/api/ops/conversations/{cid}/customer-access/revoke",headers=h).status_code==200
    row=api.get("/api/ops/voice",headers=h).json()["data"][0]
    assert row["status"]==("EXPIRED" if mode=="expiry" else "CANCELLED")
    assert choose(api,auth,call,"continue_chat").status_code in (401,409)
    assert sandbox.effects["REPLAY-AWB-0001"]==0

def test_pin_advisory_scope(ops):
    api,agent,sandbox,ids,h,tid=ops;auth=access(api,h,ids[1])
    assert api.post("/api/customer/pincode",json={"pincode":"110001"}).status_code==401
    assert api.post("/api/customer/pincode",headers=auth,json={"pincode":"११०००१"}).json()=={"status":"serviceable","advisory":True}
    assert api.post("/api/customer/pincode",headers=auth,json={"pincode":"010001"}).json()["status"]=="invalid_format"
    assert sandbox.effects["REPLAY-AWB-0002"]==0
    take(api,h,ids[1],0)
    assert api.post("/api/customer/pincode",headers=auth,json={"pincode":"110001"}).status_code==409

def test_pin_cache_is_tenant_scoped_and_fresh(ops):
    api,agent,sandbox,ids,h,tid=ops
    class Cache:
        def __init__(self):self.val={};self.writes=[]
        def get(self,key):return self.val.get(key)
        def setex(self,key,ttl,status):self.val[key]=status;self.writes.append((key,ttl))
    cache=Cache();agent.tms.redis=cache
    # client_builder in replay does not consult Redis for rate limiting
    assert check_pincode(agent.tms,tid,"110001")=="serviceable"
    assert check_pincode(agent.tms,tid,"११०००१")=="serviceable"
    assert len(cache.writes)==1 and "110001" not in cache.writes[0][0]
    assert check_pincode(agent.tms,tid,"110001",fresh=True)=="serviceable"
    assert len(cache.writes)==1

def test_recovery_schedule_and_readback(ops,migrated):
    api,agent,sandbox,ids,h,tid=ops;cid=ids[0]
    agent.handle(cid,"Tomorrow evening");sandbox.lost_response=True;sandbox.fail_read_after_write=True
    agent.handle(cid,"Yes correct")
    d=detail(api,h,cid);opid=UUID(d["operations"][0]["operation_id"])
    assert d["operations"][0]["state"]=="UNKNOWN" and d["operations"][0]["next_recovery_at"]
    assert agent.ops.recover(tid)==[]
    with migrated.begin() as db:db.get(TMSOperation,opid).next_recovery_at=utcnow()-timedelta(seconds=1)
    sandbox.fail_read_after_write=False
    assert agent.ops.recover(tid)[0]["state"]=="SUCCEEDED"
    assert sandbox.effects["REPLAY-AWB-0001"]==1

def test_expired_final_lease_is_read_only(ops,migrated):
    api,agent,sandbox,ids,h,tid=ops;cid=ids[0]
    agent.handle(cid,"Tomorrow evening")
    d=detail(api,h,cid)
    from app.enums import Action
    oid=agent.ops.prepare(tid,cid,Action.REATTEMPT,d["case"]["version"],{"date":(REFERENCE_DATE+timedelta(days=1)).isoformat(),"slot":"evening"},confirmed=True)
    with migrated.begin() as db:
        op=db.get(TMSOperation,oid);op.state=OperationState.IN_FLIGHT;op.attempt_count=5;op.lease_until=utcnow()-timedelta(seconds=1)
    result=agent.ops.recover(tid)[0]
    assert result["state"]=="UNKNOWN" and result["recovery_exhausted"] and result["next_recovery_at"] is None
    assert detail(api,h,cid)["case"]["owner"]=="HUMAN"
    assert sandbox.effects["REPLAY-AWB-0001"]==0
