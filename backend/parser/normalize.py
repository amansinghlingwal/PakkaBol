"""Devanagari -> Roman lexicon, filler stripping, tokenizer.

Web Speech `hi-IN` returns Devanagari, typed input is usually Roman Hinglish.
Everything downstream works on lowercase Roman canonical tokens, so this
module maps known Devanagari words to their Roman form. Unknown Devanagari
tokens are left as they are (they simply will not match any keyword).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional, Sequence

from . import lexicon, numbers

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")
# "पम्प" is another spelling of "पंप", and "पेन्टिंग" of "पेंटिंग".
_NASAL = re.compile("[ङञणन]्(?=[क-घच-झट-ढत-धस])|म्(?=[प-भ])")


def fold_devanagari(token: str) -> str:
    """Fold spelling variants: drop nukta, chandrabindu and nasal consonants -> anusvara, NFC."""
    decomposed = unicodedata.normalize("NFD", token)
    folded = decomposed.replace("़", "").replace("ँ", "ं")
    return unicodedata.normalize("NFC", _NASAL.sub("ं", folded))


_RAW_LEXICON: dict[str, str] = {
    # negation, time, dates
    "नहीं": "nahi", "नही": "nahi", "ना": "na", "कल": "kal", "आज": "aaj", "परसों": "parso",
    "परसो": "parso", "नरसों": "narso", "शाम": "sham", "सुबह": "subah", "दोपहर": "dopahar",
    "रात": "raat", "अगले": "agle", "अगला": "agla", "अगली": "agli", "हफ्ते": "hafte",
    "हफ़्ते": "hafte", "हफ्ता": "hafta", "दिन": "din", "तक": "tak", "बाद": "baad",
    "तारीख": "tareekh", "तारीख़": "tareekh", "महीने": "mahine", "महीना": "mahina",
    "सोमवार": "somwar", "मंगलवार": "mangalwar", "बुधवार": "budhwar", "गुरुवार": "guruwar",
    "बृहस्पतिवार": "brihaspatiwar", "शुक्रवार": "shukrawar", "शनिवार": "shaniwar",
    "रविवार": "raviwar", "इतवार": "itwar", "दिसंबर": "december", "जनवरी": "january",
    "नवंबर": "november",
    # money and amounts
    "हज़ार": "hazar", "हजार": "hazar", "लाख": "lakh", "करोड़": "crore", "करोड": "crore",
    "सौ": "sau", "रुपये": "rupaye", "रुपए": "rupaye", "रुपया": "rupaye", "रु": "rs",
    "सवा": "sawa", "डेढ़": "dedh", "डेढ": "dedh", "ढाई": "dhai", "साढ़े": "sadhe",
    "साढे": "sadhe", "पौने": "paune",
    # slot keywords
    "टोटल": "total", "कुल": "kul", "फाइनल": "final", "फ़ाइनल": "final", "रेट": "rate",
    "होगा": "hoga", "एडवांस": "advance", "एडवान्स": "advance", "अग्रिम": "agrim",
    "बयाना": "bayana", "पेशगी": "peshgi", "डेडलाइन": "deadline", "डिस्काउंट": "discount",
    "कम": "kam", "घटा": "ghata", "छूट": "chhoot", "बढ़ा": "badha", "ज़्यादा": "zyada",
    "ऊपर": "upar", "एक्स्ट्रा": "extra",
    # connectors and verbs
    "और": "aur", "भी": "bhi", "हटा": "hata", "हटाओ": "hatao", "निकाल": "nikal",
    "निकालो": "nikalo", "दो": "do", "दे": "de", "देना": "dena", "कर": "kar", "करो": "karo",
    "करना": "karna", "करनी": "karni", "रखो": "rakho", "चाहिए": "chahiye", "मत": "mat",
    "जोड़ो": "jodo", "जोड़ना": "jodna", "जोड़": "jod", "ऐड": "add", "नया": "naya",
    "है": "hai", "हैं": "hain", "हो": "ho", "जाएगा": "jayega", "था": "tha", "थी": "thi",
    "बोला": "bola", "कहा": "kaha", "पहले": "pehle", "अब": "ab", "पर": "par",
    "लेकिन": "lekin", "गलत": "galat", "ग़लत": "galat", "रुको": "ruko", "मतलब": "matlab",
    "सॉरी": "sorry",
    "वापस": "wapas", "पिछला": "pichla", "जैसा": "jaisa", "में": "mein", "से": "se",
    "के": "ke", "का": "ka", "की": "ki", "को": "ko", "वाला": "wala", "कोई": "koi",
    "नाम": "naam", "क्लाइंट": "client", "बात": "baat", "हुई": "hui", "सिर्फ": "sirf",
    # honorifics and fillers
    "जी": "ji", "भाई": "bhai", "भैया": "bhaiya", "साहब": "sahab", "सर": "sir",
    "मैडम": "madam", "अच्छा": "acha", "ठीक": "theek",
    # context nouns and items
    "घर": "ghar", "दुकान": "dukaan", "ऑफिस": "office", "काम": "kaam", "शादी": "shaadi",
    "पूरे": "poore", "पूरा": "poora", "वायरिंग": "wiring", "पंखा": "pankha",
    "पंखे": "pankha", "फैन": "fan", "फिटिंग": "fitting", "लाइट": "light", "स्विच": "switch",
    "बालकनी": "balcony", "टाइल": "tile", "प्लंबिंग": "plumbing", "पाइप": "pipe",
    "पेंटिंग": "painting", "पेंट": "paint", "पॉलिश": "polish", "सिलाई": "silai",
    "ब्लाउज़": "blouse", "कुर्ता": "kurta", "खानपान": "catering", "कैटरिंग": "catering",
    "सजावट": "decoration", "डेकोरेशन": "decoration", "टेंट": "tent", "मेहंदी": "mehndi",
    "लोगो": "logo", "डिज़ाइन": "design", "वेबसाइट": "website", "वीडियो": "video",
    "एडिटिंग": "editing", "रसोई": "kitchen", "किचन": "kitchen", "बाथरूम": "bathroom",
    "मरम्मत": "repair", "रिपेयर": "repair", "सीमेंट": "cement", "प्लास्टर": "plaster",
    "दरवाज़ा": "darwaza", "खिड़की": "khidki", "गीज़र": "geyser", "इन्वर्टर": "inverter",
    "अंडू": "undo", "अनडू": "undo", "रीडू": "redo",
    # devices, repair verbs and common speech-to-text forms
    "टीवी": "tv", "टी.वी.": "tv", "लैपटॉप": "laptop", "लैपटाप": "laptop", "कंप्यूटर": "computer",
    "कम्प्यूटर": "computer", "मोबाइल": "mobile", "फोन": "phone", "फ़ोन": "phone", "फ्रिज": "fridge",
    "कूलर": "cooler", "वॉशिंग": "washing", "मशीन": "machine", "प्रिंटर": "printer", "मोटर": "motor",
    "बल्ब": "bulb", "लाइटें": "lights", "लाइट्स": "lights", "सही": "sahi", "रिपेयर": "repair",
    "सर्विसिंग": "servicing", "लगाना": "lagana", "लगानी": "lagana", "कहना": "kahana",
}

# Roman spellings that speech-to-text produces for common words ("laiten" for लाइटें).
ROMAN_ALIASES: dict[str, str] = {
    "laiten": "lights", "laitein": "lights", "laite": "lights", "laits": "lights",
    "lightein": "lights", "lighten": "lights", "t.v.": "tv", "t.v": "tv", "teevee": "tv",
    "lapptop": "laptop", "leptop": "laptop", "mobail": "mobile", "freeze": "fridge",
    "lagaana": "lagana", "lagwaana": "lagwana",
}

# Roman spelling for every Devanagari number word (first Hindi spelling in NUM_WORDS).
_ROMAN_FOR_VALUE: dict[int, str] = {}
for _word, _val in numbers.NUM_WORDS.items():
    _ROMAN_FOR_VALUE.setdefault(_val, _word)

DEVANAGARI_LEXICON: dict[str, str] = {
    **{fold_devanagari(k): _ROMAN_FOR_VALUE[v] for k, v in numbers.DEVANAGARI_NUM_WORDS.items()
       if v in _ROMAN_FOR_VALUE},
    **{fold_devanagari(k): v for k, v in _RAW_LEXICON.items()},
}

FILLER_WORDS = lexicon.words(lexicon.FILLERS)
FILLER_PHRASES = [p for p in lexicon.phrases(lexicon.FILLERS) if len(p) > 1]


@dataclass
class Token:
    """One token: canonical Roman `text`, original `surface`, offsets into the cleaned text."""

    text: str
    surface: str
    start: int
    end: int


def is_devanagari(text: str) -> bool:
    """True if the string contains any Devanagari character."""
    return bool(_DEVANAGARI_RE.search(text))


def devanagari_to_roman(token: str) -> str:
    """Map a Devanagari token to its Roman canonical form, or return it unchanged."""
    if not is_devanagari(token):
        return token
    return DEVANAGARI_LEXICON.get(fold_devanagari(token), token)


def clean_text(text: str) -> str:
    """Step 1 (case preserved): NFC, Devanagari digits, punctuation to commas, collapse spaces."""
    text = unicodedata.normalize("NFC", text).translate(_DEVANAGARI_DIGITS)
    text = re.sub(r"(?i)\b(rs)\.\s*", r"\1 ", text)          # "Rs. 500" keeps its marker
    # "client: Anil", "naam - Anil": the colon belongs to the label.
    text = re.sub(r"(?i)\b(client|name|naam|क्लाइंट|नेम|नाम)\s*[:—–-]\s*", r"\1 ", text)
    text = text.replace("/-", " ")
    text = re.sub(r"[—–:;!?।॥…]", ",", text)
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", ",", text)          # sentence dots, keep 1.5
    text = re.sub(r"\s-\s", " , ", text)
    text = re.sub(r"\s*(?:(?<!\d),|,(?!\d))(?:\s*(?:(?<!\d),|,(?!\d)))*\s*", ", ", text)
    return re.sub(r"\s+", " ", text).strip(" ,")


def normalize_text(text: str) -> str:
    """Return the canonical lowercase Roman form of an utterance (joined tokens)."""
    return " ".join(t.text for t in tokenize(text))


_TOKEN_RE = re.compile(
    r"₹"
    r"|\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?"
    r"|\d+(?:\.\d+)?"
    r"|[,+]"
    r"|[^\s\d₹,.+;:!?/()\[\]\"'।॥—–]+"
)


def tokenize(text: str) -> list[Token]:
    """Step 4: tokens with offsets; commas and '+' are kept as separator tokens.

    Each token's `text` is lowercase and Devanagari-mapped; `surface` keeps the
    original spelling (used to display client names as spoken).
    """
    cleaned = clean_text(text)
    tokens: list[Token] = []
    for m in _TOKEN_RE.finditer(cleaned):
        surface = m.group(0)
        canon = devanagari_to_roman(surface.lower())
        canon = ROMAN_ALIASES.get(canon, canon)
        tokens.append(Token(text=canon, surface=surface,
                            start=m.start(), end=m.end()))
    return tokens


def strip_fillers(tokens: Sequence[Token], keep: Optional[set[int]] = None) -> list[Token]:
    """Step 3: drop filler words and honorifics (except indices in `keep`).

    `matlab` is not a filler: it is kept as a correction marker.
    """
    keep = keep or set()
    texts = [t.text for t in tokens]
    out: list[Token] = []
    i = 0
    while i < len(tokens):
        if i not in keep:
            ph = next((p for p in FILLER_PHRASES if tuple(texts[i:i + len(p)]) == p), None)
            if ph:
                i += len(ph)
                continue
            if texts[i] in FILLER_WORDS:
                i += 1
                continue
        out.append(tokens[i])
        i += 1
    return out
