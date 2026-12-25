"""Reviewed, read-only policy facts derived from the brief and TMS contract.
No customer data, generated policy claims, or external model calls.
"""
from dataclasses import dataclass

REVISION = "2026-12-24-v1"
LANGS = ("en", "hi", "hinglish", "ta")

@dataclass(frozen=True)
class Article:
    id: str
    topic: str
    language: str
    title: str
    body: str
    source: str
    brand: str = ""
    version: int = 1
    customer_safe: bool = True

# Each entry includes controlled question examples. These also supply language-
# independent retrieval features. Do not put samples from the official eval here.
DATA = {
    "delivery_window": (
        "TMS sandbox contract / re-attempt validation",
        ("Delivery window", "Re-attempt dates must be today through the next three days, excluding Sundays (IST). Available slots are morning, afternoon and evening. A preference is not booked until confirmed and verified.",
         ("what is the delivery window", "what are the delivery slots", "how do delivery windows work")),
        ("डिलीवरी समय", "दोबारा डिलीवरी आज से अगले तीन दिनों तक, रविवार को छोड़कर, संभव है। सुबह, दोपहर या शाम का विकल्प है। पुष्टि और सत्यापन के बाद ही समय तय होगा।",
         ("डिलीवरी का समय क्या है", "डिलीवरी के समय कौन से हैं")),
        ("Delivery ka time", "Dobara delivery aaj se agle teen din tak ho sakti hai, Sunday chhodkar. Subah, dopahar ya shaam ke slots hain. Confirmation aur verification ke baad hi booking hogi.",
         ("delivery ka time kya hai", "delivery slots kya hain")),
        ("டெலிவரி நேரம்", "மீண்டும் டெலிவரி இன்று முதல் அடுத்த மூன்று நாட்கள் வரை, ஞாயிறு தவிர, கிடைக்கும். காலை, மதியம் அல்லது மாலை நேரம் உண்டு. உறுதிப்படுத்தி சரிபார்த்த பிறகே பதிவு செய்யப்படும்.",
         ("டெலிவரி நேரம் என்ன", "டெலிவரி நேரங்கள் என்ன")),
    ),
    "pincode": (
        "TMS sandbox contract / pincode serviceability",
        ("Pincode validation", "A corrected address needs a six-digit Indian pincode, a complete address and a landmark. Serviceability must be checked with the TMS before confirmation. A valid format alone does not establish serviceability.",
         ("what is pincode serviceability", "why is pincode validation needed", "how does pincode validation work")),
        ("पिनकोड जाँच", "सही पते के लिए छह अंकों का भारतीय पिनकोड, पूरा पता और लैंडमार्क चाहिए। पुष्टि से पहले TMS में डिलीवरी सेवा की जाँच होगी। केवल सही प्रारूप होने से सेवा की गारंटी नहीं मिलती।",
         ("पिनकोड की जाँच क्यों होती है", "पिनकोड सेवा क्या है")),
        ("Pincode check", "Sahi address ke liye chhe digit ka Indian pincode, poora address aur landmark chahiye. Confirmation se pehle TMS me serviceability check hogi. Sirf format sahi hone se delivery guarantee nahi hoti.",
         ("pincode check kyu hota hai", "pincode serviceability kya hai")),
        ("அஞ்சல் குறியீடு சரிபார்ப்பு", "திருத்தப்பட்ட முகவரிக்கு ஆறு இலக்க இந்திய அஞ்சல் குறியீடு, முழு முகவரி மற்றும் அடையாளம் தேவை. உறுதிப்படுத்தும் முன் TMS மூலம் சேவை கிடைக்கிறதா எனச் சரிபார்க்கப்படும். சரியான வடிவம் மட்டும் போதாது.",
         ("அஞ்சல் குறியீடு சரிபார்ப்பு ஏன்", "பின்கோடு சரிபார்ப்பு என்றால் என்ன")),
    ),
    "verification": (
        "Client brief / M3 confirmation and M4 verified write-back",
        ("Confirmation and verification", "Delivery changes require explicit customer confirmation. The system verifies the result with the TMS before reporting success. If verification is uncertain, it does not claim success.",
         ("how does verification work", "why do you need confirmation", "what is confirmation", "how do you verify a delivery change")),
        ("पुष्टि और सत्यापन", "डिलीवरी में बदलाव के लिए ग्राहक की स्पष्ट पुष्टि आवश्यक है। सफलता बताने से पहले TMS में परिणाम की जाँच होती है। अनिश्चित होने पर सफलता का दावा नहीं किया जाता।",
         ("पुष्टि क्यों चाहिए", "सत्यापन कैसे होता है")),
        ("Confirmation aur verification", "Delivery change ke liye aapki clear confirmation chahiye. Success batane se pehle TMS me result verify hota hai. Agar result uncertain hai to success ka claim nahi hoga.",
         ("confirmation kyu chahiye", "verification kaise hota hai")),
        ("உறுதிப்படுத்தல்", "டெலிவரி மாற்றங்களுக்கு வாடிக்கையாளரின் தெளிவான உறுதிப்படுத்தல் தேவை. வெற்றியைச் சொல்வதற்கு முன் TMS முடிவைச் சரிபார்க்கும். முடிவு உறுதியாக இல்லையெனில் வெற்றி எனக் கூறாது.",
         ("உறுதிப்படுத்தல் ஏன் தேவை", "சரிபார்ப்பு எப்படி நடக்கும்")),
    ),
    "payment_safety": (
        "Client brief / M6 safety; TMS payment-mode contract",
        ("Payment safety", "Do not share card details, passwords or payment verification codes in chat. Changing a payment mode does not mean payment has completed. This service cannot promise refunds or discounts.",
         ("what payment information is safe", "what is payment safety", "how does payment verification work")),
        ("भुगतान सुरक्षा", "चैट में कार्ड विवरण, पासवर्ड या भुगतान सत्यापन कोड साझा न करें। भुगतान का तरीका बदलने का अर्थ भुगतान पूरा होना नहीं है। यह सेवा रिफंड या छूट का वादा नहीं करती।",
         ("भुगतान सुरक्षा क्या है", "कौन सी भुगतान जानकारी सुरक्षित है")),
        ("Payment safety", "Chat me card details, password ya payment verification code share na karein. Payment mode badalne ka matlab payment complete hona nahi hai. Yeh service refund ya discount ka promise nahi karti.",
         ("payment safety kya hai", "payment me kya share karna safe hai")),
        ("பணம் செலுத்தும் பாதுகாப்பு", "அட்டையின் விவரங்கள், கடவுச்சொல் அல்லது பணம் செலுத்தும் சரிபார்ப்புக் குறியீடுகளை அரட்டையில் பகிர வேண்டாம். பணம் செலுத்தும் முறையை மாற்றுவது பணம் செலுத்திவிட்டதாக அர்த்தமல்ல. பணத்திருப்பம் அல்லது தள்ளுபடி உறுதி அளிக்கப்படாது.",
         ("பணம் செலுத்தும் பாதுகாப்பு என்ன", "பணம் செலுத்த என்ன தகவல் பாதுகாப்பானது")),
    ),
    "reminder": (
        "Client brief / M3 one reminder",
        ("Reminder policy", "If a customer does not reply, the service may send one reminder. A reply stops the pending reminder. This is not a promise of a delivery appointment.",
         ("what is the reminder policy", "what happens if i do not reply", "how many reminders are sent")),
        ("रिमाइंडर नीति", "ग्राहक जवाब न दे तो एक रिमाइंडर भेजा जा सकता है। जवाब मिलने पर लंबित रिमाइंडर रुक जाता है। यह डिलीवरी समय की गारंटी नहीं है।",
         ("रिमाइंडर नीति क्या है", "जवाब नहीं देने पर क्या होगा")),
        ("Reminder policy", "Reply nahi aane par ek reminder bheja ja sakta hai. Reply aate hi pending reminder ruk jata hai. Yeh delivery appointment ki guarantee nahi hai.",
         ("reminder policy kya hai", "reply nahi diya to kya hoga")),
        ("நினைவூட்டல் கொள்கை", "வாடிக்கையாளர் பதில் அளிக்காவிட்டால் ஒரு நினைவூட்டல் அனுப்பப்படலாம். பதில் வந்ததும் நிலுவை நினைவூட்டல் நிறுத்தப்படும். இது டெலிவரி நேரத்திற்கான உத்தரவாதம் அல்ல.",
         ("நினைவூட்டல் கொள்கை என்ன", "பதில் அளிக்காவிட்டால் என்ன நடக்கும்")),
    ),
}
ARTICLES = tuple(Article(f"policy:{topic}:{lang}", topic, lang, *entry[:2], values[0])
                 for topic, values in DATA.items() for lang, entry in zip(LANGS, values[1:]))
QUESTIONS = tuple((topic, lang, question) for topic, values in DATA.items()
                  for lang, entry in zip(LANGS, values[1:]) for question in entry[2])
