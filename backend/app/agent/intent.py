"""Local, multilingual intent and slot extraction. No raw text leaves this module for AI."""
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
import re
import unicodedata
from app.enums import Language


class Intent(StrEnum):
    STOP = "stop"
    ABUSE = "abuse"
    NO_PROMISE = "no_promise"
    CONFIRM = "confirm"
    DENY = "deny"
    REATTEMPT = "reattempt"
    ADDRESS = "address_update"
    PREPAID = "prepaid"
    RTO = "rto"
    REDIRECT = "redirect"
    UNKNOWN = "unknown"


def ascii_digits(text):
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in unicodedata.normalize("NFKC",text))


def normalize(text):
    return ascii_digits(text).strip().casefold()


def has(text, phrases):
    for phrase in phrases:
        phrase = normalize(phrase)
        if any(ord(c)>127 for c in phrase):
            if phrase in text: return True
        elif re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text):
            return True
    return False


HINGLISH = ("haan","han","ha","nahi","nahin","kal","parso","parson","aaj","subah","dopahar","shaam","sham",
            "chahiye","bhejo","bhej","karo","karta","karna","kar do","theek","sahi","ghar","galat","paas",
            "wapas","bhaiya","batao","kaun","jeeta","lunga","le lo","band karo","bekaar","pagal")


def detect_language(text, previous=Language.EN):
    t=normalize(text)
    if re.search(r"[\u0b80-\u0bff]",t): return Language.TA
    if re.search(r"[\u0900-\u097f]",t): return Language.HI
    if has(t,HINGLISH): return Language.HINGLISH
    if t.strip(" .!?,") in {"stop","yes","no","ok","okay","correct","thanks","sure","confirm","confirmed","yes correct","yes please","yes go ahead","yes confirm","yes correct please"}:
        return previous or Language.EN
    if re.search(r"[a-z]{2,}", t): return Language.EN
    return previous or Language.EN


STOP_PHRASES=("unsubscribe","opt out","opt-out","stop messaging","stop sending","stop contacting",
              "don't contact me","do not contact me","don't message me","do not message me","no more messages",
              "don't send messages","do not send messages","don't text me","do not text me","stop calling","no more texts",
              "stop bhejna","message band karo","messages band karo","msg band karo","dobara message mat",
              "संदेश मत भेज","मैसेज मत भेज","संदेश भेजना बंद","मैसेज भेजना बंद","संपर्क मत","कॉल मत करो","कॉल करना बंद",
              "செய்தி அனுப்ப வேண்டாம்","தொடர்பு கொள்ள வேண்டாம்","செய்தி அனுப்புவதை நிறுத்த","அழைக்க வேண்டாம்","அழைப்பதை நிறுத்த")
ABUSE=("useless idiot","idiots","go to hell","worst company","stupid","shut up","pagal ho","bekaar ho",
       "dimaag mat khao","बेकार हो","परेशान मत करो","பயனற்றவர்கள்","தொல்லை செய்யாதீர்கள்")
NO_PROMISE=("discount","refund","cashback","free delivery","free shipping","compensation","छूट","रिफंड","पैसे वापस",
            "मुफ्त डिलीवरी","தள்ளுபடி","பணத்தைத் திருப்பி","இலவச")
REFUSAL=("never ordered","not ordered","did not order","didn't order","not my order","not mine","wrong order",
         "don't want","do not want","return it","cancel it","cancel the order","refuse delivery","send it back",
         "order nahi kiya","order hi nahi kiya","nahi chahiye","nahin chahiye","wapas le jao","return karo","cancel karo",
         "ऑर्डर नहीं किया","आर्डर नहीं किया","नहीं चाहिए","वापस ले","रद्द कीजिए","रद्द कर",
         "ஆர்டர் செய்யவில்லை","வேண்டாம்","திருப்பி அனுப்ப","ரத்து செய்ய")
PREPAID=("pay online","online pay","online payment","upi","prepaid","payment link","card payment","pay digitally",
         "ऑनलाइन भुगतान","यूपीआई","ऑनलाइन पे","ஆன்லைனில்","ஆன்லைன்","பணம் செலுத்த")
ADDRESS=("address","house no","house number","flat no","landmark","pincode","pin code","pin-code","ghar ka number",
         "ghar number","पता","पिनकोड","पिन कोड","मकान नंबर","लैंडमार्क","முகவரி","பின்கோடு","பின் கோடு","அஞ்சல் குறியீடு","வீட்டு எண்",
         "அடையாளம்")
OFFTOPIC=("cricket","football","match","score","recommend a good phone","recommend phone","accha phone batao",
          "weather","movie","joke","मैच","स्कोर","मौसम","மேட்ச்","ஸ்கோர்","வானிலை")
CONFIRM=("yes","yes correct","yes correct please","yes please","yes go ahead","yes confirm","correct","confirmed","confirm",
         "go ahead","okay","ok","sure","that's correct","that is correct","do it","proceed","haan","han","ha",
         "haan sahi hai","haan theek hai","haan kar do","sahi hai","theek hai","thik hai","haan bilkul",
         "हाँ","हां","हाँ सही है","हां सही है","सही है","ठीक है","कर दीजिए","हाँ पुष्टि करता हूँ","हाँ पुष्टि करती हूँ","ஆம் உறுதிப்படுத்துகிறேன்","ஆம்","ஆம் சரி","சரி","உறுதி")
DENY=("no","no thanks","not correct","incorrect","no change it","change it","nahi","nahin","galat hai",
      "नहीं","गलत है","இல்லை","தவறு")
SLOTS={
 "morning":("morning","subah","savera","सुबह","प्रातः","காலை"),
 "afternoon":("afternoon","noon","dopahar","dupehar","दोपहर","மதியம்"),
 "evening":("evening","night","shaam","sham","शाम","रात","மாலை","இரவு"),
}
DAY_NAMES=[("monday","mon","somvar","सोमवार","திங்கள்"),("tuesday","tue","मंगलवार","செவ்வாய்"),
           ("wednesday","wed","बुधवार","புதன்"),("thursday","thu","गुरुवार","வியாழன்"),
           ("friday","fri","shukravar","शुक्रवार","வெள்ளி"),("saturday","sat","shanivar","शनिवार","சனி"),
           ("sunday","sun","ravivar","रविवार","ஞாயிறு")]


def delivery_date(t, today):
    # Explicit ISO date first. Invalid calendar dates should not become guessed dates.
    iso=re.search(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)",t)
    if iso:
        try: return date.fromisoformat(iso[1]), False
        except ValueError: return None, True
    slash=re.search(r"(?<!\d)(\d{1,2})[/-](\d{1,2})(?:[/-](\d{4}))?(?!\d)",t)
    if slash:
        try: return date(int(slash[3] or today.year),int(slash[2]),int(slash[1])),False
        except ValueError: return None,True
    if has(t,("day after tomorrow","parso","parson","परसों","परसो","நாளை மறுநாள்","நாளைக்கு மறுநாள்")):
        return today+timedelta(days=2),False
    if has(t,("tomorrow","kal","कल","நாளை","நாளைக்கு")):
        return today+timedelta(days=1),False
    if has(t,("today","aaj","आज","இன்று","இன்னைக்கு")): return today,False
    if has(t,("in three days","after three days","in 3 days","3 days later","teen din","तीन दिन","மூன்று நாட்கள்")):
        return today+timedelta(days=3),False
    for i,names in enumerate(DAY_NAMES):
        if has(t,names):
            days=(i-today.weekday())%7
            if has(t,("next week",)): days+=7
            return today+timedelta(days=days),False
    return None,False


def delivery_slot(t):
    slots=[slot for slot,terms in SLOTS.items() if has(t,terms)]
    if len(slots)==1: return slots[0]
    if len(slots)>1: return None
    time_match=re.search(r"\b(1[0-2]|[1-9])(?::[0-5]\d)?\s*([ap])\.?m\.?\b",t)
    if time_match:
        h=int(time_match[1])%12+(12 if time_match[2]=="p" else 0)
        return "morning" if h<12 else "afternoon" if h<17 else "evening"
    return None


PIN_LABEL=r"(?:pin\s*[- ]?code|pincode|\bpin\b|पिन\s*कोड|पिनकोड|पिन|பின்கோடு|பின் கோடு|அஞ்சல் குறியீடு)"

def extract_pin(text):
    text=ascii_digits(text)
    labeled=set(re.findall(PIN_LABEL+r"\s*[:= -]*([0-9]{1,10})(?![0-9])",text,re.I))
    values=labeled or set(re.findall(r"(?<![0-9])([0-9]{5,7})(?![0-9])",text))
    if len(values)>1:return "AMBIGUOUS"
    return next(iter(values), None)


def clean_piece(value):
    return value.strip(" \t\r\n,;:.।")


def extract_address(text, pending=None):
    """Local parser: never send addresses or free text to Gemini."""
    pending=pending or {}
    raw=ascii_digits(text).strip()
    pin=extract_pin(raw)
    fields={}
    if pin: fields["pincode"]=pin
    if pin=="AMBIGUOUS":return fields
    # Strip recognized PIN suffix before parsing address and landmark.
    body=raw
    if pin:
        idx=body.rfind(pin)
        body=body[:idx]
        body=re.sub(r"(?:[,;]\s*)?"+PIN_LABEL+r"\s*[:= -]*$","",body,flags=re.I)
        body=clean_piece(body)
    # A standalone PIN correction should not overwrite address or landmark.
    if pin and not re.search(r"\d",body) and has(normalize(body),("sorry","माफ़ कीजिए","माफ कीजिए","மன்னிக்கவும்","it is","hai")):
        return fields
    # Explicit labeled full address, or known opening sentence.
    body=re.sub(r"^.*?(?:full\s+address|corrected\s+address|new\s+address|पूरा पता|முழு முகவரி)\s*[:=-]\s*","",body,flags=re.I)
    body=re.sub(r"^(?:the\s+)?address\s+is\s+wrong[.!]?\s*(?:it\s+is\s+)?","",body,flags=re.I)
    body=re.sub(r"^address\s+galat\s+hai[.!]?\s*","",body,flags=re.I)
    body=re.sub(r"^(?:पता गलत है[।.!]?|முகவரி தவறு[.!]?)[\s:]*","",body)
    body=re.sub(r"^(?:house\s+no(?:\.|umber)?\s+is\s+missing|ghar\s+ka\s+number\s+missing\s+tha)[.!]?\s*","",body,flags=re.I)
    body=clean_piece(body)
    # Landmark preceded by a label (may follow several comma-separated address components).
    split=re.search(r"(?:,\s*|\s+)(?:landmark\s*(?:is\s+)?[:=-]?|near\s+|लैंडमार्क\s*[:=-]?|அடையாளம்\s*[:=-]?)\s*",body,re.I)
    if split:
        line=clean_piece(body[:split.start()])
        land=clean_piece(body[split.end():])
        if line and re.search(r"\d",line): fields["line1"]=line
        if land: fields["landmark"]=land
    else:
        # Landmark suffixes in Hinglish, Hindi and Tamil.
        suffix=re.search(r"\s+(?:ke\s+paas|के\s+पास|அருகில்)$",body,re.I)
        if suffix:
            pre=clean_piece(body[:suffix.start()])
            if "," in pre:
                line,land=pre.rsplit(",",1)
                if re.search(r"\d",line): fields["line1"]=clean_piece(line)
                if clean_piece(land): fields["landmark"]=clean_piece(land)
        elif re.match(r"^(?:landmark|near|लैंडमार्क|அடையாளம்)\b",body,re.I):
            land=re.sub(r"^(?:landmark|near|लैंडमार्क|அடையாளம்)\s*(?:is\s+)?[:=-]?\s*","",body,flags=re.I)
            if clean_piece(land): fields["landmark"]=clean_piece(land)
        elif body and re.search(r"\d",body):
            fields["line1"]=body
        elif body and pending.get("line1") and not pending.get("landmark") and not pin:
            # A standalone landmark is accepted only in address collection context.
            fields["landmark"]=body
    # Never collect extraneous payment/contact information in the address payload.
    for key in ("line1","landmark"):
        v=fields.get(key,"")
        if re.search(r"https?://|\S+@\S+|(?<!\d)\d{10,}(?!\d)",v,re.I) or len(v)> (500 if key=="line1" else 250):
            fields.pop(key,None)
    return fields


@dataclass
class Parsed:
    intent: Intent
    language: Language
    fields: dict=field(default_factory=dict)
    invalid_date: bool=False


def parse_turn(text,today,previous=Language.EN,pending=None):
    pending=pending or {}
    t=normalize(text)
    lang=detect_language(text,previous)
    phrase=re.sub(r"[^\w\u0900-\u097f\u0b80-\u0bff\s']+"," ",t)
    phrase=" ".join(phrase.split())
    if phrase in {"stop","stop now","stop please","unsubscribe","opt out","optout"} or has(t,STOP_PHRASES):
        return Parsed(Intent.STOP,lang)
    if has(t,ABUSE): return Parsed(Intent.ABUSE,lang)
    if has(t,NO_PROMISE): return Parsed(Intent.NO_PROMISE,lang)
    if phrase in CONFIRM: return Parsed(Intent.CONFIRM,lang)
    if phrase in DENY: return Parsed(Intent.DENY,lang)
    if has(t,REFUSAL): return Parsed(Intent.RTO,lang)
    if has(t,PREPAID): return Parsed(Intent.PREPAID,lang)
    # Off-topic "phone recommendation" must not become address collection.
    if has(t,OFFTOPIC): return Parsed(Intent.REDIRECT,lang)
    # Extract address only when the customer requests an address change or an
    # existing address proposal is being collected/edited.
    if has(t,ADDRESS) or pending.get("action")=="address_update":
        details=extract_address(text,pending.get("fields") or {})
        if details or has(t,ADDRESS):
            return Parsed(Intent.ADDRESS,lang,details)
    day,bad=delivery_date(t,today)
    slot=delivery_slot(t)
    if day or slot or bad or has(t,("reschedule","deliver again","reattempt","re-attempt","delivery again",
                                     "dobara delivery","phir bhejo","फिर भेज","दोबारा","மீண்டும் அனுப்ப")):
        fields={}
        if day: fields["date"]=day.isoformat()
        if slot: fields["slot"]=slot
        return Parsed(Intent.REATTEMPT,lang,fields,bad)
    return Parsed(Intent.UNKNOWN,lang)


# Finite-label privacy projection: absolutely no customer text, token, raw
# address, name, city, date, PIN, phone, AWB or order data is passed to Gemini.
FEATURES={
 "delivery":("delivery","parcel","package","courier","come","arrive","receive","भेज","डिलीवरी","பார்சல்","டெலிவரி"),
 "accept":("want","accept","receive","chahiye","ले लूंगा","வேண்டும்"),
 "availability":("available","busy","work","home","leave","travel","ghar","घर","வீடு"),
 "schedule":("later","next","time","another","date","बाद","பிறகு"),
 "address":ADDRESS+("location","street","house","flat","building"),
 "payment":PREPAID+("cash","money","pay","payment","नकद","பணம்"),
 "return":REFUSAL+("return","reject","refuse","cancel","unwanted"),
 "complaint":("problem","issue","complaint","angry","unhappy","समस्या","பிரச்சனை"),
 "question":("what","why","how","can","please","kya","कैसे","क्या","எப்படி"),
 "other_topic":OFFTOPIC+("sports","game","music","study","recipe"),
}


def project_features(text):
    normalized=normalize(text)
    # Always return only dictionary keys owned by the application.
    return [name for name,terms in FEATURES.items() if has(normalized,terms)]
