"""Fixed local-language replies; no generative promises or unverified actions."""
from app.enums import Language, Reason, Action

L=(Language.EN,Language.HINGLISH,Language.HI,Language.TA)
MSG={
"unreachable":(
 "Hello! This is Dellivery support. We couldn't complete your delivery. Would you like another attempt? Please share your preferred date and morning, afternoon or evening slot.",
 "Namaste! Dellivery se aapki delivery nahi ho payi. Kya dobara delivery chahiye? Date aur subah, dopahar ya shaam batayein.",
 "नमस्ते! डेलिवरी की आपकी डिलीवरी पूरी नहीं हो पाई। क्या आप दोबारा डिलीवरी चाहते हैं? तारीख और सुबह, दोपहर या शाम का समय बताएं।",
 "வணக்கம்! உங்கள் டெலிவரியை முடிக்க முடியவில்லை. மீண்டும் டெலிவரி வேண்டுமா? தேதி மற்றும் காலை, மதியம் அல்லது மாலை நேரத்தை தெரிவிக்கவும்."),
"address":(
 "Hello! Your delivery failed because of an address issue. Please share the corrected house number and full address, landmark, and six-digit pincode.",
 "Namaste! Address ki wajah se delivery nahi hui. Sahi ghar number aur poora address, landmark aur 6 digit pincode batayein.",
 "नमस्ते! पते की समस्या से डिलीवरी नहीं हो पाई। सही मकान नंबर और पूरा पता, लैंडमार्क और छह अंकों का पिनकोड बताएं।",
 "வணக்கம்! முகவரி பிரச்சனையால் டெலிவரி முடியவில்லை. சரியான வீட்டு எண், முழு முகவரி, அருகிலுள்ள அடையாளம் மற்றும் ஆறு இலக்க பின்கோடு தெரிவிக்கவும்."),
"future":(
 "Hello! You requested delivery at a later time. What date and morning, afternoon or evening slot work for you?",
 "Namaste! Aapne baad mein delivery maangi thi. Kaunsi date aur subah, dopahar ya shaam theek rahegi?",
 "नमस्ते! आपने बाद में डिलीवरी मांगी थी। कौन सी तारीख और सुबह, दोपहर या शाम का समय ठीक रहेगा?",
 "வணக்கம்! பின்னர் டெலிவரி கேட்டிருந்தீர்கள். எந்த தேதி மற்றும் காலை, மதியம் அல்லது மாலை நேரம் வசதியாக இருக்கும்?"),
"refused":(
 "Hello! We received a failed delivery report. Do you still want your parcel, or should we arrange its return? We will confirm before making any change.",
 "Namaste! Delivery report mein parcel refuse dikh raha hai. Kya ab parcel chahiye ya return karna hai? Pehle aapse confirm karenge.",
 "नमस्ते! डिलीवरी रिपोर्ट में पार्सल अस्वीकार दिख रहा है। क्या आपको अभी पार्सल चाहिए या वापसी करनी है? पहले पुष्टि करेंगे।",
 "வணக்கம்! பார்சல் ஏற்கப்படவில்லை என்று தகவல் வந்துள்ளது. பார்சல் இன்னும் வேண்டுமா அல்லது திருப்பி அனுப்பவா? மாற்றத்திற்கு முன் உறுதி செய்வோம்."),
"cod":(
 "Hello! Your COD delivery could not be completed. Would you prefer another delivery attempt or to switch to online prepaid payment?",
 "Namaste! COD delivery nahi ho payi. Dobara delivery chahiye ya online prepaid payment karna chahenge?",
 "नमस्ते! नकद भुगतान वाली डिलीवरी पूरी नहीं हो पाई। दोबारा डिलीवरी चाहिए या ऑनलाइन प्रीपेड भुगतान करना चाहेंगे?",
 "வணக்கம்! பணம் கொடுத்து பெறும் டெலிவரி முடியவில்லை. மீண்டும் டெலிவரி வேண்டுமா அல்லது ஆன்லைன் முன்பணம் செலுத்த விரும்புகிறீர்களா?"),
"language_hint":(" Reply in English, Hindi, Hinglish or Tamil.","","", ""),
"ask_date":("Which date works? Choose today or the next three days, except Sunday.",
 "Kaunsi date theek hai? Aaj se agle 3 din tak, Sunday nahi.","कौन सी तारीख ठीक है? आज से अगले तीन दिन तक, रविवार छोड़कर।","எந்த தேதி வசதி? இன்று முதல் அடுத்த மூன்று நாட்கள் வரை, ஞாயிறு தவிர."),
"ask_slot":("Please choose morning, afternoon or evening.","Subah, dopahar ya shaam batayein.","सुबह, दोपहर या शाम चुनें।","காலை, மதியம் அல்லது மாலை தேர்வு செய்யவும்."),
"bad_date":("That date is unavailable. Choose today or the next three days, excluding Sunday.",
 "Yeh date available nahi hai. Aaj se agle 3 din mein, Sunday chhodkar date batayein.","यह तारीख उपलब्ध नहीं है। आज से अगले तीन दिन में रविवार छोड़कर तारीख बताएं।","அந்த தேதி கிடைக்கவில்லை. இன்று முதல் அடுத்த மூன்று நாட்கள் வரை ஞாயிறு தவிர தேர்வு செய்யவும்."),
"ask_line":("Please share the correct house number and full address.","Sahi ghar number aur poora address batayein.","सही मकान नंबर और पूरा पता बताएं।","சரியான வீட்டு எண் மற்றும் முழு முகவரி தெரிவிக்கவும்."),
"ask_land":("Please share a nearby landmark.","Paas ka landmark batayein.","पास का लैंडमार्क बताएं।","அருகிலுள்ள அடையாளத்தை தெரிவிக்கவும்."),
"ask_pin":("Please share the six-digit pincode.","6 digit pincode batayein.","छह अंकों का पिनकोड बताएं।","ஆறு இலக்க பின்கோடு தெரிவிக்கவும்."),
"bad_pin":("That pincode is invalid or not serviceable. Please send the correct six-digit pincode.",
 "Yeh pincode galat hai ya serviceable nahi hai. Sahi 6 digit pincode bhejein.","यह पिनकोड गलत है या सेवा उपलब्ध नहीं है। सही छह अंकों का पिनकोड भेजें।","அந்த பின்கோடு தவறானது அல்லது சேவை இல்லை. சரியான ஆறு இலக்க பின்கோடு அனுப்பவும்."),
"pin_unavailable":("I couldn't verify serviceability right now. Please send the pincode again in a moment.",
 "Abhi pincode verify nahi ho paya. Thodi der mein pincode dobara bhejein.","अभी सेवा की पुष्टि नहीं हो पाई। थोड़ी देर में पिनकोड फिर भेजें।","இப்போது சேவையை சரிபார்க்க முடியவில்லை. சிறிது நேரத்தில் பின்கோடை மீண்டும் அனுப்பவும்."),
"confirm_slot":("Confirm re-attempt on {date}, {slot}? Please reply yes or no.",
 "Kya {date}, {slot} ka delivery slot confirm kar doon? Haan ya nahi batayein.","क्या {date}, {slot} की डिलीवरी फिर निर्धारित कर दूँ? हाँ या नहीं बताएं।","{date}, {slot} மீண்டும் டெலிவரி உறுதி செய்யவா? ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்."),
"confirm_address":("Please confirm the corrected address: {line1}; landmark: {landmark}; city: {city}; pincode: {pincode}. Is this correct?",
 "Sahi address confirm karein: {line1}; landmark: {landmark}; city: {city}; pincode: {pincode}. Kya yeh sahi hai?",
 "सही पता पुष्टि करें: {line1}; लैंडमार्क: {landmark}; शहर: {city}; पिनकोड: {pincode}। क्या यह सही है?",
 "சரியான முகவரியை உறுதிப்படுத்தவும்: {line1}; அடையாளம்: {landmark}; நகரம்: {city}; பின்கோடு: {pincode}. இது சரியா?"),
"confirm_prepaid":("Please confirm: switch this shipment to prepaid? The delivery system will handle the payment link. Reply yes or no.",
 "Kya is shipment ko prepaid kar doon? Payment link delivery system bhejega. Haan ya nahi batayein.",
 "क्या इस शिपमेंट को प्रीपेड में बदल दूँ? भुगतान लिंक डिलीवरी सिस्टम से आएगा। हाँ या नहीं बताएं।",
 "இந்த பார்சலை முன்பண முறைக்கு மாற்றவா? கட்டண இணைப்பை டெலிவரி அமைப்பு அனுப்பும். ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்."),
"confirm_rto":("Understood. Please confirm: you do not want this parcel and authorize its return? Reply yes or no.",
 "Samajh gaya. Kya aap parcel nahi chahte aur return confirm karte hain? Haan ya nahi.",
 "समझ गया। क्या आप पार्सल नहीं चाहते और वापसी की पुष्टि करते हैं? हाँ या नहीं बताएं।",
 "புரிந்தது. பார்சல் வேண்டாம், திருப்பி அனுப்ப அனுமதிக்கிறீர்களா? ஆம் அல்லது இல்லை என்று பதிலளிக்கவும்."),
"success_slot":("Confirmed: your delivery re-attempt is scheduled for {date}, {slot}. Thank you.",
 "Confirm ho gaya: delivery {date}, {slot} mein dobara schedule hai. Dhanyavaad.",
 "पुष्टि हो गई: डिलीवरी {date}, {slot} में फिर निर्धारित है। धन्यवाद।",
 "உறுதி செய்யப்பட்டது: {date}, {slot} மீண்டும் டெலிவரி திட்டமிடப்பட்டுள்ளது. நன்றி."),
"success_address":("Your corrected address has been updated in the delivery system. Thank you.",
 "Aapka sahi address delivery system mein update ho gaya hai. Dhanyavaad.",
 "आपका सही पता डिलीवरी सिस्टम में अपडेट हो गया है। धन्यवाद।",
 "உங்கள் திருத்தப்பட்ட முகவரி டெலிவரி அமைப்பில் புதுப்பிக்கப்பட்டுள்ளது. நன்றி."),
"success_prepaid":("Prepaid conversion has been initiated in the delivery system. It handles the payment link; payment has not been confirmed.",
 "Prepaid conversion delivery system mein shuru ho gaya hai. Payment link system bhejega; payment abhi confirm nahi hai.",
 "प्रीपेड बदलाव शुरू हो गया है। भुगतान लिंक सिस्टम से आएगा; भुगतान की अभी पुष्टि नहीं हुई है।",
 "முன்பண மாற்றம் தொடங்கப்பட்டுள்ளது. கட்டண இணைப்பை டெலிவரி அமைப்பு கையாளும்; பணம் செலுத்தப்பட்டது இன்னும் உறுதி செய்யப்படவில்லை."),
"success_rto":("Your refusal is confirmed and the parcel has been marked for return. Thank you.",
 "Aapka refusal confirm hai aur parcel return ke liye mark ho gaya hai. Dhanyavaad.",
 "आपकी अस्वीकृति की पुष्टि हो गई है और पार्सल वापसी के लिए चिह्नित है। धन्यवाद।",
 "உங்கள் மறுப்பு உறுதி செய்யப்பட்டது; பார்சல் திருப்பி அனுப்ப குறிக்கப்பட்டுள்ளது. நன்றி."),
"stop":("Understood. You are opted out of further automated messages.",
 "Samajh gaya. Ab aapko automated messages nahi bheje jayenge.",
 "समझ गया। अब आपको स्वचालित संदेश नहीं भेजे जाएंगे।",
 "புரிந்தது. இனி தானியங்கி செய்திகள் அனுப்பப்படாது."),
"abuse":("I'm sorry for the inconvenience. I'll close this chat now. You can contact the operations desk for help.",
 "Asuvidha ke liye khed hai. Yeh chat ab band kar raha hoon. Madad ke liye ops team se sampark kar sakte hain.",
 "असुविधा के लिए खेद है। यह चैट अब बंद कर रहा हूँ। मदद के लिए संचालन टीम से संपर्क कर सकते हैं।",
 "சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை முடிக்கிறேன். உதவிக்கு செயல்பாட்டு குழுவை தொடர்பு கொள்ளலாம்."),
"no_promise":("I cannot offer discounts, refunds or free delivery. I can help arrange another attempt or a return.",
 "Main discount, refund ya free delivery ka wada nahi kar sakta. Dobara delivery ya return mein madad kar sakta hoon.",
 "मैं छूट, रिफंड या मुफ्त डिलीवरी का वादा नहीं कर सकता। दोबारा डिलीवरी या वापसी में मदद कर सकता हूँ।",
 "தள்ளுபடி, பணத்தைத் திருப்பித் தருதல் அல்லது இலவச டெலிவரி வழங்க முடியாது. மீண்டும் டெலிவரி அல்லது திருப்பி அனுப்ப உதவலாம்."),
"redirect":("I can help with this delivery only: rescheduling, address correction, prepaid conversion or return. What would you prefer?",
 "Main sirf is delivery mein madad kar sakta hoon: nayi date, address correction, prepaid ya return. Kya chahenge?",
 "मैं केवल इस डिलीवरी में मदद कर सकता हूँ: नई तारीख, पता सुधार, प्रीपेड या वापसी। आप क्या चाहेंगे?",
 "இந்த டெலிவரிக்கு மட்டும் உதவ முடியும்: புதிய தேதி, முகவரி திருத்தம், முன்பணம் அல்லது திருப்பி அனுப்புதல். எது வேண்டும்?"),
"clarify":("Please tell me whether you want another delivery attempt, an address correction, prepaid payment or a return.",
 "Batayein: dobara delivery, address correction, prepaid payment ya return chahiye?",
 "बताएं: दोबारा डिलीवरी, पता सुधार, प्रीपेड भुगतान या वापसी चाहिए?",
 "மீண்டும் டெலிவரி, முகவரி திருத்தம், முன்பணம் அல்லது திருப்பி அனுப்புதல் எது வேண்டும்?"),
"declined":("No change has been made. Please tell me what you would like to change.",
 "Koi change nahi kiya gaya. Batayein kya badalna chahenge.","कोई बदलाव नहीं किया गया। बताएं क्या बदलना चाहते हैं।","எந்த மாற்றமும் செய்யவில்லை. என்ன மாற்ற வேண்டும் என்று தெரிவிக்கவும்."),
"unverified":("I couldn't verify the update yet. I will not claim it is complete. The operations desk can review it.",
 "Update abhi verify nahi ho paya. Complete hone ka wada nahi karunga. Ops team review kar sakti hai.",
 "अभी बदलाव की पुष्टि नहीं हो पाई। पूरा होने का दावा नहीं करूंगा। संचालन टीम समीक्षा कर सकती है।",
 "மாற்றத்தை இன்னும் உறுதி செய்ய முடியவில்லை. முடிந்ததாக கூற மாட்டேன். செயல்பாட்டு குழு பரிசீலிக்கலாம்."),
"handoff":("I couldn't complete this safely. The operations desk can review your request.",
 "Yeh request safely complete nahi hui. Ops team review kar sakti hai.","यह अनुरोध सुरक्षित रूप से पूरा नहीं हो पाया। संचालन टीम समीक्षा कर सकती है।","இந்த கோரிக்கையை பாதுகாப்பாக முடிக்க முடியவில்லை. செயல்பாட்டு குழு பரிசீலிக்கலாம்."),
"checking":("The update is still being checked. No additional booking has been made.",
 "Update verify ho raha hai. Koi extra booking nahi ki gayi hai.","बदलाव की जांच हो रही है। अतिरिक्त बुकिंग नहीं की गई है।","மாற்றம் இன்னும் சரிபார்க்கப்படுகிறது. கூடுதல் பதிவு செய்யப்படவில்லை."),
"already":("This delivery request has already been resolved. No additional change was made.",
 "Is delivery request ka resolution pehle hi ho chuka hai. Koi extra change nahi hua.","इस डिलीवरी अनुरोध का समाधान पहले ही हो चुका है। अतिरिक्त बदलाव नहीं किया गया।","இந்த டெலிவரி கோரிக்கை ஏற்கனவே தீர்க்கப்பட்டது. கூடுதல் மாற்றம் செய்யவில்லை."),
"reminder":("Reminder: we can help with your failed delivery. Please reply with your preference.",
 "Reminder: aapki delivery mein madad kar sakte hain. Apni preference batayein.","याद दिलाना: असफल डिलीवरी में हम मदद कर सकते हैं। अपनी पसंद बताएं।","நினைவூட்டல்: தோல்வியுற்ற டெலிவரிக்கு உதவலாம். உங்கள் விருப்பத்தை தெரிவிக்கவும்."),
}
INTRO={Reason.UNREACHABLE:"unreachable",Reason.ADDRESS:"address",Reason.FUTURE_DELIVERY:"future",
       Reason.REFUSED:"refused",Reason.COD_NOT_READY:"cod"}
SLOT={"morning":("morning","subah","सुबह","காலை"),"afternoon":("afternoon","dopahar","दोपहर","மதியம்"),
      "evening":("evening","shaam","शाम","மாலை")}


def render(key,language,**fields):
    idx=L.index(language or Language.EN)
    if "slot" in fields: fields["slot"]=SLOT[fields["slot"]][idx]
    return MSG[key][idx].format(**fields)


def intro(reason,language):
    return render(INTRO[reason],language or Language.EN)+(render("language_hint",Language.EN) if language is None else "")


CONFIRM_KEYS={Action.REATTEMPT:"confirm_slot",Action.ADDRESS_UPDATE:"confirm_address",
              Action.PREPAID:"confirm_prepaid",Action.RTO:"confirm_rto"}
SUCCESS_KEYS={Action.REATTEMPT:"success_slot",Action.ADDRESS_UPDATE:"success_address",
              Action.PREPAID:"success_prepaid",Action.RTO:"success_rto",Action.OPT_OUT:"stop"}


def confirm(action,payload,language):
    return render(CONFIRM_KEYS[action],language,**payload)


def success(action,payload,language):
    return render(SUCCESS_KEYS[action],language,**payload)
