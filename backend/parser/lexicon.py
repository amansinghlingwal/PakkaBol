"""Keyword tables, item gloss table (Hinglish -> Hindi/English).

All entries are Roman, lowercase, and in the canonical form produced by
`normalize.py` (Devanagari input is mapped to these forms first). Multi-word
keywords are stored as space-separated phrases; `phrase_at` matches them
against a token list.
"""

from __future__ import annotations

from functools import cache
from typing import Iterable, Optional, Sequence

TOTAL_KW = [
    "total", "totl", "tote", "totel", "totaal", "toatal", "kul", "kul milake", "sab milake", "milake", "poora", "pura",
    "final", "fixed", "fix", "rate", "mein ho jayega", "ho jayega", "hoga", "jayega",
]
ADVANCE_KW = [
    "advance", "advans", "adv", "peshgi", "token", "booking", "agrim", "bayana",
    "pehle dena", "pehle de",
]
# Markers that turn an amount into the previously agreed total.
BASELINE_BEFORE = ["pehle", "earlier", "before it was", "pehle wala"]
BASELINE_AFTER = ["bola tha", "kaha tha", "baat hui thi", "tha", "thi", "hua tha", "tay hua tha"]

ADD_KW = [
    "add", "jodna", "jodo", "jod", "jodiye", "badhana", "bhi", "extra", "naya", "nayi",
    "naye", "also", "lagana", "lagwana", "karwana", "lagao", "dalna", "dalo",
]
REMOVE_KW = [
    "hata do", "hatao", "hata", "hatana", "hatado", "nikal do", "nikalo", "nikal",
    "cancel", "nahi chahiye", "nahin chahiye", "mat karo", "remove", "drop",
    "chhod do", "chhodo", "chhod",
]
CORRECTION_KW = [
    "nahi nahi", "nahi", "nahin", "nai", "na", "galat", "ruko", "wait", "sorry",
    "matlab", "i mean", "actually", "no",
]
REVISION_KW = ["par ab", "lekin ab", "ab total", "badal ke", "change karke", "ab se", "ab"]
UNDO_KW = [
    "undo", "undo karo", "wapas", "wapas karo", "pichla", "pichla hatao", "last change",
    "pehle jaisa", "cancel last", "pichhla",
]
REDO_KW = ["redo", "phir se lagao", "dobara lagao", "redo karo"]
DISCOUNT_KW = ["kam kar do", "kam karo", "kam", "ghata", "ghatao", "ghata do", "discount",
               "off", "chhoot", "chhut", "less"]
EXTRA_KW = ["badha", "badhao", "badha do", "extra", "upar se", "upar", "aur de dunga", "zyada", "jyada"]
SETTER_KW = ["kar do", "kardo", "karo", "kar", "rakho", "rakh", "rakh do", "hi rakho",
             "set", "karte hain", "mein", "me", "main", "mai", "denge", "dunga", "lagega", "lunga"]
ADVANCE_ZERO_KW = ["nahi", "nahin", "nai", "no", "zero", "hata", "hatao", "hata do",
                   "nahi chahiye", "mat"]
DEADLINE_KW = ["deadline", "khatam", "complete", "deliver", "delivery", "ready", "taiyar",
               "tayyar", "finish", "submit", "handover", "kaam", "poora karna"]

HONORIFICS = ["ji", "jee", "bhai", "bhaiya", "bhaiyya", "sahab", "saab", "sahib", "sir",
              "madam", "mam", "maam", "didi", "behenji", "seth"]
FILLERS = ["ji", "jee", "bhaiya", "bhai", "sahab", "saab", "sir", "madam", "uh", "um",
           "umm", "hmm", "acha", "accha", "achha", "theek hai", "thik hai", "ok", "okay"]
# Context nouns for "<Name> (ji)? ke ghar / ki dukaan / ka event".
NAME_CONTEXT_NOUNS = ["ghar", "dukaan", "dukan", "shop", "office", "kaam", "event",
                      "shaadi", "shadi", "flat", "site", "makaan", "makan", "party",
                      "function", "order"]
NAME_POSSESSIVES = ["ke", "ki", "ka"]

ITEM_SPLITTERS = ["aur", "and", ",", "+", "plus", "saath mein", "ke saath", "bhi", "tatha"]

# Hinglish item word -> {en, hi} for bilingual receipts.
ITEM_GLOSS: dict[str, dict[str, str]] = {
    "wiring": {"en": "Wiring", "hi": "वायरिंग"},
    "fan": {"en": "Fan", "hi": "पंखा"},
    "pankha": {"en": "Fan", "hi": "पंखा"},
    "light": {"en": "Light", "hi": "लाइट"},
    "switch": {"en": "Switch", "hi": "स्विच"},
    "socket": {"en": "Socket", "hi": "सॉकेट"},
    "fitting": {"en": "Fitting", "hi": "फिटिंग"},
    "installation": {"en": "Installation", "hi": "इंस्टॉलेशन"},
    "repair": {"en": "Repair", "hi": "मरम्मत"},
    "tile": {"en": "Tile work", "hi": "टाइल का काम"},
    "plumbing": {"en": "Plumbing", "hi": "प्लंबिंग"},
    "pipe": {"en": "Pipe", "hi": "पाइप"},
    "paint": {"en": "Painting", "hi": "पेंटिंग"},
    "painting": {"en": "Painting", "hi": "पेंटिंग"},
    "polish": {"en": "Polish", "hi": "पॉलिश"},
    "cement": {"en": "Cement work", "hi": "सीमेंट का काम"},
    "plaster": {"en": "Plaster", "hi": "प्लास्टर"},
    "silai": {"en": "Stitching", "hi": "सिलाई"},
    "stitching": {"en": "Stitching", "hi": "सिलाई"},
    "blouse": {"en": "Blouse", "hi": "ब्लाउज़"},
    "kurta": {"en": "Kurta", "hi": "कुर्ता"},
    "alteration": {"en": "Alteration", "hi": "ऑल्टरेशन"},
    "catering": {"en": "Catering", "hi": "खानपान"},
    "decoration": {"en": "Decoration", "hi": "सजावट"},
    "tent": {"en": "Tent", "hi": "टेंट"},
    "mehndi": {"en": "Mehndi", "hi": "मेहंदी"},
    "makeup": {"en": "Makeup", "hi": "मेकअप"},
    "photography": {"en": "Photography", "hi": "फोटोग्राफी"},
    "shoot": {"en": "Shoot", "hi": "शूट"},
    "video": {"en": "Video", "hi": "वीडियो"},
    "editing": {"en": "Editing", "hi": "एडिटिंग"},
    "logo": {"en": "Logo design", "hi": "लोगो डिज़ाइन"},
    "design": {"en": "Design", "hi": "डिज़ाइन"},
    "website": {"en": "Website", "hi": "वेबसाइट"},
    "balcony": {"en": "Balcony", "hi": "बालकनी"},
    "kitchen": {"en": "Kitchen", "hi": "रसोई"},
    "bathroom": {"en": "Bathroom", "hi": "बाथरूम"},
    "ghar": {"en": "House", "hi": "घर"},
    "poore": {"en": "Whole", "hi": "पूरे"},
    "carpentry": {"en": "Carpentry", "hi": "बढ़ईगिरी"},
    "furniture": {"en": "Furniture", "hi": "फर्नीचर"},
    "darwaza": {"en": "Door", "hi": "दरवाज़ा"},
    "khidki": {"en": "Window", "hi": "खिड़की"},
    "ac": {"en": "AC", "hi": "एसी"},
    "geyser": {"en": "Geyser", "hi": "गीज़र"},
    "inverter": {"en": "Inverter", "hi": "इन्वर्टर"},
    "sound": {"en": "Sound", "hi": "साउंड"},
    "dj": {"en": "DJ", "hi": "डीजे"},
    "cake": {"en": "Cake", "hi": "केक"},
    "tv": {"en": "TV", "hi": "टीवी"},
    "laptop": {"en": "Laptop", "hi": "लैपटॉप"},
    "computer": {"en": "Computer", "hi": "कंप्यूटर"},
    "mobile": {"en": "Mobile", "hi": "मोबाइल"},
    "phone": {"en": "Phone", "hi": "फ़ोन"},
    "fridge": {"en": "Fridge", "hi": "फ्रिज"},
    "cooler": {"en": "Cooler", "hi": "कूलर"},
    "washing": {"en": "Washing", "hi": "वॉशिंग"},
    "machine": {"en": "Machine", "hi": "मशीन"},
    "printer": {"en": "Printer", "hi": "प्रिंटर"},
    "lights": {"en": "Lights", "hi": "लाइटें"},
    "bulb": {"en": "Bulb", "hi": "बल्ब"},
    "motor": {"en": "Motor", "hi": "मोटर"},
}

# Head words that make a chunk a work item.
TRADE_NOUNS = [
    "wiring", "fitting", "installation", "repair", "painting", "paint", "polish",
    "silai", "stitching", "catering", "decoration", "design", "shoot", "editing",
    "fan", "pankha", "light", "lights", "switch", "socket", "board", "mcb", "tile",
    "tiles", "plumbing", "pipe", "cement", "plaster", "carpentry", "furniture",
    "darwaza", "door", "khidki", "window", "ac", "geyser", "inverter", "tank",
    "blouse", "kurta", "alteration", "logo", "website", "video", "photography",
    "photo", "tent", "mehndi", "makeup", "sound", "dj", "cake", "waterproofing",
    "grouting", "servicing", "service", "chimney", "lehenga", "suit", "app",
    "lights", "lighting", "bulb",
]

# Devices and appliances that are themselves the job ("TV sahi karna" = repair the TV).
DEVICE_NOUNS = [
    "tv", "television", "laptop", "computer", "pc", "mobile", "phone", "fridge", "freezer",
    "cooler", "washing", "machine", "microwave", "oven", "printer", "cctv", "camera", "router",
    "wifi", "speaker", "led", "tubelight", "motor", "pump", "heater", "iron", "mixer",
    "chimney", "purifier", "ro", "bike", "scooter", "car", "gaadi", "cycle", "watch", "tablet",
]
TRADE_NOUNS += [d for d in DEVICE_NOUNS if d not in TRADE_NOUNS]
# "<device> sahi karna" / "theek karna" / "repair karna" -> item "<device> repair".
REPAIR_VERBS = ["sahi", "theek", "thik", "repair", "marammat", "marmat", "servicing", "service"]
# Item words shown in capitals on the card and receipt.
UPPERCASE_WORDS = ["tv", "ac", "led", "cctv", "dj", "mcb", "pc", "ro", "wifi"]

# Words that may never be taken as a client name.
NAME_BLOCKLIST = [
    "ghar", "poore", "pure", "pura", "poora", "mera", "meri", "mere", "hamara", "hamare",
    "uska", "uske", "uski", "iska", "iske", "is", "us", "ye", "yeh", "woh", "wo", "aap",
    "aapke", "tum", "kaam", "balcony", "kitchen", "bathroom", "sab", "kis", "kaun",
    "unke", "inke", "apne", "apna", "dusre", "naye", "purane",
    "chhat", "deewar", "diwar", "farsh",
    # What a sentence often starts with: "Haan ji", "Suno bhai", "Good morning sir".
    "haan", "haa", "han", "ha", "haanji", "hanji", "are", "arre", "arey", "oye", "yaar", "suno",
    "sun", "suniye", "dekho", "dekh", "dekhiye", "bolo", "bol", "boliye", "batao", "bataiye",
    "likho", "likh", "likhiye", "chalo", "chaliye", "samjho", "jao", "jaiye", "aao", "aaiye", "lo",
    "lijiye", "dijiye", "kijiye", "kariye", "bilkul", "zaroor", "jaroor", "jarur", "shayad",
    "phir", "fir", "to", "toh", "kya", "kyu", "kyun", "main", "maine", "hum", "humne", "namaste",
    "namaskar", "pranam", "shukriya", "dhanyavad", "dhanyawad", "hello", "helo", "hi", "hey",
    "good", "morning", "evening", "thank", "thanks", "you", "please", "subah", "dopahar", "raat",
    "baad", "agla", "agle", "agli", "usne", "unhone", "humara", "humare", "hamari", "jab", "agar",
    "kyonki", "isliye", "ne", "pakka", "done", "jaldi", "dhanyavaad", "welcome", "sunna", "rukiye",
    "ruko", "chalega", "karenge", "dekhenge", "milega",
]
# Ordinary words that the Devanagari lexicon doesn't map: pronouns, particles, verbs, greetings and
# words about the work. They are not part of a name: "हमारे रमेश जी" is Ramesh, and "हाँ जी" is nobody.
ORDINARY_WORDS = frozenset("""
    मैं मैंने मुझे मुझको मुझसे मेरा मेरी मेरे हम हमने हमें हमको हमसे हमारा हमारी हमारे तू तूने
    तेरा तेरी तेरे तुम तुमने तुम्हें तुमको तुम्हारा तुम्हारी तुम्हारे आप आपने आपको आपसे आपका
    आपकी आपके यह ये इस इसे इसी इसने इसका इसकी इसके इससे इसमें इन इन्हें इन्होंने इनका इनकी इनके
    वह वो वे उस उसे उसी उसने उसका उसकी उसके उससे उसमें उन उन्हें उन्होंने उनका उनकी उनके खुद
    अपना अपनी अपने कौन किस किसने किसी किसे किसका कुछ क्या क्यों कैसे कैसा कैसी कितना कितने कितनी
    जो जिस जिसने जिसे जिसका जिनका जिनके सब सभी दोनों
    ने ही तो कि या यदि अगर मगर ताकि क्योंकि इसलिए यानी जब तब कब अभी फिर दोबारा हमेशा तुरंत जल्दी
    धीरे यहाँ वहाँ जहाँ कहाँ यहीं वहीं कहीं इधर उधर नीचे अंदर बाहर आगे पीछे सामने पास दूर बीच
    साथ सीधे लिए वाले वाली शायद जरूर बिल्कुल बिलकुल एकदम असल सच वैसे ऐसे जैसे बस बहुत थोड़ा
    थोड़ी इतना इतनी इतने बाकी कई दूसरा दूसरी दूसरे पहला पहली पिछले पिछली नए नये नई पुराना पुरानी
    पुराने बड़ा बड़ी अच्छी अच्छे बढ़िया महंगा महंगी महंगे सस्ता सस्ती सस्ते कृपया प्लीज जरा
    होता होती होते होना होने होगी होंगे हुआ हुए हूँ थे रहा रही रहे रहो रहना गया गयी गई गए गये जा
    जाओ जाना जाने जाता जाते जाए आ आओ आइए आना आने आया आई आए आये करने करके करता करते करेंगे किया
    किये किए कीजिए करिए करवाओ करवाना करवाया दीजिए देने देते दिये दिए दी लो लीजिए ले लेना लेने
    लिया लिये ली बोल बोलो बोलिए बोलिये बोलना बोले बोली कह कहो कहिए कहे कही कहते बता बताओ बताइए
    बताइये बताना बताया सुन सुनो सुनिए सुनिये सुना देख देखो देखिए देखिये देखना देखा लिख लिखो
    लिखिए लिखिये लिखना लिखा रख रखा रखना रखिए मिल मिला मिले मिलना मिलकर चल चला चले चलो चलिए चलिये
    चलना लग लगा लगी लगे लगाओ लगाया लगवाओ लगवाना लगवाया बना बनाओ बनाना बनाया बनवाओ बनवाना बनवाया
    मानो समझ समझो समझे सोचो रुकिए रुकिये छोड़ो पूछो पूछा भेजो भेजना भेजा भेजिए बैठो बैठिए बैठिये
    डालो दिखाओ मंगवाओ मंगवाना चाहते चाहता सकता सकते तैयार शुरू बंद खत्म जाइए जाइये छोड़िए
    छोड़िये चलेगा चलेंगे देखेंगे मिलेगा लगेगा दूंगा लूंगा आऊंगा करूंगा पियो पिलाओ पीजिए खाया
    सुनना
    हाँ हाँजी अरे ओह ओके हेलो हैलो हाय नमस्ते नमस्कार प्रणाम वाह शाबाश धन्यवाद शुक्रिया थैंक
    थैंक्स थैंक्यू गुड मॉर्निंग इवनिंग माफ हिंद यार श्री श्रीमान श्रीमती मिस्टर अजी वेलकम डन
    पक्का दिवाली होली ईयर रात्रि वालेकुम घणी
    ग्राहक कस्टमर पार्टी लोग मजदूर मजदूरी डील सौदा ऑर्डर आर्डर नोट बिल हिसाब पैसा पैसे दाम
    पेमेंट बकाया सामान माल मीटिंग मैसेज कॉल टाइम साल पता नंबर साइट गली रोड सेक्टर कॉलोनी फ्लैट
    मंजिल कमरा कमरे छत दीवार गेट फर्श गोदाम स्कूल मंदिर पुताई सफाई सीलिंग सोफा अलमारी मेज टेबल
    कुर्सी बेड पलंग गद्दा पर्दा परदा पर्दे शीशा कांच नल टंकी तार बोर्ड मीटर कैमरा ताला चाबी शटर
    रेलिंग सीढ़ी लोहा लकड़ी ईंट रेत मार्बल पत्थर ग्रिल जाली बोरिंग हॉल आंगन पानी बिजली गाड़ी
    आदमी प्राइस लास्ट
""".split())
# These can stand in front of a surname ("डॉक्टर शर्मा जी"), but are no third word in front of a full
# name: titles, and "दिया", which is "gave" more often than Diya.
NOT_THIRD_NAMES = frozenset("""
    डॉ डॉक्टर पंडित मास्टर सेठ प्रोफेसर इंजीनियर वकील एडवोकेट मैनेजर ठेकेदार मिस्त्री बिल्डर मालिक
    पड़ोसी दोस्त दीदी बहन आंटी अंकल चाचा मामा भाभी प्रधान दिया dr doctor mr mister mrs ms miss
    engineer professor advocate manager builder master uncle aunty
""".split())
# First names that only sound like one of the words above: Meera like मेरा, Anna like आना.
NAMES_LIKE_WORDS = frozenset("""
    anna bano bari bhole diya gaya geet jahan jai jata leena meera rahi sat sattar sayyad zara
""".split())
_VERBS = """
    बोल कह चाह मांग पूछ सोच सुन समझ देख मान बता भेज रख रह मिल रुक चल उठ बैठ लौट भाग भूल बदल पहुंच
    छोड़ टाल लड़ झगड़ चिल्ला घबरा मुकर पलट थक दिखा बुला करवा बनवा लगवा हटवा दे ले ला कर आ जा हो
""".split()
# What is said about a client is no name either: "client बोलता है", "client khush hai".
ABOUT_CLIENT = ORDINARY_WORDS.union((verb + end for verb in _VERBS
                                     for end in ("", "ता", "ते", "ती", "ना", "ने", "के", "कर")), """
    माना माने मांगा मांगे सोचा समझा रुका रुके उठा बैठा बैठे लौटा भागा भूला पहुंचा पहुंचे बदला चाहा
    maangta maangte maangti samaj
    खुश नाराज परेशान राजी रेडी बिजी फ्री बीमार गुस्सा गुस्से टेंशन लेट मना सहमत संतुष्ट कन्फर्म एग्री
    कैंसिल चेंज कंजूस गरीब चालाक सीधा अकेला अकेले गायब सेम रोज कभी अक्सर आजकल काफी उतना जितना
    आधा फुल वही यही लगातार अचानक पे बजट डिमांड रिक्वेस्ट मर्जी झगड़ा बहस शिकायत कैश चेक मटेरियल
    लोकेशन एड्रेस साइड तरफ विजिट ऑनलाइन व्हाट्सएप गांव शहर स्टेशन उधार बहाना रसीद याद अलग कोटेशन
    इनवॉइस डेट बुकिंग फीडबैक रिव्यू कंप्लेंट कन्फ्यूज इंटरेस्टेड जीपे यूपीआई आयी शाम वीकेंड
    संडे मंडे ट्यूसडे वेडनेसडे थर्सडे फ्राइडे सैटरडे
    bohot bahot ekdum gaon humse humko
    said says told asked asks asking wants want wanted needs need needed will would has had have was
    can could may might agreed agrees agree confirmed confirm paid pays pay called calls call came
    comes went gave gives took takes approved approve rejected refused accepted happy angry upset
    busy ready late sick satisfied also just now then still not never only always again here there
    from for with who which side number address location home meeting visit budget price payment
    request demand approval cash cheque online message whatsapp material tension problem likes
    liked decided changed change cancelled cancel sent keeps got same full station receipt quotation
    estimate invoice date feedback review complaint confuse confused interested gpay upi weekend
    plate प्लेट
""".split())
# Names that sound like one of these words, or like a verb in the future: "client Negi".
CLIENT_NAMES = frozenset("""
    anna anne bari challa chhabi dan dhenge gada ghani lad lata lee magar mall mane mankar mann manna
    mega negi omega rahi rajji reddi regi saeed siddhi talla thakar thakkar vega vijeet vijit नेगी
    shri shree shriman mandir श्री श्रीमान श्रीमती मिस्टर स्कूल मंदिर
""".split())


def words(table: Iterable[str]) -> frozenset[str]:
    """Single-token entries of a keyword table."""
    return frozenset(w for w in table if " " not in w)


def phrases(table: Iterable[str]) -> list[tuple[str, ...]]:
    """All entries as token tuples, longest first (for greedy matching)."""
    return sorted((tuple(w.split()) for w in table), key=len, reverse=True)


@cache
def _by_first_word(table: tuple[str, ...]) -> dict[str, list[tuple[str, ...]]]:
    """A table's phrases under their first word, longest first. Built once per table."""
    index: dict[str, list[tuple[str, ...]]] = {}
    for ph in phrases(table):
        index.setdefault(ph[0], []).append(ph)
    return index


def phrase_at(tokens: Sequence[str], i: int, table: Iterable[str]) -> Optional[tuple[str, ...]]:
    """Return the longest phrase of `table` that starts at tokens[i], else None."""
    if i >= len(tokens):
        return None
    for ph in _by_first_word(tuple(table)).get(tokens[i], ()):
        if tuple(tokens[i:i + len(ph)]) == ph:
            return ph
    return None


def contains_phrase(tokens: Sequence[str], table: Iterable[str]) -> Optional[str]:
    """Return the first phrase of `table` found anywhere in `tokens`, else None."""
    first_words = _by_first_word(tuple(table))
    for i, tok in enumerate(tokens):
        ph = phrase_at(tokens, i, table) if tok in first_words else None
        if ph:
            return " ".join(ph)
    return None


def gloss(item: str) -> dict[str, str]:
    """Bilingual label for an item: glossed word by word where known, else as spoken."""
    toks = item.split()
    hi_parts = []
    known = False
    for t in toks:
        g = ITEM_GLOSS.get(t.lower())
        if g:
            known = True
            hi_parts.append(g["hi"])
        else:
            hi_parts.append({"ki": "की", "ka": "का", "ke": "के"}.get(t.lower(), t))
    return {"en": item, "hi": " ".join(hi_parts) if known else item}


TOTAL_WORDS = words(TOTAL_KW)
ADVANCE_WORDS = words(ADVANCE_KW)
ADD_WORDS = words(ADD_KW)
REMOVE_WORDS = words(REMOVE_KW)
CORRECTION_WORDS = words(CORRECTION_KW)
DISCOUNT_WORDS = words(DISCOUNT_KW)
EXTRA_WORDS = words(EXTRA_KW)
SETTER_WORDS = words(SETTER_KW)
DEADLINE_WORDS = words(DEADLINE_KW)
HONORIFIC_WORDS = words(HONORIFICS)
TRADE_NOUN_SET = frozenset(TRADE_NOUNS)
REPAIR_VERB_SET = frozenset(REPAIR_VERBS)
# Surnames that are number words too: "Ramesh Das ji", but "das hazar".
NAMES_LIKE_NUMBERS = frozenset("das panda sattar bais satra chauvan".split())
# Behind these a number belongs to an address: "flat number das ke ghar".
ADDRESS_WORDS = frozenset("number nambar sector block flat plot gali ward room".split())
# All that may stand around a name that only corrects the open deal: "nahi, iska client Anil hai".
AROUND_A_NAME = CORRECTION_WORDS | frozenset("""
    <client> , client naam ka ke ki hai hain ho hona hoga chahiye tha to kar karo kardo karna do rakho
    rakh likho likh likhna badal badlo change is iska ye yeh ab deal haan arre are yaar please sahi
    asli poora pura इस इसका यह ये होना करना लिखो लिख लिखना लिखिए बदल बदलो डील दीजिए कीजिए हाँ हां
    अरे यार प्लीज तो असली
""".split())
UPPERCASE_SET = frozenset(UPPERCASE_WORDS)
NAME_CONTEXT_SET = frozenset(NAME_CONTEXT_NOUNS)

# Tokens that end an item phrase when extending left from its head noun.
ITEM_STOP = (
    TOTAL_WORDS | ADVANCE_WORDS | ADD_WORDS | REMOVE_WORDS | CORRECTION_WORDS
    | DISCOUNT_WORDS | EXTRA_WORDS | SETTER_WORDS | words(REVISION_KW) | words(UNDO_KW)
    | frozenset({
        "aur", "and", "plus", "+", ",", "bhi", "hai", "hain", "ho", "hoga", "karni", "karna",
        "karo", "kar", "do", "dena", "de", "chahiye", "ab", "par", "lekin", "pehle", "bola",
        "kaha", "tha", "thi", "sirf", "bas", "mujhe", "humein", "hume", "ko", "se", "saath",
        "mein", "me", "tak", "deadline", "kaam", "client", "naam", "uska", "iska", "wala",
        "wali", "wale", "rupaye", "rs", "₹", "<client>", "<date>", "baat", "hui", "koi",
        "the", "is", "ye", "yeh", "woh", "sab", "list", "kaam:",
    })
)
