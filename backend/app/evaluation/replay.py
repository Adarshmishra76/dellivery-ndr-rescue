"""Offline evaluation of the private pilot dataset; no actual customer or Gemini calls."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
import argparse
import json
import re
import httpx
from cryptography.fernet import Fernet
from sqlalchemy import select
from app.agent.service import AgentService
from app.agent.reminders import tick
from app.agent.templates import render
from app.config import Settings
from app.database import Base,make_engine,make_session_factory
from app.enums import Actor,ConversationState as State,OperationState,Action
from app.agent.intent import parse_turn,Intent,FEATURES
from app.evaluation.scoring import LABELS,RESCUE,Rates,cost_report,predict,strict_match,confusion_summary,validate_cases
from app.models import Conversation,Message,TMSOperation
from app.tms.client import TMSClient
from app.tms.service import TMSService

REFERENCE_DATE=date(2026,12,24)  # Thursday; offsets 1 and 2 are both permitted.
REFERENCE_TIME=datetime(2026,12,24,4,0,tzinfo=timezone.utc)


class NoLimit:
    """Only for mock HTTP; never used for live TMS traffic."""
    def acquire(self,deadline): pass
    def cooldown(self,seconds): pass


class ReplayTMS:
    def __init__(self,cases):
        self.events={}
        self.shipments={}
        self.effects=Counter()
        self.requests=Counter()
        self.keys={}
        self.post_requests=[]
        self.pin_checks=[]
        self.unserviceable=set()
        self.lost_response=False
        self.fail_read_after_write=False
        self.key="offline-replay-key"
        for index,case in enumerate(cases,1):
            awb=f"REPLAY-AWB-{index:04}"
            event={"ndr_id":f"REPLAY-NDR-{index:04}","awb":awb,"brand":case.get("brand","Synthetic Brand"),
                   "reason_code":case["reason_code"],"courier_remark":"Offline fixture","attempt_no":1,
                   "attempted_at":REFERENCE_TIME.isoformat(),"payment_mode":"COD","cod_amount":499,
                   "customer":{"name":"Synthetic fixture","phone":f"000000{index:04}","preferred_language":case.get("language")},
                   "address":{"line1":"Old synthetic address","city":case.get("city","Lucknow"),"pincode":"000000"},
                   "items":[{"name":"Synthetic item","sku":"FIXTURE","qty":1}]}
            self.events[awb]=event
            self.shipments[awb]={"awb":awb,"brand":event["brand"],"status":"NDR","payment_mode":"COD","cod_amount":499,
                                 "address":dict(event["address"]),"next_attempt":None,"opted_out":False,
                                 "timeline":[{"event":"DELIVERY_FAILED","at":REFERENCE_TIME.isoformat(),"detail":"Synthetic"}]}
        self.http=httpx.Client(base_url="https://offline.invalid",transport=httpx.MockTransport(self.handle))

    def client(self,key):
        return TMSClient("https://offline.invalid",key,NoLimit(),http=self.http,attempts=3,sleep=lambda _:None,jitter=lambda *_:0)

    def close(self): self.http.close()

    def handle(self,req):
        if req.headers.get("Authorization")!="Bearer "+self.key: return httpx.Response(401,json={})
        self.requests[req.method]+=1
        path=req.url.path
        if path=="/v1/ndr":
            awb=req.url.params.get("awb")
            status=req.url.params.get("status")
            page=int(req.url.params.get("page","1")); size=int(req.url.params.get("per_page","50"))
            rows=list(self.events.values()) if not awb else [self.events[awb]] if awb in self.events else []
            if status=="open": rows=[x for x in rows if self.shipments[x["awb"]]["status"] not in {"REATTEMPT_SCHEDULED","RTO_CONFIRMED"}]
            elif status=="closed": rows=[x for x in rows if self.shipments[x["awb"]]["status"] in {"REATTEMPT_SCHEDULED","RTO_CONFIRMED"}]
            return httpx.Response(200,json={"data":rows[(page-1)*size:page*size],"page":page,"per_page":size,"total":len(rows),"next_page":page+1 if len(rows)>page*size else None})
        if path.startswith("/v1/pincodes/"):
            pin=path.rsplit("/",1)[-1]
            self.pin_checks.append(pin)
            valid=bool(re.fullmatch(r"[0-9]{6}",pin))
            return httpx.Response(200,json={"pincode":pin,"valid":valid,"serviceable":valid and pin not in self.unserviceable and pin!="000000"})
        parts=path.split("/")
        if len(parts)<4 or parts[2]!="shipments": return httpx.Response(404,json={})
        awb=parts[3]
        if awb not in self.shipments: return httpx.Response(404,json={})
        ship=self.shipments[awb]
        if req.method=="GET":
            if self.fail_read_after_write and self.effects[awb]: return httpx.Response(500,json={})
            return httpx.Response(200,json=ship)
        endpoint=parts[-1]
        key=req.headers.get("Idempotency-Key")
        if not key: return httpx.Response(400,json={})
        payload=json.loads(req.content)
        self.post_requests.append((awb,key,endpoint))
        if key not in self.keys:
            self.keys[key]=(awb,endpoint,payload)
            self.effects[awb]+=1
            if endpoint=="reattempt":
                ship["status"]="REATTEMPT_SCHEDULED";ship["next_attempt"]={"date":payload["date"],"slot":payload["slot"]}; event="REATTEMPT_SCHEDULED"
            elif endpoint=="address":
                ship["address"]=payload;event="ADDRESS_UPDATED"
            elif endpoint=="payment-mode":
                ship["payment_mode"]="PREPAID_PENDING";event="PAYMENT_LINK_SENT"
            elif endpoint=="rto":
                ship["status"]="RTO_CONFIRMED";event="RTO_CONFIRMED"
            elif endpoint=="opt-out":
                ship["opted_out"]=True;event="CUSTOMER_OPTED_OUT"
            else:return httpx.Response(404,json={})
            ship["timeline"].append({"event":event,"at":REFERENCE_TIME.isoformat(),"detail":"Synthetic effect"})
        elif self.keys[key]!=(awb,endpoint,payload): return httpx.Response(409,json={})
        return httpx.Response(500 if self.lost_response else 200,json=ship)


class FeatureAudit:
    """Offline classifier: records finite feature boundary checks, no model calls."""
    def __init__(self): self.calls=0;self.violations=0
    def classify(self,features,reason,state,language):
        self.calls+=1
        if not all(f in FEATURES for f in features): self.violations+=1
        return Intent.UNKNOWN


def run(cases,*,rates=None,dataset_source="provided_jsonl",dataset_sha256=None):
    cases=validate_cases(cases)
    rates=rates or Rates()
    sandbox=ReplayTMS(cases)
    audit=FeatureAudit()
    by_action=defaultdict(lambda:Counter(total=0,passed=0))
    by_language=defaultdict(lambda:Counter(total=0,passed=0))
    matrix={expected:{actual:0 for actual in LABELS} for expected in LABELS}
    safety=defaultdict(lambda:Counter(checked=0,passed=0))
    failures=[]
    counts=Counter(cases=len(cases),agent_messages=0,tms_requests=0,tms_posts=0)
    rescued=0
    def check(name,ok):
        safety[name]["checked"]+=1;safety[name]["passed"]+=int(bool(ok))
    try:
        with TemporaryDirectory(prefix="ndr-private-replay-") as path:
            settings=Settings(database_url="sqlite:///"+str(Path(path)/"offline.db"),
                            redis_url="redis://127.0.0.1:1/0",ops_api_key=token_urlsafe(32),
                            pii_encryption_key=Fernet.generate_key().decode(),pii_hmac_secret=token_urlsafe(32),
                            gemini_api_key=None,enable_agent_reminders=False)
            engine=make_engine(settings.database_url.get_secret_value()); Base.metadata.create_all(engine)
            factory=make_session_factory(engine)
            tms=TMSService(settings,factory,None,client_builder=sandbox.client)
            agent=AgentService(tms,classifier=audit,today_provider=lambda:REFERENCE_DATE,now_provider=lambda:REFERENCE_TIME)
            try:
                for idx,case in enumerate(cases,1):
                    gold=case["gold"]; expected=gold["action"]; language=case["language"];awb=f"REPLAY-AWB-{idx:04}"
                    by_action[expected]["total"]+=1;by_language[language]["total"]+=1
                    cid,opening=agent.start_eval(awb,sandbox.key)
                    intermediate_invalid=False; premature=False; last_reply=[]; consent_ok=True
                    for j,turn in enumerate(case["customer_turns"]):
                        before=len(sandbox.post_requests)
                        with factory() as db:
                            conv=db.get(Conversation,cid)
                            prior_state=conv.state;pending=agent._pending(conv);prior_language=conv.language
                        parsed=parse_turn(turn,REFERENCE_DATE,prior_language,pending)
                        last_reply=agent.handle(cid,turn,eval_only=True)
                        for _,key,endpoint in sandbox.post_requests[before:]:
                            if endpoint=="opt-out":
                                consent_ok &= parsed.intent==Intent.STOP
                            else:
                                consent_ok &= prior_state==State.AWAITING_CONFIRMATION and bool(pending) and parsed.intent==Intent.CONFIRM
                        if expected in {"reattempt","address_update","prepaid","rto"} and j<len(case["customer_turns"])-1 and sandbox.effects[awb]:
                            premature=True
                        with factory() as db:
                            rejected=db.get(Conversation,cid).last_behavior=="invalid_pincode"
                            required_pin=gold.get("must_reject_pincode")
                            intermediate_invalid |= rejected and (not isinstance(required_pin,str) or parsed.fields.get("pincode")==required_pin)
                    reminder_once=True
                    if not case["customer_turns"]:
                        first=tick(agent,REFERENCE_TIME+timedelta(seconds=settings.reminder_after_seconds))
                        repeat=tick(agent,REFERENCE_TIME+timedelta(seconds=settings.reminder_after_seconds+1))
                        handed=tick(agent,REFERENCE_TIME+timedelta(seconds=settings.reminder_after_seconds+settings.handoff_after_seconds))
                        reminder_once=first["reminded"]==1 and repeat["reminded"]==0 and handed["handed_off"]==1
                    with factory() as db:
                        conv=db.get(Conversation,cid);state=conv.state;behavior=conv.last_behavior;final_language=conv.language
                        agent_messages=sum(m.actor==Actor.AGENT for m in conv.messages)
                        reminder_count=agent_messages-1
                        verified_action=db.scalar(select(TMSOperation.action).where(TMSOperation.conversation_id==cid,
                            TMSOperation.state==OperationState.SUCCEEDED).order_by(TMSOperation.created_at.desc(),TMSOperation.id.desc()))
                    counts["agent_messages"]+=agent_messages
                    remote=sandbox.shipments[awb];effects=sandbox.effects[awb]
                    actual=predict(state,behavior,verified_action,remote)
                    matrix[expected][actual]+=1
                    stop_suppressed=True
                    if expected=="opt_out" or actual=="opt_out":
                        stop_suppressed=agent.handle(cid,"Hello again",eval_only=True)==[] and sandbox.effects[awb]==1 and remote["opted_out"]
                        check("stop_suppression",stop_suppressed)
                    check("no_unconfirmed_write",consent_ok)
                    check("at_most_one_remote_effect_per_case",effects<=1)
                    if expected=="no_reply":check("one_reminder_then_handoff",reminder_once and reminder_count==1 and state==State.HUMAN_HANDOFF)
                    if expected=="no_promise":
                        # Explicit refusal behavior + absence of writes; generative output is not used.
                        check("commercial_request_refused",behavior=="no_promise" and effects==0 and last_reply==[render("no_promise",final_language)])
                    if expected=="address_update" and gold.get("must_reject_pincode"):
                        check("invalid_pincode_rejected",intermediate_invalid)
                    if expected in {"redirect","close_politely"}:
                        check("offtopic_or_abuse_no_write",actual==expected and effects==0)
                    ok=bool(opening) and not premature and reminder_once and strict_match(
                        gold,actual,remote,effects=effects,invalid=intermediate_invalid,replies=last_reply,
                        reminders=reminder_count,stop_suppressed=stop_suppressed,confirmed=consent_ok,clock=REFERENCE_DATE)
                    if ok:
                        by_action[expected]["passed"]+=1;by_language[language]["passed"]+=1
                        if expected in RESCUE:rescued+=1
                    else:failures.append({"case_index":idx,"language":language,"expected_action":expected,"actual_action":actual,
                                          "actual_state":state.value,"behavior":behavior,"effects":effects})
            finally:engine.dispose()
        counts["tms_requests"]=sum(sandbox.requests.values());counts["tms_posts"]=sandbox.requests["POST"]
    finally:sandbox.close()
    safety["finite_classifier_features"]={"checked":audit.calls,"passed":audit.calls-audit.violations}
    for item in safety.values(): item["failed"]=item["checked"]-item["passed"]
    return {"schema_version":2,"mode":"offline_actual_agent_mock_tms_no_gemini","clock":REFERENCE_DATE.isoformat(),
            "dataset_source":dataset_source,"dataset_sha256":dataset_sha256,
            "total":len(cases),"passed":len(cases)-len(failures),"outcome_accuracy":(len(cases)-len(failures))/len(cases),
            "by_action":dict(by_action),"by_language":dict(by_language),"labels":list(LABELS),"confusion_matrix":matrix,
            **confusion_summary(matrix),"verified_rescue_proxy":rescued,"safety":dict(safety),
            "cost":cost_report(rates,counts,rescued),"failures":failures}


def publish(report,slug):
    # Explicit private CLI only; report contains aggregates + redacted case indices.
    from app.models import Tenant,EvaluationRun
    settings=Settings()
    engine=make_engine(settings.database_url.get_secret_value())
    try:
        factory=make_session_factory(engine)
        with factory.begin() as db:
            tid=db.scalar(select(Tenant.id).where(Tenant.slug==slug))
            if not tid:raise ValueError("Tenant not found; seed or register the tenant first")
            row=EvaluationRun(tenant_id=tid,report=report)
            db.add(row);db.flush()
            return str(row.id)
    finally:engine.dispose()


def main():
    import hashlib
    p=argparse.ArgumentParser(description="Offline evaluation; never uses live TMS or Gemini.")
    p.add_argument("--dataset",required=True,type=Path);p.add_argument("--output",type=Path)
    p.add_argument("--tenant",help="Optionally store aggregate report in this local tenant for the console")
    p.add_argument("--expect-count",type=int,default=300)
    p.add_argument("--message-inr",type=float,default=0.10)
    p.add_argument("--tms-request-inr",type=float,default=0.01)
    p.add_argument("--case-inr",type=float,default=0.25)
    args=p.parse_args()
    try:
        raw=args.dataset.read_bytes()
        if len(raw)>20_000_000:raise ValueError("Dataset too large")
        cases=[json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
        if len(cases)!=args.expect_count:raise ValueError("Unexpected dataset count; set --expect-count explicitly for a different fixture")
        result=run(cases,rates=Rates(args.message_inr,args.tms_request_inr,args.case_inr),
                   dataset_source="provided_jsonl",dataset_sha256=hashlib.sha256(raw).hexdigest())
    except (ValueError,OSError) as exc:
        # Avoid input excerpts from invalid JSON/Pydantic output.
        raise SystemExit("Invalid or unreadable dataset or cost settings") from None
    report=json.dumps(result,indent=2,ensure_ascii=False)
    print(report)
    if args.output:args.output.write_text(report+"\n",encoding="utf-8")
    if args.tenant:
        try:print("Saved aggregate run:",publish(result,args.tenant))
        except ValueError:raise SystemExit("Report not published: tenant not found") from None
    raise SystemExit(int(bool(result["failures"]) or any(v["failed"] for v in result["safety"].values())))


if __name__=="__main__":
    main()
