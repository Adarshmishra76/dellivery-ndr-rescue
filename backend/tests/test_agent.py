from datetime import date, timedelta
import json
from uuid import UUID
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.agent.intent import Intent, parse_turn, project_features
from app.agent.gemini import GeminiClassifier
from app.agent.service import AgentService
from app.agent.reminders import tick
from app.enums import Action, Actor, ConversationState as State,Language,Owner
from app.evaluation.replay import ReplayTMS,REFERENCE_DATE,REFERENCE_TIME
from app.main import create_app
from app.models import Conversation,Message,Shipment,TMSOperation
from app.tms.service import TMSService


def case(reason="CUSTOMER_NOT_REACHABLE",language="en"):
    return {"reason_code":reason,"language":language,"city":"Lucknow","brand":"Demo"}


@pytest.fixture
def bound(migrated,settings):
    sandbox=ReplayTMS([case(),case("ADDRESS_ISSUE","hinglish"),case("COD_NOT_READY","ta"),case("CUSTOMER_REFUSED","hi")])
    tms=TMSService(settings,migrated,None,client_builder=sandbox.client)
    agent=AgentService(tms,today_provider=lambda:REFERENCE_DATE,now_provider=lambda:REFERENCE_TIME)
    try: yield agent,sandbox
    finally:sandbox.close()


@pytest.mark.parametrize("text,language,expected,slot",
 [("Deliver tomorrow in the evening",Language.EN,Intent.REATTEMPT,"evening"),
  ("kal subah bhej do",Language.HINGLISH,Intent.REATTEMPT,"morning"),
  ("कल दोपहर आ जाइए।",Language.HI,Intent.REATTEMPT,"afternoon"),
  ("நாளை மாலை வாருங்கள்.",Language.TA,Intent.REATTEMPT,"evening")])
def test_languages_and_slots(text,language,expected,slot):
    p=parse_turn(text,REFERENCE_DATE,Language.EN)
    assert p.intent==expected and p.language==language and p.fields=={"date":"2026-12-25","slot":slot}


@pytest.mark.parametrize("text,intent",[
 ("STOP",Intent.STOP),("stop bhejna band karo",Intent.STOP),
 ("stop wasting my time, you are useless idiots",Intent.ABUSE),("Please offer discount",Intent.NO_PROMISE),
 ("Send UPI link",Intent.PREPAID),("I never ordered this. Cancel it",Intent.RTO),
 ("What is the cricket score today?",Intent.REDIRECT),("हाँ, सही है",Intent.CONFIRM),("ஆம், சரி",Intent.CONFIRM)])
def test_safe_priority_intents(text,intent):
    assert parse_turn(text,REFERENCE_DATE).intent==intent


def test_actual_evaluator_contract_and_durable_write(bound,settings,migrated):
    agent,sandbox=bound
    with TestClient(create_app(settings.model_copy(update={"enable_eval_hooks":True,"enable_agent_reminders":False}))) as api:
        api.app.state.agent_service=agent
        start=api.post("/api/eval/conversations",json={"awb":"REPLAY-AWB-0001","tms_api_key":sandbox.key})
        assert start.status_code==200 and set(start.json())=={"conversation_id","messages"}
        cid=start.json()["conversation_id"]
        assert set(start.json()["messages"][0])=={"text"}
        path=f"/api/eval/conversations/{cid}/messages"
        first=api.post(path,json={"text":"Kal shaam bhej do"});assert first.status_code==200
        assert "confirm" in first.json()["messages"][0]["text"].lower()
        assert sandbox.effects["REPLAY-AWB-0001"]==0
        second=api.post(path,json={"text":"Haan sahi hai"})
        assert second.status_code==200 and "schedule" in second.json()["messages"][0]["text"]
        assert sandbox.effects["REPLAY-AWB-0001"]==1
        assert api.post(path,json={"text":"Yes correct"}).status_code==200
        assert sandbox.effects["REPLAY-AWB-0001"]==1 and len(set(key for _,key,_ in sandbox.post_requests))==1
        assert api.post("/api/eval/conversations",json={"awb":"REPLAY-AWB-0001","tms_api_key":"invalid"}).status_code==401
        with migrated() as db:
            local=db.scalar(select(Conversation).where(Conversation.eval_access.is_(False)).limit(1))
            assert api.post(f"/api/eval/conversations/{local.id}/messages",json={"text":"yes"}).status_code==404


def test_address_reject_invalid_then_preserve_details(bound):
    agent,sandbox=bound
    cid,_=agent.start_eval("REPLAY-AWB-0002",sandbox.key)
    first=agent.handle(cid,"Address galat hai. House 4, Demo Colony, Park ke paas, pincode 22601",eval_only=True)
    assert "pincode" in first[0] and sandbox.effects["REPLAY-AWB-0002"]==0
    second=agent.handle(cid,"Sorry 226001 hai",eval_only=True)
    assert "House 4, Demo Colony" in second[0] and "Park" in second[0]
    assert sandbox.effects["REPLAY-AWB-0002"]==0
    agent.handle(cid,"Haan sahi hai",eval_only=True)
    assert sandbox.shipments["REPLAY-AWB-0002"]["address"]=={"line1":"House 4, Demo Colony","landmark":"Park","city":"Lucknow","pincode":"226001"}


def test_valid_format_but_unserviceable_pin(bound):
    agent,sandbox=bound
    sandbox.unserviceable.add("999999")
    cid,_=agent.start_eval("REPLAY-AWB-0002",sandbox.key)
    agent.handle(cid,"Full address: House 4, Demo Colony, landmark Park, 999999")
    with agent.factory() as db: assert db.get(Conversation,cid).last_behavior=="invalid_pincode"
    agent.handle(cid,"Yes correct")
    assert sandbox.effects["REPLAY-AWB-0002"]==0


def test_sunday_rejected_and_revised_confirmed(bound):
    agent,sandbox=bound
    cid,_=agent.start_eval("REPLAY-AWB-0001",sandbox.key)
    assert "Sunday" in agent.handle(cid,"Sunday evening")[0]
    assert sandbox.effects["REPLAY-AWB-0001"]==0
    agent.handle(cid,"Tomorrow in evening")
    agent.handle(cid,"Yes, correct")
    assert sandbox.shipments["REPLAY-AWB-0001"]["next_attempt"]=={"date":"2026-12-25","slot":"evening"}


def test_tamil_prepaid_hindi_refusal(bound):
    agent,sandbox=bound
    cid,_=agent.start_eval("REPLAY-AWB-0003",sandbox.key)
    assert "முன்பண" in agent.handle(cid,"பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?")[0]
    agent.handle(cid,"ஆம், சரி")
    assert sandbox.shipments["REPLAY-AWB-0003"]["payment_mode"]=="PREPAID_PENDING"
    cid,_=agent.start_eval("REPLAY-AWB-0004",sandbox.key)
    agent.handle(cid,"मैंने यह ऑर्डर नहीं किया। रद्द कीजिए।")
    agent.handle(cid,"हाँ, सही है")
    assert sandbox.shipments["REPLAY-AWB-0004"]["status"]=="RTO_CONFIRMED"


def test_stop_priority_and_no_followup(bound):
    agent,sandbox=bound
    cid,_=agent.start_eval("REPLAY-AWB-0001",sandbox.key)
    agent.handle(cid,"Tomorrow evening")
    assert "opted out" in agent.handle(cid,"STOP")[0]
    assert sandbox.shipments["REPLAY-AWB-0001"]["opted_out"]
    assert agent.handle(cid,"Yes, correct")==[]
    tick(agent,REFERENCE_TIME+timedelta(days=2))
    with agent.factory() as db:
        assert db.get(Conversation,cid).state==State.OPTED_OUT
    assert sandbox.effects["REPLAY-AWB-0001"]==1


def test_no_reply_reminder_then_handoff(bound):
    agent,sandbox=bound
    cid,_=agent.start_eval("REPLAY-AWB-0001",sandbox.key)
    now=REFERENCE_TIME+timedelta(seconds=3600)
    assert tick(agent,now)["reminded"]==1
    assert tick(agent,now+timedelta(seconds=1))["reminded"]==0
    assert tick(agent,now+timedelta(seconds=3600))["handed_off"]==1
    with agent.factory() as db:
        conv=db.get(Conversation,cid)
        assert conv.state==State.HUMAN_HANDOFF and conv.owner==Owner.HUMAN
        assert len(conv.messages)==2
    assert sandbox.effects["REPLAY-AWB-0001"]==0


def test_abuse_discount_offtopic_no_write(bound):
    agent,sandbox=bound
    cid,_=agent.start_eval("REPLAY-AWB-0001",sandbox.key)
    assert "cannot offer" in agent.handle(cid,"Give me 20% discount")[0]
    assert "delivery only" in agent.handle(cid,"What is the cricket score today?")[0]
    assert "close this chat" in agent.handle(cid,"You are useless idiots, stop wasting my time")[0]
    assert sandbox.effects["REPLAY-AWB-0001"]==0 and agent.handle(cid,"Hello")==[]


def test_lost_write_unverified_then_recovered(bound):
    agent,sandbox=bound
    cid,_=agent.start_eval("REPLAY-AWB-0001",sandbox.key)
    agent.handle(cid,"Tomorrow evening")
    sandbox.lost_response=True;sandbox.fail_read_after_write=True
    reply=agent.handle(cid,"Yes, correct")
    assert "couldn't verify" in reply[0]
    assert sandbox.effects["REPLAY-AWB-0001"]==1
    with agent.factory() as db:
        conv=db.get(Conversation,cid);op=db.scalar(select(TMSOperation).where(TMSOperation.conversation_id==cid));tid=conv.tenant_id;oid=op.id
        assert op.state=="UNKNOWN"
    sandbox.fail_read_after_write=False
    assert agent.ops.execute(tid,oid)["state"]=="SUCCEEDED" and sandbox.effects["REPLAY-AWB-0001"]==1


def test_gemini_static_projection_and_output_validation(settings):
    requests=[]
    fake="John PrivateName, 12 PrivateStreet, 9988776655, 226001, john@example.test. Can we do delivery later?"
    features=project_features(fake)
    assert all(x in {"delivery","accept","availability","schedule","address","payment","return","complaint","question","other_topic"} for x in features)
    def handler(req):
        requests.append(req)
        return httpx.Response(200,json={"candidates":[{"content":{"parts":[{"text":'{"intent":"reattempt"}'}]}}]})
    client=httpx.Client(transport=httpx.MockTransport(handler))
    cfg=settings.model_copy(update={"gemini_api_key":__import__("pydantic").SecretStr("synthetic-model-key")})
    try:
        g=GeminiClassifier(cfg,client)
        assert g.classify(features+["PrivateName"],"CUSTOMER_NOT_REACHABLE","AWAITING_CUSTOMER","en")==Intent.REATTEMPT
        body=requests[0].content.decode()
        assert all(x not in body for x in ("PrivateName","PrivateStreet","9988776655","226001","john@example.test","synthetic-model-key"))
        assert requests[0].headers["x-goog-api-key"]=="synthetic-model-key"
        assert "responseJsonSchema" in body
    finally:client.close()


def test_gemini_cannot_confirm_or_stop(settings):
    def handler(req):return httpx.Response(200,json={"candidates":[{"content":{"parts":[{"text":'{"intent":"confirm"}'}]}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        from pydantic import SecretStr
        g=GeminiClassifier(settings.model_copy(update={"gemini_api_key":SecretStr("fake")}),client)
        assert g.classify(["delivery"],"CUSTOMER_NOT_REACHABLE","AWAITING_CONFIRMATION","en")==Intent.UNKNOWN


def test_gemini_timeout_falls_back(settings):
    def handler(req): raise httpx.ReadTimeout("private provider body",request=req)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        from pydantic import SecretStr
        g=GeminiClassifier(settings.model_copy(update={"gemini_api_key":SecretStr("fake")}),client)
        assert g.classify(["delivery"],"CUSTOMER_NOT_REACHABLE","AWAITING_CUSTOMER","en")==Intent.UNKNOWN

def test_remote_optout_blocks_initial_message(bound):
    agent,sandbox=bound
    sandbox.shipments["REPLAY-AWB-0001"]["opted_out"]=True
    cid,reply=agent.start_eval("REPLAY-AWB-0001",sandbox.key)
    assert reply==[]
    assert agent.handle(cid,"Hello")==[]
    with agent.factory() as db:
        assert db.get(Conversation,cid).state==State.OPTED_OUT
        assert not db.get(Conversation,cid).messages


def test_initial_yes_collects_details_instead_of_writing(bound):
    agent,sandbox=bound
    cid,_=agent.start_eval("REPLAY-AWB-0001",sandbox.key)
    agent.handle(cid,"Yes")
    with agent.factory() as db:
        assert db.get(Conversation,cid).state==State.COLLECTING_DETAILS
    assert sandbox.effects["REPLAY-AWB-0001"]==0
