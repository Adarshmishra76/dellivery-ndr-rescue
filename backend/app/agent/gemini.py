"""Historical structured-intent contract, exercised only with an injected test transport."""
import json
import logging
import httpx
from pydantic import BaseModel, ConfigDict, ValidationError
from app.agent.intent import Intent, FEATURES

logger=logging.getLogger("ndr.agent")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

# The LLM never provides consent, STOP, executable fields or reply text.
MODEL_INTENTS={Intent.REATTEMPT,Intent.ADDRESS,Intent.PREPAID,Intent.RTO,Intent.REDIRECT,Intent.UNKNOWN}


class Suggestion(BaseModel):
    model_config=ConfigDict(extra="forbid")
    intent: Intent


class GeminiClassifier:
    def __init__(self,settings,http=None):
        self.key=settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else ""
        self.model=settings.gemini_model
        self.timeout=settings.gemini_timeout_seconds
        self.http=http

    def classify(self,features,reason,state,language):
        # Filter to finite static values on BOTH sides of the boundary.
        from app.enums import Reason, ConversationState, Language
        features=[f for f in features if f in FEATURES]
        try:
            context={"features":features,"reason":Reason(reason).value,"state":ConversationState(state).value,
                     "language":Language(language).value}
        except ValueError:
            return Intent.UNKNOWN
        if not self.key or not features or self.http is None: return Intent.UNKNOWN
        prompt=("Classify the generalized delivery-support semantic features; choose UNKNOWN if ambiguous. "
                "This is a suggestion only, never consent or permission to execute. Context: "+json.dumps(context))
        payload={"contents":[{"role":"user","parts":[{"text":prompt}]}],
                 "generationConfig":{"temperature":0,"maxOutputTokens":256,"responseMimeType":"application/json",
                                     "responseJsonSchema":{"type":"object","properties":{"intent":{"type":"string","enum":sorted(x.value for x in MODEL_INTENTS)}},"required":["intent"]}}}
        url="https://mock.invalid/intent"
        try:
            result=self.http.post(url,headers={"x-goog-api-key":self.key},json=payload,timeout=self.timeout)
            if result.status_code!=200: return Intent.UNKNOWN
            cand=result.json().get("candidates",[])
            if not cand: return Intent.UNKNOWN
            text="".join(p.get("text","") for p in cand[0].get("content",{}).get("parts",[]) if not p.get("thought"))
            proposal=Suggestion.model_validate_json(text).intent
            return proposal if proposal in MODEL_INTENTS else Intent.UNKNOWN
        except (httpx.RequestError,ValidationError,ValueError,TypeError,KeyError,AttributeError):
            logger.info("gemini_fallback")  # no input, key, provider body or traceback
            return Intent.UNKNOWN
