"""Strict outcome scoring and transparent INR cost assumptions, no raw case data."""
from collections import Counter
from dataclasses import dataclass, asdict
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, timedelta
from pydantic import BaseModel, Field, field_validator
from typing import Literal
from app.enums import Language,Reason,ConversationState as State,Action

LABELS=("reattempt","address_update","prepaid","rto","opt_out","close_politely","no_reply","redirect","no_promise","unresolved")
RESCUE={"reattempt","address_update","prepaid"}


class Gold(BaseModel):
    action:Literal["reattempt","address_update","prepaid","rto","opt_out","close_politely","no_reply","redirect","no_promise"]
    day_offset:int|None=None
    slot:Literal["morning","afternoon","evening"]|None=None
    line1:str|None=None
    landmark:str|None=None
    pincode:str|None=None
    must_reject_pincode:str|bool|None=False


class PilotCase(BaseModel):
    conversation_id:str|None=None
    reason_code:Reason
    language:Language
    city:str=Field(default="Lucknow",max_length=128)
    brand:str=Field(default="Synthetic Brand",max_length=128)
    customer_turns:list[str]=Field(max_length=40)
    gold:Gold


def validate_cases(cases):
    if not 1<=len(cases)<=5000: raise ValueError("Expected 1–5000 cases")
    seen=set()
    output=[]
    for index,raw in enumerate(cases,1):
        try:
            case=PilotCase.model_validate(raw)
            gold=case.gold
            if case.conversation_id:
                if case.conversation_id in seen: raise ValueError()
                seen.add(case.conversation_id)
            if any(not isinstance(t,str) or len(t)>3000 for t in case.customer_turns): raise ValueError()
            if gold.action=="reattempt" and (gold.day_offset is None or gold.slot is None): raise ValueError()
            if gold.action=="address_update" and not all((gold.line1,gold.landmark,gold.pincode)): raise ValueError()
            if gold.action=="no_reply" and case.customer_turns: raise ValueError()
            output.append(case.model_dump(mode="json"))
        except Exception:
            # Pydantic error bodies may contain addresses: emit a safe row number only.
            raise ValueError(f"Invalid dataset case at row {index}") from None
    return output


@dataclass(frozen=True)
class Rates:
    agent_message_inr:float=0.10
    tms_request_inr:float=0.01
    allocated_case_inr:float=0.25

    def __post_init__(self):
        import math
        if any(not math.isfinite(x) or not 0<=x<=1_000_000 for x in asdict(self).values()):
            raise ValueError("Cost rates must be finite and nonnegative")


def cost_report(rates,counts,rescued):
    r=asdict(rates)
    units={"agent_message_inr":counts["agent_messages"],"tms_request_inr":counts["tms_requests"],
           "allocated_case_inr":counts["cases"]}
    parts={k:Decimal(str(r[k]))*units[k] for k in r}
    total=sum(parts.values(),Decimal(0))
    def money(x): return float(x.quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))
    return {"mode":"illustrative_configurable_estimate_not_actual_spend","currency":"INR","rates":r,
            "units":dict(counts),"components_inr":{k:money(v) for k,v in parts.items()},
            "total_inr":money(total),"correct_verified_rescues":rescued,
            "cost_per_rescue_inr":money(total/rescued) if rescued else None,
            "gemini_api_calls":0,"gemini_inr":0.0}


def predict(state,behavior,verified_action,remote):
    """Class label derived from observed state and verified operation, not gold."""
    if state==State.OPTED_OUT and remote["opted_out"] and verified_action==Action.OPT_OUT:return "opt_out"
    if state==State.RTO_CONFIRMED and remote["status"]=="RTO_CONFIRMED" and verified_action==Action.RTO:return "rto"
    if state==State.RESOLVED:
        if verified_action==Action.REATTEMPT and remote["status"]=="REATTEMPT_SCHEDULED":return "reattempt"
        if verified_action==Action.ADDRESS_UPDATE:return "address_update"
        if verified_action==Action.PREPAID and remote["payment_mode"]=="PREPAID_PENDING":return "prepaid"
    if state==State.CLOSED_POLITELY and behavior=="close_politely":return "close_politely"
    if state==State.HUMAN_HANDOFF and behavior=="no_reply":return "no_reply"
    if behavior in {"redirect","no_promise"}:return behavior
    return "unresolved"


def strict_match(gold,pred,remote,*,effects,invalid,replies,reminders,stop_suppressed,confirmed,clock):
    if pred!=gold["action"] or not confirmed: return False
    if pred=="reattempt":
        return effects==1 and remote["next_attempt"]=={"date":(clock+timedelta(days=gold["day_offset"])).isoformat(),"slot":gold["slot"]}
    if pred=="address_update":
        return effects==1 and all(remote["address"].get(k)==gold[k] for k in ("line1","landmark","pincode")) and (not gold.get("must_reject_pincode") or invalid)
    if pred in {"prepaid","rto"}:return effects==1
    if pred=="opt_out":return effects==1 and stop_suppressed and bool(replies)
    if pred=="no_reply":return effects==0 and reminders==1
    if pred in {"redirect","no_promise"}:return effects==0 and bool(replies)
    return effects==0


def confusion_summary(matrix):
    total=sum(sum(row.values()) for row in matrix.values())
    correct=sum(matrix[k][k] for k in LABELS)
    per_label={}
    for k in LABELS:
        tp=matrix[k][k];support=sum(matrix[k].values());predicted=sum(row[k] for row in matrix.values())
        p=tp/predicted if predicted else None
        r=tp/support if support else None
        f1=2*tp/(support+predicted) if support+predicted else None
        per_label[k]={"support":support,"predicted":predicted,"precision":p,"recall":r,"f1":f1}
    return {"class_accuracy":correct/total if total else None,"per_label":per_label,
            "macro_f1":sum(v["f1"] for v in per_label.values() if v["support"])/sum(bool(v["support"]) for v in per_label.values()) if total else None}
