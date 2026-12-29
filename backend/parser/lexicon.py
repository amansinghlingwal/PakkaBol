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
]
# Words that are often said right before a name and that the Devanagari lexicon doesn't map, so
# "हमारे रमेश जी" is not taken for a first name and a surname.
NOT_FIRST_NAMES = frozenset("""
    मेरा मेरी मेरे हमारा हमारी हमारे अपना अपनी अपने उसका उसकी उसके इसका इसकी इसके उनका उनकी उनके
    इनका इनकी इनके आपका आपकी आपके मैं मैंने हम हमने मुझे हमें तुम आप यह ये वह वो इस उस उन इन सब
    सभी नए नये नई पुराने पुरानी दूसरे दूसरी वाले वाली हाँ हां अरे यार सुनो सुनिए देखो देखिए लिखो
    लिखिए लिख लो बोलो बताओ चलो हेलो हैलो नमस्ते तो कि फिर अभी बाकी यहाँ यहां वहाँ वहां साथ लिए
    गया गई गए हूँ हूं रहा रहे रही श्री श्रीमान श्रीमती मिस्टर ग्राहक कस्टमर पार्टी डील सौदा
    ऑर्डर आर्डर नोट ओके उन्होंने क्योंकि इसलिए मगर या अगर जब बस सामने जल्दी प्लीज छत दीवार गेट
    पुताई सफाई सीलिंग करवाना लगवाना बनवाना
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
