"""Hindi (Devanagari) -> Roman "Hinglish", the way people type it in chats: "main kal office jaunga".

The Hindi speech model writes Devanagari. For people who type Hindi in English letters that is unreadable, so
after the rule cleanup (which still needs Devanagari cues such as "नहीं मतलब") this module rewrites every
Devanagari word in Roman letters. Everything that is not Devanagari (English words, digits, punctuation) is kept.

How a word is converted:
  1. COMMON: everyday words and verb forms with their usual chat spelling (है -> hai, नहीं -> nahi, जाऊँगा -> jaunga).
  2. LOANWORDS: English words Whisper spells in Devanagari go back to English (वीडियो -> video, ऐप -> app).
  3. Otherwise a rule-based transliteration with schwa deletion (कमल -> kamal, समझना -> samajhna).
"""

import re

# Letters, vowel signs and digits; the danda "।" (U+0964) and "॥" are punctuation and are handled separately.
DEVANAGARI_RE = re.compile("[ऀ-ॣ०-ॿ]+")
_NUKTA = "़"
_VIRAMA = "्"

_CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
}
_NUKTA_CONS = {"क": "k", "ख": "kh", "ग": "g", "ज": "z", "ड": "r", "ढ": "rh", "फ": "f"}
# Precomposed nukta letters (U+0958..U+095F) come out of some models in one piece.
_PRECOMPOSED = {"क़": ("क", "k"), "ख़": ("ख", "kh"), "ग़": ("ग", "g"), "ज़": ("ज", "z"), "ड़": ("ड", "r"),
                "ढ़": ("ढ", "rh"), "फ़": ("फ", "f"), "य़": ("य", "y")}
# "a*" / "i*" / "u*" are long vowels that are written long (aa, ee, oo) in a heavy syllable and short in a light one.
_MATRAS = {"ा": "a*", "ि": "i", "ी": "i*", "ु": "u", "ू": "u*", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
           "ॅ": "e", "ॉ": "o", "ॆ": "e", "ॊ": "o"}
_INDEPENDENT = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai",
                "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e"}
_DIGITS = {c: str(i) for i, c in enumerate("०१२३४५६७८९")}
_LABIAL = set("पफबभम")
_LONG = {"a*": ("aa", "a"), "i*": ("ee", "i"), "u*": ("oo", "u")}

COMMON = {
    "हाई": "hi", "हाय": "hi", "हेलो": "hello", "हैलो": "hello", "ओके": "ok", "थैंक": "thank", "यू": "you",
    "वाला": "wala", "वाली": "wali", "वाले": "wale", "वालों": "walon", "बताने": "batane", "बताना": "batana",
    "बताया": "bataya", "बताता": "batata", "बताऊंगा": "bataunga", "बताऊँगा": "bataunga", "रहा": "raha", "रही": "rahi",
    "रहे": "rahe", "करने": "karne", "करना": "karna", "करते": "karte", "करता": "karta", "करती": "karti",
    "करेंगे": "karenge", "करूंगा": "karunga", "करूँगा": "karunga", "चाहिए": "chahiye", "लिए": "liye", "इसलिए": "isliye",
    "क्योंकि": "kyunki", "लेकिन": "lekin", "बहुत": "bahut", "अच्छा": "accha", "ठीक": "theek", "सकते": "sakte",
    "सकता": "sakta", "सकती": "sakti", "हूं": "hoon", "वीडियो": "video", "मॉडल": "model", "मॉडेल": "model",
    "टाइम": "time", "रिकॉर्डिंग": "recording", "रिकॉर्ड": "record", "स्क्रिप्ट": "script", "एडिटिंग": "editing",
    "एडिट": "edit", "फुल": "full", "डिटेल": "detail", "प्रॉम्प्ट": "prompt", "इस्तेमाल": "istemal", "काम": "kaam",
    "लोग": "log", "सब": "sab", "कुछ": "kuch", "क्रिएट": "create", "चैनल": "channel", "फाइल": "file",
    "डाउनलोड": "download", "अपलोड": "upload", "सेटिंग": "setting", "बटन": "button", "स्क्रीन": "screen",
    "कंप्यूटर": "computer", "लैपटॉप": "laptop", "मोबाइल": "mobile", "फोन": "phone", "ऑनलाइन": "online",
    "क्लास": "class", "मीटिंग": "meeting", "प्रॉब्लम": "problem", "सिस्टम": "system", "सॉफ्टवेयर": "software",
    "वेबसाइट": "website", "इंटरनेट": "internet", "मैसेज": "message", "ग्रुप": "group", "लिंक": "link",
    # to be
    "है": "hai", "हैं": "hain", "हूँ": "hoon", "हूं": "hoon", "हो": "ho", "था": "tha", "थी": "thi", "थे": "the",
    "थीं": "thin", "होगा": "hoga", "होगी": "hogi", "होंगे": "honge", "हुआ": "hua", "हुई": "hui", "हुए": "hue",
    "होना": "hona", "होता": "hota", "होती": "hoti", "होते": "hote", "हो गया": "ho gaya",
    # pronouns
    "मैं": "main", "मैंने": "maine", "मुझे": "mujhe", "मुझको": "mujhko", "मेरा": "mera", "मेरी": "meri", "मेरे": "mere",
    "हम": "hum", "हमने": "humne", "हमें": "hamein", "हमारा": "hamara", "हमारी": "hamari", "हमारे": "hamare",
    "तुम": "tum", "तुमने": "tumne", "तुम्हें": "tumhein", "तुम्हारा": "tumhara", "तुम्हारी": "tumhari", "तू": "tu",
    "तुझे": "tujhe", "तेरा": "tera", "तेरी": "teri", "आप": "aap", "आपने": "aapne", "आपका": "aapka", "आपकी": "aapki",
    "आपके": "aapke", "आपको": "aapko", "यह": "yeh", "ये": "ye", "वह": "woh", "वो": "wo", "वे": "woh", "इसे": "ise",
    "उसे": "use", "इसका": "iska", "उसका": "uska", "इसकी": "iski", "उसकी": "uski", "इन": "in", "उन": "un",
    "उनका": "unka", "उनकी": "unki", "वही": "wahi", "यही": "yahi", "खुद": "khud", "अपना": "apna", "अपनी": "apni",
    "अपने": "apne", "कोई": "koi", "कुछ": "kuch", "सब": "sab", "सभी": "sabhi", "सारा": "saara", "सारे": "saare",
    # question words
    "क्या": "kya", "कौन": "kaun", "कब": "kab", "कहाँ": "kahan", "कहां": "kahan", "क्यों": "kyun", "क्यूँ": "kyun",
    "कैसे": "kaise", "कैसा": "kaisa", "कैसी": "kaisi", "कितना": "kitna", "कितनी": "kitni", "कितने": "kitne",
    "किस": "kis", "किसी": "kisi", "किसको": "kisko", "कौनसा": "kaunsa", "कौन सा": "kaun sa",
    # places / time
    "यहाँ": "yahan", "यहां": "yahan", "वहाँ": "wahan", "वहां": "wahan", "जहाँ": "jahan", "जहां": "jahan",
    "आज": "aaj", "कल": "kal", "परसों": "parso", "अभी": "abhi", "अब": "ab", "जब": "jab", "तब": "tab", "कभी": "kabhi",
    "हमेशा": "hamesha", "फिर": "phir", "पहले": "pehle", "बाद": "baad", "दिन": "din", "रात": "raat", "सुबह": "subah",
    "शाम": "shaam", "साल": "saal", "महीना": "mahina", "हफ्ता": "hafta", "समय": "samay", "वक्त": "waqt", "वक़्त": "waqt",
    "जल्दी": "jaldi", "धीरे": "dheere", "देर": "der", "अंदर": "andar", "बाहर": "bahar", "ऊपर": "upar", "नीचे": "neeche",
    "बीच": "beech", "सामने": "saamne", "पास": "paas", "दूर": "door", "साथ": "saath", "तक": "tak",
    # postpositions and joiners
    "में": "mein", "मे": "mein", "से": "se", "को": "ko", "का": "ka", "की": "ki", "के": "ke", "ने": "ne", "पर": "par",
    "पे": "pe", "लिए": "liye", "लिये": "liye", "और": "aur", "या": "ya", "लेकिन": "lekin", "मगर": "magar", "कि": "ki",
    "क्योंकि": "kyunki", "अगर": "agar", "तो": "to", "भी": "bhi", "ही": "hi", "इसलिए": "isliye", "जैसे": "jaise",
    "ऐसे": "aise", "वैसे": "waise", "जैसा": "jaisa", "ऐसा": "aisa", "वैसा": "waisa", "सिर्फ": "sirf", "बस": "bas",
    "बिल्कुल": "bilkul", "बिलकुल": "bilkul", "शायद": "shayad", "ज़रूर": "zaroor", "जरूर": "zaroor", "ज़रूरी": "zaroori",
    "जरूरी": "zaroori", "सच": "sach", "सही": "sahi", "गलत": "galat", "मतलब": "matlab", "यानी": "yaani",
    # no / yes
    "नहीं": "nahi", "नही": "nahi", "ना": "na", "मत": "mat", "हाँ": "haan", "हां": "haan", "जी": "ji",
    # quantity / quality
    "बहुत": "bahut", "थोड़ा": "thoda", "थोड़ी": "thodi", "थोड़े": "thode", "ज़्यादा": "zyada", "ज्यादा": "zyada",
    "कम": "kam", "अच्छा": "accha", "अच्छी": "acchi", "अच्छे": "acche", "बुरा": "bura", "ठीक": "theek", "बड़ा": "bada",
    "बड़ी": "badi", "बड़े": "bade", "छोटा": "chhota", "छोटी": "chhoti", "नया": "naya", "नई": "nayi", "नए": "naye",
    "पुराना": "purana", "एक": "ek", "दो": "do", "तीन": "teen", "चार": "chaar", "पाँच": "paanch", "पांच": "paanch",
    "छह": "chhah", "सात": "saat", "आठ": "aath", "नौ": "nau", "दस": "das", "सौ": "sau", "हज़ार": "hazaar",
    "हजार": "hazaar", "लाख": "lakh", "पहला": "pehla", "दूसरा": "doosra", "तीसरा": "teesra",
    # nouns
    "काम": "kaam", "बात": "baat", "लोग": "log", "घर": "ghar", "दोस्त": "dost", "यार": "yaar", "भाई": "bhai",
    "पैसा": "paisa", "पैसे": "paise", "नाम": "naam", "सवाल": "sawaal", "जवाब": "jawab", "चीज़": "cheez",
    "चीज": "cheez", "बार": "baar", "तरह": "tarah", "वजह": "wajah", "दुनिया": "duniya", "ज़िंदगी": "zindagi",
    "पता": "pata", "मदद": "madad", "शुरू": "shuru", "खत्म": "khatam", "ख़त्म": "khatam", "बंद": "band",
    # verbs (stems and common forms)
    "करना": "karna", "करो": "karo", "करें": "karein", "कर": "kar", "करता": "karta", "करती": "karti", "करते": "karte",
    "किया": "kiya", "करूँगा": "karunga", "करूंगा": "karunga", "करूँगी": "karungi", "करेगा": "karega", "करेगी": "karegi",
    "करेंगे": "karenge", "जाना": "jaana", "जाओ": "jao", "जा": "ja", "जाता": "jaata", "जाती": "jaati", "जाते": "jaate",
    "जाऊँगा": "jaunga", "जाऊंगा": "jaunga", "जाऊँगी": "jaungi", "जाएगा": "jayega", "जाएगी": "jayegi", "गया": "gaya",
    "गई": "gayi", "गए": "gaye", "गयी": "gayi", "आना": "aana", "आओ": "aao", "आया": "aaya", "आई": "aayi", "आए": "aaye",
    "आऊँगा": "aaunga", "आऊंगा": "aaunga", "आऊँगी": "aaungi", "आएगा": "aayega", "आएगी": "aayegi", "देना": "dena",
    "दे": "de", "दिया": "diya", "दिखाओ": "dikhao", "लेना": "lena", "लो": "lo", "ले": "le", "लिया": "liya",
    "बोलना": "bolna", "बोल": "bol", "बोलो": "bolo", "कहना": "kehna", "कहा": "kaha", "कह": "keh", "बताओ": "batao",
    "बताना": "batana", "बताया": "bataya", "सुनो": "suno", "सुन": "sun", "देखो": "dekho", "देखना": "dekhna",
    "देखा": "dekha", "देख": "dekh", "समझ": "samajh", "समझना": "samajhna", "समझा": "samjha", "समझाओ": "samjhao",
    "चलो": "chalo", "चलना": "chalna", "चल": "chal", "रहा": "raha", "रही": "rahi", "रहे": "rahe", "सकता": "sakta",
    "सकती": "sakti", "सकते": "sakte", "चाहिए": "chahiye", "चाहिये": "chahiye", "चाहता": "chahta", "चाहती": "chahti",
    "चाहते": "chahte", "बनाना": "banana", "बनाओ": "banao", "बनाया": "banaya", "बनी": "bani", "बनानी": "banani",
    "बने": "bane", "बनाई": "banai", "मिलना": "milna", "मिला": "mila", "मिल": "mil", "लगता": "lagta", "लगा": "laga",
    "रखना": "rakhna", "रखो": "rakho", "भेजो": "bhejo", "भेज": "bhej", "भेजना": "bhejna", "खोलो": "kholo",
    "लिखो": "likho", "लिखना": "likhna", "पढ़ो": "padho", "पढ़ना": "padhna", "सीखना": "seekhna", "डालो": "daalo",
    "हटाओ": "hatao", "हटा": "hata", "चलाओ": "chalao", "रुको": "ruko", "पड़ेगा": "padega", "पड़ता": "padta",
    "चाहूँगा": "chahunga", "चाहूंगा": "chahunga", "बैठो": "baitho", "उठो": "utho", "आज़ाद": "aazaad",
    "पसंद": "pasand", "सोचा": "socha", "सोच": "soch", "सोचना": "sochna", "पूछा": "poocha", "पूछो": "poochho",
    "मिलेगा": "milega", "मिलेगी": "milegi", "होगा": "hoga", "लगे": "lage", "लगी": "lagi", "दिखता": "dikhta",
    "दिखा": "dikha", "दिख": "dikh", "समझाना": "samjhana", "ज़रा": "zara", "जरा": "zara", "ऐसी": "aisi",
}

# English words that Whisper spells in Devanagari, restored to English.
LOANWORDS = {
    "वीडियो": "video", "वीडियोज़": "videos", "वीडियोज": "videos", "वेबसाइट": "website", "वेबसाइट्स": "websites",
    "ऐप": "app", "एप": "app", "ऐप्स": "apps", "एप्स": "apps", "ऑफिस": "office", "ऑफ़िस": "office", "फोन": "phone",
    "फ़ोन": "phone", "मोबाइल": "mobile", "कंप्यूटर": "computer", "कम्प्यूटर": "computer", "लैपटॉप": "laptop",
    "ईमेल": "email", "मैसेज": "message", "मैसेजेस": "messages", "कॉल": "call", "ऑनलाइन": "online", "ऑफलाइन": "offline",
    "यूट्यूब": "youtube", "इंस्टाग्राम": "instagram", "फेसबुक": "facebook", "व्हाट्सएप": "whatsapp",
    "व्हाट्सऐप": "whatsapp", "टेलीग्राम": "telegram", "गूगल": "google", "चैनल": "channel", "लिंक": "link",
    "फोटो": "photo", "फ़ोटो": "photo", "प्रॉब्लम": "problem", "प्रोब्लम": "problem", "सॉफ्टवेयर": "software",
    "इंटरनेट": "internet", "बटन": "button", "सेटिंग": "setting", "सेटिंग्स": "settings", "एडिट": "edit",
    "एडिटिंग": "editing", "प्रोजेक्ट": "project", "क्लास": "class", "कोर्स": "course", "बॉट": "bot", "ग्रुप": "group",
    "पोस्ट": "post", "रील": "reel", "रील्स": "reels", "सब्सक्राइब": "subscribe", "कमेंट": "comment",
    "कमेंट्स": "comments", "शेयर": "share", "लाइक": "like", "फॉलो": "follow", "ओके": "ok", "हेलो": "hello",
    "हैलो": "hello", "हाय": "hi", "सॉरी": "sorry", "थैंक्यू": "thank you", "प्लीज़": "please", "प्लीज": "please",
    "मैनेजर": "manager", "एडमिन": "admin", "यूज़र": "user", "यूजर": "user", "अकाउंट": "account", "पासवर्ड": "password",
    "पेमेंट": "payment", "स्क्रीनशॉट": "screenshot", "प्रॉम्प्ट": "prompt", "एआई": "AI", "ऐ आई": "AI",
    "मॉडल": "model", "डेटा": "data", "फाइल": "file", "फ़ाइल": "file", "फोल्डर": "folder", "टाइम": "time",
    "टेस्ट": "test", "ट्राई": "try", "फिक्स": "fix", "अपडेट": "update", "डिलीट": "delete", "सेव": "save",
    "डाउनलोड": "download", "अपलोड": "upload", "ऑडियो": "audio", "म्यूजिक": "music", "म्यूज़िक": "music",
    "ट्रेलर": "trailer", "थंबनेल": "thumbnail", "कैप्शन": "caption", "ब्लॉग": "blog", "बिज़नेस": "business",
    "बिजनेस": "business", "मार्केटिंग": "marketing", "कस्टमर": "customer", "क्लाइंट": "client", "स्टूडेंट": "student",
    "टीचर": "teacher", "कंटेंट": "content", "क्रिएटर": "creator", "ट्रेंड": "trend", "वायरल": "viral", "फीचर": "feature",
    "ऑप्शन": "option", "ऑप्शंस": "options", "आइडिया": "idea", "प्लान": "plan", "टूल": "tool", "टूल्स": "tools",
    "सर्वर": "server", "कोड": "code", "ऑर्डर": "order", "आईडी": "ID", "आई डी": "ID", "ओनर": "owner",
    "मिनट": "minute", "मिनिट": "minute", "सेकंड": "second", "सेकेंड": "second", "घंटा": "ghanta", "घंटे": "ghante",
    "वर्ज़न": "version", "वर्जन": "version", "स्टेप": "step", "स्टाइल": "style", "थीम": "theme", "डिज़ाइन": "design",
    "डिजाइन": "design", "ऐनिमेशन": "animation", "एनिमेशन": "animation", "टेक्स्ट": "text", "वॉइस": "voice",
    "ऐड": "add", "एड": "add", "रिमूव": "remove", "चेंज": "change", "क्रिएट": "create", "सेंड": "send",
}


# Added after real Hinglish dictations came out as "bol" (ball), "bait" (bat), "Raahool" (Rahul).
MORE_LOANWORDS = {
    # sport and things people buy
    "बॉल": "ball", "बॉल्स": "balls", "बैट": "bat", "बैड": "bat", "बेट": "bat", "बैडमिंटन": "badminton",
    "बैटमिंटन": "badminton", "क्रिकेट": "cricket", "किर्केट": "cricket", "क्रिकट": "cricket", "फुटबॉल": "football",
    "फ़ुटबॉल": "football", "टेनिस": "tennis", "रैकेट": "racket", "जर्सी": "jersey", "शूज़": "shoes", "शूज": "shoes",
    "शू": "shoe", "टीशर्ट": "t-shirt", "टी-शर्ट": "t-shirt", "शर्ट": "shirt", "जींस": "jeans", "पैंट": "pant",
    "बैग": "bag", "बॉटल": "bottle", "बोतल": "bottle", "हेडफोन": "headphone", "हेडफ़ोन": "headphone", "हेटफॉन": "headphone",
    "हेडफोन्स": "headphones", "ईयरफोन": "earphone", "ईयरबड्स": "earbuds", "चार्जर": "charger", "केबल": "cable",
    "माउस": "mouse", "कीबोर्ड": "keyboard", "पेन": "pen", "पेंसिल": "pencil", "बुक": "book", "कॉपी": "copy",
    "टिकट": "ticket", "पिज़्ज़ा": "pizza", "पिज्जा": "pizza", "बर्गर": "burger", "केक": "cake", "चॉकलेट": "chocolate",
    "कॉफी": "coffee", "कॉफ़ी": "coffee", "जूस": "juice", "आइसक्रीम": "ice cream", "गिफ्ट": "gift", "गिफ़्ट": "gift",
    "ऑर्डर": "order", "डिलीवरी": "delivery", "पेमेंट": "payment", "प्राइस": "price", "ऑफर": "offer", "ऑफ़र": "offer",
    # talk
    "सॉरी": "sorry", "प्लीज": "please", "प्लीज़": "please", "थैंक्स": "thanks", "थैंक्यू": "thank you", "वेलकम": "welcome",
    "बाय": "bye", "गुड": "good", "नाइस": "nice", "कूल": "cool", "ओके": "ok", "ओक": "ok", "येस": "yes", "नो": "no",
    "हे": "hey", "डन": "done", "शुअर": "sure", "रेडी": "ready", "फ्री": "free", "बिज़ी": "busy", "बिजी": "busy",
    "एक्चुअली": "actually", "बेसिकली": "basically", "सीरियसली": "seriously", "ऑब्वियसली": "obviously",
    "लाइक": "like", "डायरेक्ट": "direct", "सिंपल": "simple", "परफेक्ट": "perfect", "एक्ज़ैक्टली": "exactly",
    "एग्जैक्टली": "exactly", "एक्जेक्टली": "exactly",
    # school, work, tech
    "स्कूल": "school", "कॉलेज": "college", "टीचर": "teacher", "सर": "sir", "मैम": "ma'am", "होमवर्क": "homework",
    "एग्जाम": "exam", "एग्ज़ाम": "exam", "टेस्ट": "test", "रिजल्ट": "result", "प्रोजेक्ट": "project", "रिपोर्ट": "report",
    "ऑफिस": "office", "बॉस": "boss", "क्लाइंट": "client", "टीम": "team", "डिज़ाइन": "design", "डिजाइन": "design",
    "पेज": "page", "लॉगिन": "login", "बग": "bug", "कोड": "code", "ऐप": "app", "टेक्स्ट": "text", "टेक्स": "text",
    "वॉइस": "voice", "वोईस": "voice", "वॉयस": "voice", "समराइज": "summarize", "समराइज़": "summarize",
    "समाराइज": "summarize", "सम्मराइज": "summarize", "समरी": "summary", "बुलेट": "bullet", "पॉइंट": "point",
    "पॉइंट्स": "points", "प्रम्ट": "prompt", "प्रॉम्ट": "prompt", "प्रोम्प्ट": "prompt", "ईमेल": "email", "मेल": "mail",
    "चैट": "chat", "कॉल": "call", "वीडियो": "video", "यूट्यूब": "YouTube", "इंस्टाग्राम": "Instagram",
    "व्हाट्सएप": "WhatsApp", "व्हाट्सऐप": "WhatsApp", "गूगल": "Google", "चैटजीपीटी": "ChatGPT", "एआई": "AI",
    "मॉडल": "model", "शॉर्टकट": "shortcut", "की": "ki", "रिकॉर्डिंग": "recording", "टाइमर": "timer",
    "ऑप्शन": "option", "सेटिंग्स": "settings", "चेक": "check", "फिक्स": "fix", "चेंज": "change", "अपडेट": "update",
    "प्रॉब्लम": "problem", "इशू": "issue", "मिस्टेक": "mistake", "स्पेलिंग": "spelling", "ग्रामर": "grammar",
    "इंग्लिश": "English", "हिंदी": "Hindi", "हिंग्लिश": "Hinglish", "बंगाली": "Bengali",
    "मार्केट": "market", "मॉल": "mall", "शॉप": "shop", "शॉपिंग": "shopping", "डॉक्टर": "doctor", "हॉस्पिटल": "hospital",
    "स्टेशन": "station", "बस": "bus", "ट्रेन": "train", "कार": "car", "बाइक": "bike", "पार्टी": "party",
    "बर्थडे": "birthday", "वीकेंड": "weekend", "मंडे": "Monday", "संडे": "Sunday", "मिनट": "minute", "सेकंड": "second",
}
# Common first names, so they are not spelled letter by letter ("Raahool").
NAMES = {
    "राहुल": "Rahul", "राहूल": "Rahul", "आयुष": "Ayush", "आयूष": "Ayush", "आयूस": "Ayush", "आयुस": "Ayush",
    "आयोस": "Ayush", "अमित": "Amit", "सुमित": "Sumit", "रोहित": "Rohit", "मोहित": "Mohit", "राज": "Raj",
    "रवि": "Ravi", "विकास": "Vikas", "आकाश": "Akash", "अंकित": "Ankit", "प्रिया": "Priya", "पूजा": "Pooja",
    "नेहा": "Neha", "अंजलि": "Anjali", "सिमरन": "Simran", "करण": "Karan", "अर्जुन": "Arjun", "विशाल": "Vishal",
    "सौरभ": "Saurabh", "गौरव": "Gaurav", "निखिल": "Nikhil", "अभिषेक": "Abhishek", "सचिन": "Sachin",
    "विराट": "Virat", "रिया": "Riya", "साहिल": "Sahil", "आदित्य": "Aditya", "हर्ष": "Harsh", "यश": "Yash",
    "अनुज": "Anuj", "दीपक": "Deepak", "मनीष": "Manish", "सुनील": "Sunil", "अनिल": "Anil", "राकेश": "Rakesh",
    "इब्राहिम": "Ibrahim", "हुसैन": "Hossain", "हुसेन": "Hussain", "अली": "Ali", "अहमद": "Ahmed", "इमरान": "Imran",
    "फ़ैज़": "Faiz", "सलमान": "Salman", "शाहरुख": "Shahrukh", "आमिर": "Aamir",
}
# the table above wins over these where both list a word
LOANWORDS = {**MORE_LOANWORDS, **NAMES, **LOANWORDS}


def has_devanagari(text: str) -> bool:
    return bool(DEVANAGARI_RE.search(text))


# -- rule-based transliteration ---------------------------------------------------------------------------

class _Unit:
    """One consonant (or independent vowel) with its vowel, as written."""
    __slots__ = ("cons", "vowel", "schwa", "nasal")

    def __init__(self, cons: str | None, vowel: str | None, schwa: bool = False, nasal: str = "") -> None:
        self.cons, self.vowel, self.schwa, self.nasal = cons, vowel, schwa, nasal


def _units(word: str) -> list[_Unit]:
    word = word.replace("ज्ञ", "ग्य")
    for pre, (base, _) in _PRECOMPOSED.items():
        word = word.replace(pre, base + _NUKTA)
    units: list[_Unit] = []
    i = 0
    while i < len(word):
        ch = word[i]
        if ch in _CONS:
            cons = _CONS[ch]
            i += 1
            if i < len(word) and word[i] == _NUKTA:
                cons = _NUKTA_CONS.get(ch, cons)
                i += 1
            unit = _Unit(cons, "a", schwa=True)
            if i < len(word) and word[i] in _MATRAS:
                unit.vowel, unit.schwa = _MATRAS[word[i]], False
                i += 1
            elif i < len(word) and word[i] == _VIRAMA:
                unit.vowel, unit.schwa = None, False
                i += 1
            units.append(unit)
        elif ch in _INDEPENDENT:
            units.append(_Unit(None, _INDEPENDENT[ch]))
            i += 1
        elif ch in "ंँ" and units:
            units[-1].nasal = "n"
            i += 1
        elif ch == "ः" and units:
            units[-1].nasal = "h"
            i += 1
        else:
            i += 1   # nukta/virama strays, avagraha, om and so on
    return units


def _delete_schwas(units: list[_Unit]) -> None:
    """Hindi drops the inherent "a" at the end of a word and in the middle of V-C-_-C-V (कमल -> kamal)."""
    if len(units) > 1 and units[-1].schwa and not units[-1].nasal:
        units[-1].vowel, units[-1].schwa = None, False
    for i in range(len(units) - 2, 0, -1):
        unit, before, after = units[i], units[i - 1], units[i + 1]
        if (unit.schwa and not unit.nasal and before.vowel is not None and after.cons is not None
                and after.vowel is not None):
            unit.vowel, unit.schwa = None, False


def _write(units: list[_Unit]) -> str:
    out = []
    last = len(units) - 1
    for i, u in enumerate(units):
        vowel = u.vowel
        if vowel in _LONG:
            long_form, short_form = _LONG[vowel]
            nxt = units[i + 1] if i < last else None
            heavy = bool(u.nasal) or (i == 0) or (nxt is not None and nxt.vowel is None)
            vowel = long_form if (heavy and i != last) or (u.nasal and i == last) else short_form
        out.append((u.cons or "") + (vowel or "") + u.nasal)
    return "".join(out)


def _nasal_before_labial(word: str, units: list[_Unit]) -> None:
    """संभव -> sambhav, not sanbhav: an anusvara before p/ph/b/bh/m is written "m"."""
    cons_iter = [c for c in word if c in _CONS]
    idx = -1
    for ch in word:
        if ch in _CONS:
            idx += 1
        elif ch == "ं" and 0 <= idx < len(units) - 1:
            following = cons_iter[idx + 1] if idx + 1 < len(cons_iter) else ""
            if following in _LABIAL:
                units[idx].nasal = "m"


def transliterate_word(word: str) -> str:
    if word in COMMON:
        return COMMON[word]
    if word in LOANWORDS:
        return LOANWORDS[word]
    if all(c in _DIGITS for c in word):
        return "".join(_DIGITS[c] for c in word)
    units = _units(word)
    _nasal_before_labial(word, units)
    _delete_schwas(units)
    return _write(units)


# Whole phrases Whisper mishears in Hinglish, put right before converting.
MISHEARD = {"बोर रहा": "बोल रहा", "बोर रही": "बोल रही", "बोर रहे": "बोल रहे"}
def fix_misheard(text: str) -> str:
    for heard, meant in MISHEARD.items():
        text = text.replace(heard, meant)
    return text


_HEY = re.compile("(^|[.!?।]\\s*)(?:है|हैं|हे|हाय)(?=[\\s,]+(?:%s)(?![ऀ-ॿ]))" % "|".join(NAMES))


def to_roman(text: str) -> str:
    """Rewrite every Devanagari word of `text` in Roman letters; other characters stay as they are."""
    if not has_devanagari(text):
        return text
    text = _HEY.sub(lambda m: m.group(1) + "Hey", text)     # "है राहुल" is "Hey Rahul", not "hai Rahul"
    text = fix_misheard(text)
    out =DEVANAGARI_RE.sub(lambda m: transliterate_word(m.group(0)), text)
    out = out.replace("॥", ".").replace("।", ".")
    out = out.translate(str.maketrans(_DIGITS))
    return re.sub(r"[ \t]+", " ", out)
