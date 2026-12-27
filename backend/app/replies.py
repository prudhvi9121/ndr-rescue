"""Only approved text reaches the customer. The model never writes a reply."""

LANGUAGES = ("en", "hinglish", "hi", "ta")

COPY = {
    "reminder": (
        "Do you still need help with this delivery? Reply here when you’re ready. Send STOP to opt out.",
        "Delivery mein abhi bhi madad chahiye? Jab convenient ho yahan reply karein. Messages rokne ke liye STOP bhejein.",
        "क्या आपको डिलीवरी में अभी भी मदद चाहिए? जब सुविधाजनक हो, यहाँ जवाब दें। संदेश रोकने के लिए STOP भेजें।",
        "டெலிவரிக்கு இன்னும் உதவி தேவையா? வசதியான நேரத்தில் இங்கே பதிலளிக்கவும். செய்திகளை நிறுத்த STOP அனுப்பவும்.",
    ),
    "desk_ack": (
        "I’m from the delivery team. I’m reviewing your case.",
        "Main delivery team se hoon. Aapki delivery ki details dekh raha hoon.",
        "मैं डिलीवरी टीम से हूँ। आपकी डिलीवरी की जानकारी देख रहा हूँ।",
        "நான் டெலிவரி குழுவைச் சேர்ந்தவர். உங்கள் விவரங்களைப் பார்க்கிறேன்.",
    ),
    "desk_time": (
        "Which day and time would work for delivery?",
        "Delivery ke liye kaunsa din aur time theek rahega?",
        "डिलीवरी के लिए कौन सा दिन और समय ठीक रहेगा?",
        "டெலிவரிக்கு எந்த நாள் மற்றும் நேரம் வசதியாக இருக்கும்?",
    ),
    "refusal_start": (
        "We couldn’t deliver your parcel. Would you like another delivery attempt or should we return it to the seller?",
        "Parcel deliver nahi ho paaya. Dobara delivery chahiye ya seller ko wapas bhejein?",
        "आपका पार्सल पहुँच नहीं पाया। दोबारा डिलीवरी करें या विक्रेता को वापस भेजें?",
        "பார்சலை வழங்க முடியவில்லை. மீண்டும் டெலிவரி வேண்டுமா அல்லது விற்பனையாளருக்குத் திருப்பி அனுப்பலாமா?",
    ),
    "keep_order": (
        "We’ll keep your order. Which day and time would work for delivery?",
        "Order wapas nahi bhejenge. Kis din aur kis time delivery chahiye?",
        "पार्सल वापस नहीं भेजेंगे। किस दिन और किस समय डिलीवरी करें?",
        "பார்சலைத் திருப்பி அனுப்ப மாட்டோம். எந்த நாள், எந்த நேரத்தில் டெலிவரி வேண்டும்?",
    ),
    "return_confirm": (
        "Returning this parcel will stop further delivery attempts. Please confirm that you want it sent back to the seller.",
        "Wapas bhejne par dobara delivery nahi hogi. Kya parcel seller ko wapas bhejna hai?",
        "वापसी के बाद दोबारा डिलीवरी नहीं होगी। क्या आप पार्सल विक्रेता को वापस भेजने की पुष्टि करते हैं?",
        "திருப்பி அனுப்பினால் மீண்டும் டெலிவரி செய்ய மாட்டோம். விற்பனையாளருக்குத் திருப்பி அனுப்ப உறுதிப்படுத்துகிறீர்களா?",
    ),
    "return_policy": (
        "I can’t promise a refund, discount or free delivery. Would you like another delivery attempt or a return to the seller?",
        "Refund, discount ya free delivery ka vaada nahi kar sakta. Dobara delivery chahiye ya return?",
        "मैं रिफ़ंड, छूट या मुफ़्त डिलीवरी का वादा नहीं कर सकता। दोबारा डिलीवरी करें या वापस भेजें?",
        "பணம் திருப்புதல், தள்ளுபடி அல்லது இலவச டெலிவரிக்கு உறுதி தர முடியாது. மீண்டும் டெலிவரி வேண்டுமா அல்லது திருப்பி அனுப்பலாமா?",
    ),
    "rto": (
        "The delivery system has registered the return to the seller.",
        "Delivery system mein seller ko return karne ki request darj ho gayi hai.",
        "विक्रेता को पार्सल वापस भेजने का अनुरोध दर्ज हो गया है।",
        "விற்பனையாளருக்குத் திருப்பி அனுப்பும் கோரிக்கை பதிவு செய்யப்பட்டது.",
    ),
    "return_review": (
        "The shipment no longer matches the open refusal report. Please contact support to check its status.",
        "Shipment ki details badal gayi hain. Status ke liye support se baat karein.",
        "शिपमेंट की जानकारी बदल गई है। स्थिति जानने के लिए सहायता टीम से संपर्क करें।",
        "பார்சல் விவரங்கள் மாறியுள்ளன. நிலையை அறிய உதவிக் குழுவை அணுகவும்.",
    ),
    "payment_start": (
        "Cash wasn’t available at delivery. Would you like to pay ₹{amount} online instead, or keep cash on delivery?",
        "Delivery ke time cash nahi tha. ₹{amount} online pay karna hai ya COD rakhna hai?",
        "डिलीवरी के समय नकद नहीं था। आप ₹{amount} ऑनलाइन देना चाहते हैं या नकद भुगतान रखना चाहते हैं?",
        "டெலிவரி நேரத்தில் பணம் இல்லை. ₹{amount} ஆன்லைனில் செலுத்த விரும்புகிறீர்களா அல்லது COD தொடர வேண்டுமா?",
    ),
    "payment_confirm": (
        "Switch this shipment from COD to prepaid for ₹{amount}? The delivery system handles the payment link. Confirming changes the payment mode only.",
        "₹{amount} ke liye COD se prepaid kar doon? Payment link delivery system bhejta hai. Confirm karne se sirf payment mode badlega.",
        "क्या ₹{amount} के इस ऑर्डर को नकद से प्रीपेड में बदलें? लिंक डिलीवरी सिस्टम भेजता है। पुष्टि से केवल भुगतान का तरीका बदलेगा।",
        "₹{amount}க்கான இந்த ஆர்டரை COD இலிருந்து ப்ரீபெய்டுக்கு மாற்றலாமா? டெலிவரி அமைப்பு இணைப்பை அனுப்பும். உறுதிப்படுத்தினால் கட்டண முறை மட்டும் மாறும்.",
    ),
    "payment_keep": (
        "We’ll keep cash on delivery. You can still choose to pay online later.",
        "COD hi rakhenge. Baad mein online payment chun sakte hain.",
        "नकद भुगतान जारी रहेगा। आप बाद में ऑनलाइन भुगतान चुन सकते हैं।",
        "COD தொடரும். பிறகு ஆன்லைன் கட்டணத்தைத் தேர்ந்தெடுக்கலாம்.",
    ),
    "payment_policy": (
        "I can’t offer a refund, discount or free delivery. The amount is ₹{amount}. You can ask our delivery team for another attempt or a return.",
        "Refund, discount ya free delivery ka vaada nahi kar sakta. Amount ₹{amount} hai. Delivery team se dobara delivery ya return ke liye keh sakte hain.",
        "मैं रिफ़ंड, छूट या मुफ़्त डिलीवरी का वादा नहीं कर सकता। राशि ₹{amount} है। दोबारा डिलीवरी या वापसी के लिए हमारी टीम से बात करें।",
        "தள்ளுபடி, பணத்தைத் திருப்புதல் அல்லது இலவச டெலிவரிக்கு உறுதி தர முடியாது. தொகை ₹{amount}. மீண்டும் டெலிவரி அல்லது திருப்பி அனுப்ப எங்கள் குழுவைத் தொடர்பு கொள்ளலாம்.",
    ),
    "payment_private": (
        "Please don’t send card numbers, PINs or OTPs here. Choose online payment or keep COD.",
        "Card number, PIN ya OTP yahan mat bhejiye. Online payment ya COD chuniye.",
        "कार्ड नंबर, पिन या ओटीपी यहाँ न भेजें। ऑनलाइन या नकद भुगतान चुनें।",
        "அட்டை எண், PIN அல்லது OTP இங்கு அனுப்ப வேண்டாம். ஆன்லைன் அல்லது COD தேர்ந்தெடுக்கவும்.",
    ),
    "link_sent": (
        "The delivery system sent the ₹{amount} payment link. Payment is still pending. Do not share a PIN or OTP here.",
        "Delivery system ne ₹{amount} ka payment link bhej diya hai. Payment abhi pending hai. Yahan PIN ya OTP share na karein.",
        "डिलीवरी सिस्टम ने ₹{amount} का भुगतान लिंक भेज दिया है। भुगतान अभी बाकी है। यहाँ पिन या ओटीपी साझा न करें।",
        "டெலிவரி அமைப்பு ₹{amount} கட்டண இணைப்பை அனுப்பியது. கட்டணம் இன்னும் நிலுவையில் உள்ளது. PIN அல்லது OTP பகிர வேண்டாம்.",
    ),
    "payment_wait": (
        "Online payment is pending. I can’t verify that a link was sent. Please contact support if you need it.",
        "Online payment pending hai. Link bhejne ki pushti nahi hui. Zarurat ho toh support se baat karein.",
        "ऑनलाइन भुगतान बाकी है। लिंक भेजने की पुष्टि नहीं हुई। ज़रूरत हो तो सहायता टीम से संपर्क करें।",
        "ஆன்லைன் கட்டணம் நிலுவையில் உள்ளது. இணைப்பு அனுப்பியதை உறுதி செய்ய முடியவில்லை. உதவிக் குழுவை அணுகவும்.",
    ),
    "prepaid": (
        "The shipment is now set to prepaid. Payment has not been verified. The delivery system handles the payment link.",
        "Payment mode ab prepaid hai. Payment verify nahi hua hai. Link delivery system bhejta hai.",
        "भुगतान का तरीका अब प्रीपेड है। भुगतान की पुष्टि अभी नहीं हुई है। लिंक डिलीवरी सिस्टम भेजता है।",
        "கட்டண முறை ப்ரீபெய்டாக மாறியது. பணம் செலுத்தியதாக உறுதி செய்யப்படவில்லை. டெலிவரி அமைப்பு இணைப்பை அனுப்பும்.",
    ),
    "payment_review": (
        "The shipment details changed. Please contact support to check the payment mode and amount.",
        "Shipment ki details badal gayi hain. Payment mode aur amount support se check karayein.",
        "शिपमेंट की जानकारी बदल गई है। भुगतान का तरीका और राशि सहायता टीम से जाँचें।",
        "ஆர்டர் விவரங்கள் மாறியுள்ளன. தொகையையும் கட்டண முறையையும் உதவிக் குழுவிடம் சரிபார்க்கவும்.",
    ),
    "address_start": (
        "We couldn’t find your address. Please share the house or flat number, street, nearby landmark, city and six-digit pincode.",
        "Address nahi mila. House ya flat number, street, landmark, city aur 6 digit ka pincode bhejiye.",
        "आपका पता नहीं मिला। घर या फ्लैट नंबर, सड़क, पास की पहचान, शहर और 6 अंकों का पिनकोड भेजें।",
        "முகவரியைக் கண்டுபிடிக்க முடியவில்லை. வீட்டு எண், தெரு, அருகிலுள்ள அடையாளம், நகரம் மற்றும் 6 இலக்க அஞ்சல் குறியீட்டை அனுப்பவும்.",
    ),
    "line1": (
        "Please include your house or flat number and street or building.",
        "House ya flat number aur street ya building ka naam bhejiye.",
        "घर या फ्लैट नंबर और सड़क या इमारत का नाम भेजें।",
        "வீட்டு எண் மற்றும் தெரு அல்லது கட்டிடத்தின் பெயரை அனுப்பவும்.",
    ),
    "landmark": (
        "What is a nearby landmark? For example, near Central Library.",
        "Paas ka koi landmark bataiye, jaise Central Library ke paas.",
        "पास का कोई पहचान चिह्न बताएं, जैसे सेंट्रल लाइब्रेरी के पास।",
        "அருகிலுள்ள அடையாளம் என்ன? உதாரணமாக, நூலகம் அருகில்.",
    ),
    "city": (
        "Which city is this in?", "Kaunsi city hai?", "यह किस शहर में है?", "இது எந்த நகரம்?",
    ),
    "pincode": (
        "Please enter a six-digit pincode starting with 1–9.",
        "6 digit ka pincode bhejiye. Pehla digit 1 se 9 hona chahiye.",
        "कृपया 6 अंकों का पिनकोड भेजें जिसका पहला अंक 1 से 9 हो।",
        "1 முதல் 9 வரை தொடங்கும் 6 இலக்க அஞ்சல் குறியீட்டை அனுப்பவும்.",
    ),
    "unserved": (
        "We can’t deliver to that pincode. Please check it or provide another delivery address.",
        "Is pincode par delivery nahi ho sakti. Pincode check karein ya doosra address bhejein.",
        "इस पिनकोड पर डिलीवरी नहीं हो सकती। पिनकोड जाँचें या दूसरा पता भेजें।",
        "இந்த அஞ்சல் குறியீட்டிற்கு டெலிவரி இல்லை. சரிபார்க்கவும் அல்லது வேறு முகவரியை அனுப்பவும்.",
    ),
    "unavailable": (
        "I couldn’t check delivery coverage. Please try again. Your address hasn’t been sent for update.",
        "Abhi pincode check nahi ho paaya. Dobara koshish karein. Address update nahi bheja gaya.",
        "पिनकोड की जाँच नहीं हो पाई। फिर कोशिश करें। पता बदलने का अनुरोध नहीं भेजा गया।",
        "அஞ்சல் குறியீட்டைச் சரிபார்க்க முடியவில்லை. மீண்டும் முயலவும். மாற்றம் அனுப்பப்படவில்லை.",
    ),
    "address_confirm": (
        "We deliver to this pincode. Please confirm that the address you provided, including the city, is correct.",
        "Is pincode par delivery hoti hai. Aapne jo address aur city diye hain, kya woh sahi hain?",
        "इस पिनकोड पर डिलीवरी होती है। क्या आपका दिया हुआ पता और शहर सही हैं?",
        "இந்தப் பகுதியில் டெலிவரி உண்டு. நீங்கள் கொடுத்த முழு முகவரியும் நகரமும் சரியா?",
    ),
    "address_edit": (
        "Please edit the address or send the corrected details.",
        "Address edit karein ya sahi details bhejein.",
        "पता बदलें या सही जानकारी भेजें।", "முகவரியைத் திருத்தவும் அல்லது சரியான விவரங்களை அனுப்பவும்.",
    ),
    "updated": (
        "Your delivery address has been updated and verified.",
        "Aapka delivery address update aur verify ho gaya hai.",
        "आपका डिलीवरी पता बदल दिया गया है और जाँच लिया गया है।",
        "உங்கள் டெலிவரி முகவரி மாற்றப்பட்டு சரிபார்க்கப்பட்டது.",
    ),
    "review": (
        "The address record has changed since your confirmation. Please contact support to verify it before booking.",
        "Address record badal gaya hai. Booking se pehle support se address verify karayein.",
        "पते का रिकॉर्ड बदल गया है। बुकिंग से पहले कृपया सहायता टीम से जाँच कराएँ।",
        "முகவரிப் பதிவு மாறியுள்ளது. முன்பதிவுக்கு முன் உதவிக் குழுவிடம் சரிபார்க்கவும்.",
    ),
    "choose_delivery": (
        "When should we try delivery at the corrected address? Choose a day and a morning, afternoon or evening slot.",
        "Naye address par kis din aayein? Subah, dopahar ya shaam ka time chuniye.",
        "सही पते पर किस दिन डिलीवरी करें? सुबह, दोपहर या शाम का समय चुनें।",
        "திருத்தப்பட்ட முகவரிக்கு எந்த நாளில் வரலாம்? காலை, மதியம் அல்லது மாலையைத் தேர்ந்தெடுக்கவும்.",
    ),
    "start": (
        "Hi! We couldn't deliver your parcel. Which day and time would work for another attempt?",
        "Hi! Aapka parcel deliver nahi ho paaya. Kis din aur kis time dobara bhejein?",
        "नमस्ते! आपका पार्सल पहुँच नहीं पाया। दोबारा किस दिन और किस समय भेजें?",
        "வணக்கம்! உங்கள் பார்சலை வழங்க முடியவில்லை. மீண்டும் எந்த நாள், எந்த நேரத்தில் வரலாம்?",
    ),
    "date": (
        "Which date works for you? Please choose a day below.",
        "Kaunsa din theek rahega? Neeche se din chuniye.",
        "कौन सा दिन ठीक रहेगा? नीचे से दिन चुनें।",
        "எந்த நாள் வசதியாக இருக்கும்? கீழே ஒரு நாளைத் தேர்ந்தெடுக்கவும்.",
    ),
    "slot": (
        "What time works on {day} — morning, afternoon or evening?",
        "{day} ko kab aayein — subah, dopahar ya shaam?",
        "{day} को कब आएँ — सुबह, दोपहर या शाम?",
        "{day} அன்று எப்போது வரலாம் — காலை, மதியம் அல்லது மாலை?",
    ),
    "confirm": (
        "Shall I schedule another delivery attempt for {day}, {slot}?",
        "{day} ko {slot} delivery dobara schedule kar doon?",
        "क्या {day} को {slot} फिर से डिलीवरी तय कर दूँ?",
        "{day} அன்று {slot} மீண்டும் டெலிவரி செய்ய ஏற்பாடு செய்யலாமா?",
    ),
    "invalid": (
        "We can try today or within the next three days, except Sundays. Please choose an available date.",
        "Aaj se agle 3 din tak delivery ho sakti hai, Sunday ko nahi. Koi available din chuniye.",
        "आज से अगले 3 दिन तक डिलीवरी हो सकती है, रविवार को नहीं। उपलब्ध दिन चुनें।",
        "இன்று முதல் அடுத்த 3 நாட்கள் வரை ஞாயிறு தவிர மற்ற நாட்களில் வரலாம். ஒரு நாளைத் தேர்ந்தெடுக்கவும்.",
    ),
    "clarify": (
        "I can help reschedule this delivery. Please choose one date and one time slot.",
        "Delivery dobara schedule karne ke liye ek din aur ek time chuniye.",
        "दोबारा डिलीवरी के लिए एक दिन और एक समय चुनें।",
        "மீண்டும் டெலிவரி செய்ய ஒரு நாளையும் ஒரு நேரத்தையும் தேர்வு செய்யவும்.",
    ),
    "policy": (
        "I can’t offer discounts, refunds or free delivery. I can help choose another delivery time.",
        "Main discount, refund ya free delivery ka vaada nahi kar sakta. Naya time chun sakte hain.",
        "मैं छूट, रिफ़ंड या मुफ़्त डिलीवरी का वादा नहीं कर सकता। आप नया समय चुन सकते हैं।",
        "தள்ளுபடி, பணத்தைத் திருப்பித் தருதல் அல்லது இலவச டெலிவரிக்கு உறுதி தர முடியாது. வேறு நேரம் தேர்வு செய்யலாம்.",
    ),
    "opt_out_ack": (
        "You’ve opted out. We won’t send further messages about this shipment.",
        "Messages band kar diye hain. Is parcel ke liye aur messages nahi bhejenge.",
        "संदेश बंद कर दिए हैं। इस पार्सल के बारे में अब कोई संदेश नहीं आएगा।",
        "இந்தப் பார்சல் பற்றிய செய்திகள் நிறுத்தப்பட்டன. இனி செய்திகள் அனுப்பப்படாது.",
    ),
    "closed": (
        "Sorry for the trouble. I’ll close this chat. Our delivery team is available if you need help.",
        "Pareshani ke liye maaf kijiye. Chat yahin band karte hain. Madad ke liye delivery team se baat kar sakte hain.",
        "असुविधा के लिए क्षमा करें। बातचीत यहीं समाप्त करते हैं। मदद के लिए हमारी डिलीवरी टीम से संपर्क कर सकते हैं।",
        "சிரமத்திற்கு மன்னிக்கவும். உரையாடலை இத்துடன் முடிக்கிறேன். உதவிக்கு எங்கள் டெலிவரி குழுவைத் தொடர்பு கொள்ளலாம்.",
    ),
    "scheduled": (
        "Your next delivery attempt is scheduled for {day}, {slot}.",
        "Aapki delivery {day} ko {slot} ke liye schedule ho gayi hai.",
        "आपकी अगली डिलीवरी {day} को {slot} तय हो गई है।",
        "உங்கள் அடுத்த டெலிவரி {day} அன்று {slot} திட்டமிடப்பட்டுள்ளது.",
    ),
}

SLOTS = {
    "morning": ("morning", "subah", "सुबह", "காலை"),
    "afternoon": ("afternoon", "dopahar", "दोपहर", "மதியம்"),
    "evening": ("evening", "shaam", "शाम", "மாலை"),
}


def say(state, key):
    index = LANGUAGES.index(state["language"])
    slot = state.get("slot")
    message = COPY[key][index].format(day=state.get("date"), slot=SLOTS[slot][index] if slot else "",
                                     amount=state.get("amount"))
    state["messages"].append({"sender": "agent", "text": message, "template": key})
