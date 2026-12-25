"""Finite brand policy, never prompt text. STOP is mandatory even if automation is paused."""
from dataclasses import dataclass
from sqlalchemy import select
from app.enums import Action, Language
from app.models import BrandConfig

ALL_ACTIONS=frozenset(a.value for a in Action)
ALL_LANGUAGES=frozenset(l.value for l in Language)
TONES=("polite","formal","concise")


@dataclass(frozen=True)
class Policy:
    tone: str = "polite"
    actions: frozenset = ALL_ACTIONS
    languages: frozenset = ALL_LANGUAGES
    enabled: bool = True

    def permits(self, action):
        return action == Action.OPT_OUT or (self.enabled and action in self.actions)

    def speaks(self, language):
        return self.enabled and (language or Language.EN) in self.languages


def policy_for(db, tenant_id, brand):
    row=db.scalar(select(BrandConfig).where(BrandConfig.tenant_id==tenant_id,BrandConfig.brand==brand))
    if row is None: return Policy()
    return Policy(row.tone if row.tone in TONES else "polite",
                  frozenset(row.allowed_actions)&ALL_ACTIONS|{Action.OPT_OUT.value},
                  frozenset(row.languages)&ALL_LANGUAGES,row.enabled)


# Safety fallback is deliberately in the understood language, even if it is not
# allowed for ordinary automation. It never offers a disallowed action.
HANDOFF={
 Language.EN:"This request needs a human operator. No new delivery change has been made by this message.",
 Language.HINGLISH:"Is request ke liye human operator ki zaroorat hai. Is message se koi naya delivery change nahi hua.",
 Language.HI:"इस अनुरोध के लिए मानव ऑपरेटर की आवश्यकता है। इस संदेश से डिलीवरी में कोई नया बदलाव नहीं हुआ।",
 Language.TA:"இந்த கோரிக்கைக்கு மனித உதவி தேவை. இந்த செய்தியால் புதிய டெலிவரி மாற்றம் எதுவும் செய்யப்படவில்லை.",
}
GREETING={
 Language.EN:"Dear customer, ",Language.HINGLISH:"Aadarniya grahak, ",
 Language.HI:"आदरणीय ग्राहक, ",Language.TA:"மதிப்பிற்குரிய வாடிக்கையாளரே, ",
}
# Concise tone changes style, not consent, dates, address fields or safety content.
FORMAL={
 Language.EN:"Thank you for your patience. ",Language.HINGLISH:"Aapke dhairya ke liye dhanyavaad. ",
 Language.HI:"आपके धैर्य के लिए धन्यवाद। ",Language.TA:"உங்கள் பொறுமைக்கு நன்றி. ",
}
OPTIONS={
 Language.EN:("Delivery options: ","another attempt","address correction","prepaid conversion","return"," Please tell us your preference."),
 Language.HINGLISH:("Delivery options: ","dobara delivery","address correction","prepaid conversion","return"," Apni preference batayein."),
 Language.HI:("डिलीवरी विकल्प: ","दोबारा डिलीवरी","पता सुधार","प्रीपेड बदलाव","वापसी"," अपनी पसंद बताएं।"),
 Language.TA:("டெலிவரி விருப்பங்கள்: ","மீண்டும் டெலிவரி","முகவரி திருத்தம்","முன்பணம்","திருப்பி அனுப்புதல்"," உங்கள் விருப்பத்தை தெரிவிக்கவும்."),
}
OPTION_ACTIONS=(Action.REATTEMPT,Action.ADDRESS_UPDATE,Action.PREPAID,Action.RTO)


def options(policy,language):
    lang=language or Language.EN
    prefix,*choices,suffix=OPTIONS[lang]
    available=[x for x,a in zip(choices,OPTION_ACTIONS) if policy.permits(a)]
    return prefix+", ".join(available)+"."+suffix if available else HANDOFF[lang]


def style(policy, text, language, *, opening=False, safety=False):
    if safety or policy.tone=="polite": return text
    lang=language or Language.EN
    if policy.tone=="formal":
        # A fixed localized salutation on contact, courteous prefix otherwise.
        return (GREETING if opening else FORMAL)[lang]+text
    if policy.tone=="concise":
        # Remove redundant greeting/closing only; preserve all confirmation data.
        for prefix in ("Hello! ","Namaste! ","नमस्ते! ","வணக்கம்! "):
            if text.startswith(prefix): text=text[len(prefix):];break
        for suffix in (" Thank you."," Dhanyavaad."," धन्यवाद।"," நன்றி."):
            if text.endswith(suffix): text=text[:-len(suffix)];break
    return text
