from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from copy import deepcopy
from uuid import UUID
import json
import httpx
import pytest
from sqlalchemy import select
from app.enums import Action, ConversationState, OperationState
from app.models import Conversation, NDREvent, Shipment, Tenant, TimelineEvent, TMSOperation, CustomerOptOut
from app.privacy import Privacy
from app.schemas import TMSNDREvent
from app.tms.contracts import validate_payload
from app.tms.errors import DomainError
from app.tms.operations import OperationService
from app.tms.service import TMSService, PollResult
from test_tms_client import client_for


def today_slot():
    day=datetime.now(ZoneInfo("Asia/Kolkata")).date()
    if day.weekday()==6: day+=timedelta(days=1)
    return {"date":day.isoformat(),"slot":"evening"}


def synthetic_event(ndr="SYNTH-NDR",awb="SYNTH-AWB"):
    return {"ndr_id":ndr,"awb":awb,"brand":"Demo","reason_code":"ADDRESS_ISSUE","courier_remark":"Synthetic",
        "attempt_no":1,"attempted_at":"2026-12-24T10:00:00Z","payment_mode":"COD","cod_amount":499,
        "customer":{"name":"Synthetic","phone":"0000000099","preferred_language":None},
        "address":{"line1":"Synthetic","city":"Lucknow","pincode":"000000"},
        "items":[{"sku":"S","name":"Synthetic","qty":1}]}


class Sandbox:
    def __init__(self):
        self.ship={"awb":"DEMO-AWB-001","brand":"Demo Brand","status":"NDR","payment_mode":"COD",
                   "cod_amount":499,"address":{"line1":"Synthetic","city":"Lucknow","pincode":"000000"},
                   "next_attempt":None,"opted_out":False,"timeline":[]}
        self.keys=set()
        self.post_keys=[]
        self.side_effects=0
        self.lose_responses=False
        self.fail_reads_after_write=False
        self.serviceable=True
        self.reads=0
    def handle(self, request):
        path=request.url.path
        if path.startswith("/v1/pincodes/"):
            return httpx.Response(200,json={"pincode":path.split("/")[-1],"valid":True,"serviceable":self.serviceable})
        if request.method=="GET":
            self.reads+=1
            if self.fail_reads_after_write and self.side_effects:
                return httpx.Response(500,json={})
            return httpx.Response(200,json=self.ship)
        key=request.headers["Idempotency-Key"]; body=json.loads(request.content); self.post_keys.append(key)
        if key not in self.keys:
            self.keys.add(key); self.side_effects+=1
            if path.endswith("/reattempt"):
                self.ship["status"]="REATTEMPT_SCHEDULED"
                self.ship["next_attempt"]={"date":body["date"],"slot":body["slot"]}
            elif path.endswith("/rto"):
                self.ship["status"]="RTO_CONFIRMED"
            elif path.endswith("/payment-mode"):
                self.ship["payment_mode"]="PREPAID_PENDING"
            elif path.endswith("/address"):
                self.ship["address"]=body
            elif path.endswith("/opt-out"):
                self.ship["opted_out"]=True
            self.ship["timeline"].append({"at":"2026-12-24T10:00:00Z","event":"ACTION_DONE","detail":"synthetic"})
        return httpx.Response(500 if self.lose_responses else 200,json={})


@pytest.fixture
def bound(migrated,settings):
    sandbox=Sandbox()
    with migrated.begin() as db:
        tenant=db.scalar(select(Tenant).where(Tenant.slug=="demo"))
        tenant.tms_key_ciphertext=Privacy(settings).encrypt("synthetic-key")
        tenant.tms_key_fingerprint=Privacy(settings).fingerprint("tms-key","synthetic-key")
        conversation=db.scalar(select(Conversation).join(NDREvent,NDREvent.id==Conversation.ndr_event_id)
                              .join(Shipment,Shipment.id==NDREvent.shipment_id).where(Shipment.awb=="DEMO-AWB-001"))
        conversation.state=ConversationState.AWAITING_CONFIRMATION
        tid,cid=tenant.id,conversation.id
    service=TMSService(settings,migrated,None,client_builder=lambda key: client_for(sandbox.handle)[0])
    return service,OperationService(service),sandbox,tid,cid


def test_successful_post_loses_all_responses_but_readback_verifies(bound,migrated):
    _,ops,sandbox,tid,cid=bound
    sandbox.lose_responses=True
    data=today_slot()
    op=ops.prepare(tid,cid,Action.REATTEMPT,0,data,confirmed=True)
    assert ops.prepare(tid,cid,Action.REATTEMPT,0,data,confirmed=True)==op
    result=ops.execute(tid,op)
    assert result["state"]=="SUCCEEDED"
    assert sandbox.side_effects==1 and len(set(sandbox.post_keys))==1 and len(sandbox.post_keys)==4
    assert ops.execute(tid,op)["state"]=="SUCCEEDED"
    assert sandbox.side_effects==1
    with migrated() as db:
        assert db.get(Conversation,cid).state==ConversationState.RESOLVED


def test_unknown_then_reconcile_without_reposting(bound):
    service,ops,sandbox,tid,cid=bound
    sandbox.lose_responses=True
    sandbox.fail_reads_after_write=True
    op=ops.prepare(tid,cid,Action.REATTEMPT,0,today_slot(),confirmed=True)
    assert ops.execute(tid,op)["state"]=="UNKNOWN"
    count=len(sandbox.post_keys)
    sandbox.fail_reads_after_write=False
    # New executor object simulates restart; operation key & payload remain in SQL.
    restarted=OperationService(service)
    assert restarted.execute(tid,op)["state"]=="SUCCEEDED"
    assert len(sandbox.post_keys)==count and sandbox.side_effects==1


def test_claim_lease_and_payload_immutability(bound):
    _,ops,sandbox,tid,cid=bound
    op=ops.prepare(tid,cid,Action.REATTEMPT,0,today_slot(),confirmed=True)
    with pytest.raises(DomainError,match="CONFIRMATION_PAYLOAD_CHANGED"):
        ops.prepare(tid,cid,Action.REATTEMPT,0,{**today_slot(),"slot":"morning"},confirmed=True)
    claim=ops.claim(tid,op)
    assert ops.claim(tid,op)["state"]=="IN_FLIGHT"
    assert sandbox.side_effects==0
    with pytest.raises(DomainError,match="UNRESOLVED_OPERATION_EXISTS"):
        ops.prepare(tid,cid,Action.RTO,0,{"reason":"confirmed"},confirmed=True)


def test_no_write_before_confirmation(bound):
    _,ops,sandbox,tid,cid=bound
    with pytest.raises(DomainError,match="CONFIRMATION_REQUIRED"):
        ops.prepare(tid,cid,Action.RTO,0,{"reason":"refused"},confirmed=False)
    assert sandbox.side_effects==0


@pytest.mark.parametrize("action,data,expected",[
    (Action.ADDRESS_UPDATE,{"line1":"New synthetic","landmark":"Park","city":"Lucknow","pincode":"226001"},"NDR"),
    (Action.PREPAID,{"mode":"prepaid"},"NDR"),
    (Action.RTO,{"reason":"confirmed refusal"},"RTO_CONFIRMED"),
    (Action.OPT_OUT,{},"NDR"),
])
def test_other_write_actions(bound,action,data,expected):
    _,ops,sandbox,tid,cid=bound
    op=ops.prepare(tid,cid,action,0,data,confirmed=action!=Action.OPT_OUT)
    assert ops.execute(tid,op)["state"]=="SUCCEEDED"
    assert sandbox.ship["status"]==expected and sandbox.side_effects==1
    if action==Action.PREPAID:
        assert sandbox.ship["payment_mode"]=="PREPAID_PENDING"
    if action==Action.OPT_OUT:
        assert sandbox.ship["opted_out"]


def test_unserviceable_address_no_write(bound):
    _,ops,sandbox,tid,cid=bound
    sandbox.serviceable=False
    op=ops.prepare(tid,cid,Action.ADDRESS_UPDATE,0,{"line1":"New","landmark":"Park","city":"Lucknow","pincode":"226001"},confirmed=True)
    assert ops.execute(tid,op)["state"]=="FAILED"
    assert sandbox.side_effects==0


def test_sunday_and_invalid_pincode_rejected():
    from datetime import date
    with pytest.raises(DomainError,match="INVALID_REATTEMPT_DATE"):
        validate_payload(Action.REATTEMPT,{"date":"2026-12-27","slot":"morning"},today=date(2026,12,24))
    with pytest.raises(DomainError,match="INVALID_ACTION_PAYLOAD"):
        validate_payload(Action.ADDRESS_UPDATE,{"line1":"New","landmark":"Park","city":"Lucknow","pincode":"12345"})


def test_stop_locally_suppresses_before_remote_call(bound,migrated):
    _,ops,sandbox,tid,cid=bound
    # Stale conversational version is deliberately ignored for STOP.
    op=ops.prepare(tid,cid,Action.OPT_OUT,99,{},confirmed=False)
    assert sandbox.side_effects==0
    with migrated() as db:
        c=db.get(Conversation,cid)
        assert c.state==ConversationState.OPTED_OUT
        assert c.ndr_event.shipment.opted_out
        assert db.scalar(select(CustomerOptOut.id).where(CustomerOptOut.tenant_id==tid))
    assert ops.prepare(tid,cid,Action.OPT_OUT,100,{},confirmed=False)==op


def test_remote_timeline_sync_deduplicated(bound,migrated):
    service,ops,sandbox,tid,cid=bound
    op=ops.prepare(tid,cid,Action.REATTEMPT,0,today_slot(),confirmed=True)
    ops.execute(tid,op)
    service.sync(tid,"DEMO-AWB-001"); service.sync(tid,"DEMO-AWB-001")
    with migrated() as db:
        entries=db.scalars(select(TimelineEvent).where(TimelineEvent.tenant_id==tid,
                                     TimelineEvent.remote_fingerprint.is_not(None))).all()
        assert len(entries)==1


def test_poll_duplicate_open_and_closed_records(bound,migrated):
    service,_,_,tid,_=bound
    event=TMSNDREvent.model_validate(synthetic_event())
    first=PollResult(); service.ingest_page(tid,[event],"open",first)
    second=PollResult(); service.ingest_page(tid,[event],"open",second)
    service.ingest_page(tid,[event],"closed",PollResult())
    service.ingest_page(tid,[event],"open",PollResult())
    assert first.inserted==1 and first.conversations_created==1
    assert second.inserted==0 and second.conversations_created==0
    with migrated() as db:
        ndr=db.scalar(select(NDREvent).where(NDREvent.source_ndr_id=="SYNTH-NDR"))
        assert ndr.source_status=="closed"


def test_closed_ndr_blocks_new_action(bound,migrated):
    _,ops,sandbox,tid,cid=bound
    with migrated.begin() as db:
        db.get(Conversation,cid).ndr_event.source_status="closed"
    with pytest.raises(DomainError,match="NDR_ALREADY_CLOSED"):
        ops.prepare(tid,cid,Action.RTO,0,{"reason":"refused"},confirmed=True)
    assert sandbox.side_effects==0
