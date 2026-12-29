"""Hindi/English number words + INR amounts.

Parses spoken Indian money expressions ("pandra hazar", "sadhe teen hazar",
"1,50,000", "Rs. 15,000/-", "पंद्रह हज़ार") with a left-to-right
accumulator, and decides whether a number span is money or a quantity.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Optional, Sequence

# The largest amount one text can name. Anything above is a phone number or a mishearing.
MAX_AMOUNT = 99_99_99_999

# ---------------------------------------------------------------------------
# Word tables
# ---------------------------------------------------------------------------

# Roman Hindi spellings, at least two per value (English is added below).
_HINDI_ROMAN: dict[int, tuple[str, ...]] = {
    0: ("shunya", "sunya"), 1: ("ek", "ekk"), 2: ("do", "dho"),
    3: ("teen", "tin"), 4: ("char", "chaar"), 5: ("paanch", "panch", "pach"),
    6: ("chhe", "chhah", "chheh", "chah"), 7: ("saat", "sat"),
    8: ("aath", "ath"), 9: ("nau", "nao"), 10: ("das", "dus"),
    11: ("gyarah", "gyara", "igyarah"), 12: ("barah", "bara"),
    13: ("terah", "tera"), 14: ("chaudah", "chauda"),
    15: ("pandrah", "pandra", "pandhra", "pandara", "panda"), 16: ("solah", "sola"),
    17: ("satrah", "satra"), 18: ("atharah", "athara", "attharah", "atthara"),
    19: ("unnis", "unees", "unnees"), 20: ("bees", "bis"),
    21: ("ikkis", "ikkees"), 22: ("baais", "bais", "baees"),
    23: ("teis", "teyees"), 24: ("chaubis", "chaubees"),
    25: ("pachis", "pacchis", "pachees", "pacchees"),
    26: ("chhabbis", "chhabees"), 27: ("sattais", "sattaees"),
    28: ("athais", "atthais", "atthaees"), 29: ("untees", "untis"),
    30: ("tees", "tis"), 31: ("iktees", "ikattis", "iktis"),
    32: ("battees", "battis"), 33: ("taintees", "taintis"),
    34: ("chautees", "chauntis", "chautis"), 35: ("paintees", "paintis"),
    36: ("chhattees", "chhattis"), 37: ("saintees", "saintis"),
    38: ("artees", "adtis", "adtees"), 39: ("untalis", "untaalis"),
    40: ("chalis", "chaalis", "chalees"), 41: ("iktalis", "iktaalis"),
    42: ("bayalis", "bayaalis"), 43: ("taintalis", "taintaalis"),
    44: ("chavalis", "chauwalis", "chawalis"), 45: ("paintalis", "paintaalis"),
    46: ("chhiyalis", "chhiyaalis"), 47: ("saintalis", "saintaalis"),
    48: ("artalis", "adtaalis", "adtalis"), 49: ("unchas", "unchaas"),
    50: ("pachas", "pachaas", "pachaas"), 51: ("ikyavan", "ikyaavan"),
    52: ("bavan", "baavan"), 53: ("tirpan", "trepan"),
    54: ("chauvan", "chauwan"), 55: ("pachpan", "pachpann"),
    56: ("chhappan", "chhapan"), 57: ("sattavan", "sattaavan"),
    58: ("atthavan", "athaavan"), 59: ("unsath", "unsaath"),
    60: ("saath", "saanth"), 61: ("iksath", "iksaath"),
    62: ("basath", "baasath"), 63: ("tirsath", "tirsaath"),
    64: ("chaunsath", "chausath"), 65: ("painsath", "painsaath"),
    66: ("chhiyasath", "chhiyaasath"), 67: ("sadsath", "sarsath"),
    68: ("adsath", "arsath"), 69: ("unhattar", "unattar"),
    70: ("sattar", "sattarr"), 71: ("ikhattar", "ikattar"),
    72: ("bahattar", "bahattarr"), 73: ("tihattar", "tihattarr"),
    74: ("chauhattar", "chuhattar"), 75: ("pachattar", "pachhattar"),
    76: ("chhihattar", "chhiyattar"), 77: ("satattar", "sathattar"),
    78: ("athattar", "athhattar"), 79: ("unasi", "unaasi"),
    80: ("assi", "asi"), 81: ("ikyasi", "ikyaasi"),
    82: ("bayasi", "bayaasi"), 83: ("tirasi", "tiraasi"),
    84: ("chaurasi", "chauraasi"), 85: ("pachasi", "pachaasi"),
    86: ("chhiyasi", "chhiyaasi"), 87: ("sattasi", "sattaasi"),
    88: ("atthasi", "athaasi"), 89: ("navasi", "nawasi"),
    90: ("nabbe", "nabbey"), 91: ("ikyanve", "ikyaanve"),
    92: ("baanve", "banve"), 93: ("tiranve", "tiraanve"),
    94: ("chauranve", "chauraanve"), 95: ("pachanve", "pachaanve"),
    96: ("chhiyanve", "chhiyaanve"), 97: ("sattanve", "sattaanve"),
    98: ("atthanve", "athaanve"), 99: ("ninyanve", "ninaanve", "nanyanve"),
}

_EN_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven",
             "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen",
             "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
            "eighty", "ninety"]


def _english_spellings(n: int) -> list[str]:
    """Return single-token English spellings of n (0..99)."""
    if n < 20:
        return [_EN_UNITS[n]]
    tens, unit = divmod(n, 10)
    if unit == 0:
        return [_EN_TENS[tens]]
    return [f"{_EN_TENS[tens]}-{_EN_UNITS[unit]}", f"{_EN_TENS[tens]}{_EN_UNITS[unit]}"]


def _build_num_words() -> dict[str, int]:
    """Merge Hindi Roman and English spellings into one lookup table."""
    table: dict[str, int] = {}
    for value, words in _HINDI_ROMAN.items():
        for w in words:
            table[w] = value
        for w in _english_spellings(value):
            table[w] = value
    return table


NUM_WORDS: dict[str, int] = _build_num_words()

# Devanagari spellings 0..100. Keys are folded (see _fold_devanagari) at build time.
_DEVANAGARI_RAW: dict[int, tuple[str, ...]] = {
    0: ("शून्य",), 1: ("एक",), 2: ("दो",), 3: ("तीन",), 4: ("चार",),
    5: ("पाँच", "पांच"), 6: ("छह", "छः", "छे"), 7: ("सात",), 8: ("आठ",),
    9: ("नौ",), 10: ("दस",), 11: ("ग्यारह",), 12: ("बारह",), 13: ("तेरह",),
    14: ("चौदह",), 15: ("पंद्रह", "पन्द्रह"), 16: ("सोलह",), 17: ("सत्रह",),
    18: ("अठारह",), 19: ("उन्नीस",), 20: ("बीस",), 21: ("इक्कीस",),
    22: ("बाईस",), 23: ("तेईस",), 24: ("चौबीस",), 25: ("पच्चीस",),
    26: ("छब्बीस",), 27: ("सत्ताईस",), 28: ("अट्ठाईस",), 29: ("उनतीस",),
    30: ("तीस",), 31: ("इकतीस",), 32: ("बत्तीस",), 33: ("तैंतीस",),
    34: ("चौंतीस",), 35: ("पैंतीस",), 36: ("छत्तीस",), 37: ("सैंतीस",),
    38: ("अड़तीस",), 39: ("उनतालीस",), 40: ("चालीस",), 41: ("इकतालीस",),
    42: ("बयालीस",), 43: ("तैंतालीस",), 44: ("चवालीस", "चौवालीस"),
    45: ("पैंतालीस",), 46: ("छियालीस",), 47: ("सैंतालीस",), 48: ("अड़तालीस",),
    49: ("उनचास",), 50: ("पचास",), 51: ("इक्यावन",), 52: ("बावन",),
    53: ("तिरपन",), 54: ("चौवन",), 55: ("पचपन",), 56: ("छप्पन",),
    57: ("सत्तावन",), 58: ("अट्ठावन",), 59: ("उनसठ",), 60: ("साठ",),
    61: ("इकसठ",), 62: ("बासठ",), 63: ("तिरसठ",), 64: ("चौंसठ",),
    65: ("पैंसठ",), 66: ("छियासठ",), 67: ("सड़सठ",), 68: ("अड़सठ",),
    69: ("उनहत्तर",), 70: ("सत्तर",), 71: ("इकहत्तर",), 72: ("बहत्तर",),
    73: ("तिहत्तर",), 74: ("चौहत्तर",), 75: ("पचहत्तर",), 76: ("छिहत्तर",),
    77: ("सतहत्तर",), 78: ("अठहत्तर",), 79: ("उन्यासी", "उन्नासी"),
    80: ("अस्सी",), 81: ("इक्यासी",), 82: ("बयासी",), 83: ("तिरासी",),
    84: ("चौरासी",), 85: ("पचासी",), 86: ("छियासी",), 87: ("सत्तासी",),
    88: ("अट्ठासी",), 89: ("नवासी",), 90: ("नब्बे",), 91: ("इक्यानवे",),
    92: ("बानवे",), 93: ("तिरानवे",), 94: ("चौरानवे",), 95: ("पचानवे",),
    96: ("छियानवे",), 97: ("सत्तानवे",), 98: ("अट्ठानवे",), 99: ("निन्यानवे",),
    100: ("सौ",),
}

SCALES: dict[str, int] = {
    "sau": 100, "hundred": 100, "hundreds": 100,
    "hazar": 1000, "hazaar": 1000, "hajar": 1000, "hajaar": 1000,
    "hazzar": 1000, "thousand": 1000, "thousands": 1000, "k": 1000,
    "lakh": 100_000, "lac": 100_000, "lakhs": 100_000, "lacs": 100_000,
    "crore": 10_000_000, "crores": 10_000_000, "karod": 10_000_000,
    "karor": 10_000_000, "cr": 10_000_000,
    "सौ": 100, "हज़ार": 1000, "हजार": 1000, "लाख": 100_000, "करोड़": 10_000_000,
    "करोड": 10_000_000,
}

# Fraction words that bind to the following scale ("dedh hazar" = 1.5 x 1000).
FRACTIONS: dict[str, float] = {
    "dedh": 1.5, "derh": 1.5, "dhai": 2.5, "dhaai": 2.5,
    "adhai": 2.5, "adhaai": 2.5, "sawa": 1.25, "sava": 1.25,
    "डेढ़": 1.5, "डेढ": 1.5, "ढाई": 2.5, "सवा": 1.25,
}

# Modifiers that take the next number: sadhe N = N + 0.5, paune N = N - 0.25.
MODIFIERS: dict[str, float] = {
    "sadhe": 0.5, "saadhe": 0.5, "sade": 0.5, "saade": 0.5,
    "paune": -0.25, "pone": -0.25, "paone": -0.25,
    "साढ़े": 0.5, "साढे": 0.5, "पौने": -0.25,
}

CURRENCY: frozenset[str] = frozenset({
    "₹", "rs", "rs.", "inr", "rupaye", "rupaiye", "rupay", "rupaya", "rupee",
    "rupees", "rupiya", "rupiye", "-", "रुपये", "रुपए", "रुपया", "रु",
})

# "do" after one of these is the verb "to do/give", not the number 2.
_VERBS_BEFORE_DO = frozenset({
    "kar", "hata", "nikal", "chhod", "chod", "de", "bata", "rakh", "badha",
    "ghata", "bhej", "jod", "laga", "karwa", "likh", "bol", "dikha", "kam",
})
# "saath mein" means "along with", not sixty.
_WORDS_AFTER_SAATH = frozenset({"mein", "me", "mai", "main", "hi"})

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _fold_devanagari(token: str) -> str:
    """Fold spelling variants: decompose, drop nukta, chandrabindu -> anusvara."""
    decomposed = unicodedata.normalize("NFD", token)
    folded = decomposed.replace("़", "").replace("ँ", "ं")
    return unicodedata.normalize("NFC", folded)


DEVANAGARI_NUM_WORDS: dict[str, int] = {
    _fold_devanagari(w): v for v, words in _DEVANAGARI_RAW.items() for w in words
}
_FOLDED_SCALES = {_fold_devanagari(k): v for k, v in SCALES.items()}
_FOLDED_FRACTIONS = {_fold_devanagari(k): v for k, v in FRACTIONS.items()}
_FOLDED_MODIFIERS = {_fold_devanagari(k): v for k, v in MODIFIERS.items()}
_FOLDED_CURRENCY = frozenset(_fold_devanagari(c) for c in CURRENCY)

# ---------------------------------------------------------------------------
# Tokenizer
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(
    r"₹"
    r"|\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?"   # comma-grouped (Indian or Western)
    r"|\d+(?:\.\d+)?"                           # plain digits / decimals
    r"|[^\s\d₹,.;:!?/()\[\]\"'।॥—–]+"            # words (incl. Devanagari, hyphens)
)
_DIGIT_RE = re.compile(r"^\d[\d,]*(?:\.\d+)?$")


def tokenize(text: str) -> list[str]:
    """Split text into lowercase tokens, keeping digit groups like '1,50,000' whole.

    Devanagari digits are converted to ASCII first.
    """
    text = unicodedata.normalize("NFC", text).translate(_DEVANAGARI_DIGITS).lower()
    return _TOKEN_RE.findall(text)


def is_digit_token(token: str) -> bool:
    """True if the token is a numeral such as '15000', '15,000' or '1.5'."""
    return bool(_DIGIT_RE.match(token))


def word_value(token: str) -> Optional[int]:
    """Return the integer value of a single number word (Roman or Devanagari), else None.

    Scale words (सौ, hazar, ...) return None here; they are handled as scales.
    """
    if token in NUM_WORDS:
        return NUM_WORDS[token]
    folded = _fold_devanagari(token)
    if folded in _FOLDED_SCALES:
        return None
    return DEVANAGARI_NUM_WORDS.get(folded)


def _scale(token: str) -> Optional[int]:
    return SCALES.get(token) or _FOLDED_SCALES.get(_fold_devanagari(token))


def _fraction(token: str) -> Optional[float]:
    return FRACTIONS.get(token) or _FOLDED_FRACTIONS.get(_fold_devanagari(token))


def _modifier(token: str) -> Optional[float]:
    if token in MODIFIERS:
        return MODIFIERS[token]
    return _FOLDED_MODIFIERS.get(_fold_devanagari(token))


def is_currency(token: str) -> bool:
    """True if the token is a rupee marker (₹, rs, rupaye, रुपये, ...)."""
    return token in CURRENCY or _fold_devanagari(token) in _FOLDED_CURRENCY


def round_half_up(value: float) -> int:
    """Round to whole rupees, halves going up (I2)."""
    return int(Decimal(str(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


# ---------------------------------------------------------------------------
# Span parsing
# ---------------------------------------------------------------------------

@dataclass
class AmountSpan:
    """A number found in a token list. `end` is exclusive.

    `value` stops at MAX_AMOUNT + 1, however long the number is.
    """

    start: int
    end: int
    value: int
    has_currency: bool = False
    has_scale: bool = False
    has_grouping: bool = False
    max_digits: int = 0

    @property
    def is_marked_money(self) -> bool:
        """True if the span itself carries a money marker (no context needed)."""
        return self.has_currency or self.has_scale or self.has_grouping or self.max_digits >= 3


def _is_ambiguous_word(tokens: Sequence[str], i: int) -> bool:
    """Detect number words that are really verbs/conjunctions in context."""
    tok = tokens[i]
    if tok == "do" and i > 0 and tokens[i - 1] in _VERBS_BEFORE_DO:
        return True
    if tok == "saath" and i + 1 < len(tokens) and tokens[i + 1] in _WORDS_AFTER_SAATH:
        return True
    return False


def _after_currency(tokens: Sequence[str], i: int) -> int:
    """Index of the first token from i on that is not a rupee marker in front of a number."""
    while i < len(tokens) and is_currency(tokens[i]) and tokens[i] != "-":
        i += 1
    return i


def parse_span(tokens: Sequence[str], start: int) -> Optional[AmountSpan]:
    """Parse one number expression beginning at tokens[start].

    Left-to-right accumulator: number words add to `current`, `sau` multiplies
    `current` by 100, larger scales fold `current x scale` into `total`.
    Fraction words contribute their value to `current`; sadhe/paune adjust the
    next number. Parsing stops at the first non-numeric token.
    """
    n = len(tokens)
    i = _after_currency(tokens, start)
    has_currency = i > start

    total = 0.0
    current = 0.0
    last: Optional[str] = None        # 'num', 'digit', 'frac', 'mod', 'scale'
    last_word_val: Optional[int] = None
    pending_mod = 0.0
    has_scale = has_grouping = False
    max_digits = 0
    end = None

    while i < n:
        tok = tokens[i]
        if is_digit_token(tok):
            if last in ("num", "digit", "frac"):
                break
            raw = tok.replace(",", "")
            has_grouping = has_grouping or "," in tok
            max_digits = max(max_digits, len(raw.split(".")[0]))
            current += float(raw) + pending_mod
            pending_mod = 0.0
            last, last_word_val = "digit", None
        elif _fraction(tok) is not None:
            if last in ("num", "digit", "frac", "mod"):
                break
            current += _fraction(tok)
            last = "frac"
        elif _modifier(tok) is not None:
            if last in ("num", "digit", "frac", "mod"):
                break
            pending_mod = _modifier(tok)
            last = "mod"
            i += 1
            continue  # a modifier alone is not a valid end point
        elif word_value(tok) is not None and not _is_ambiguous_word(tokens, i):
            val = word_value(tok)
            english_compound = (
                last == "num" and last_word_val is not None
                and last_word_val % 10 == 0 and 20 <= last_word_val <= 90 and val < 10
            )
            if last in ("num", "digit", "frac") and not english_compound:
                break
            current += val + pending_mod
            pending_mod = 0.0
            last, last_word_val = "num", val
        elif _scale(tok) is not None:
            scale = _scale(tok)
            if last in (None, "mod") or (last == "scale" and current == 0):
                break
            if scale == 100:
                current = (current or 1) * 100
            else:
                total += (current or 1) * scale
                current = 0.0
            has_scale = True
            last, last_word_val = "scale", None
        else:
            break
        i += 1
        end = i

    if end is None:
        return None
    while end < n and is_currency(tokens[end]):
        has_currency = True
        end += 1
    value = round_half_up(min(total + current, MAX_AMOUNT + 1))
    return AmountSpan(start=start, end=end, value=value,
                      has_currency=has_currency, has_scale=has_scale,
                      has_grouping=has_grouping, max_digits=max_digits)


def _can_start(tokens: Sequence[str], i: int) -> bool:
    tok = tokens[i]
    if is_digit_token(tok) or _fraction(tok) is not None or _modifier(tok) is not None:
        return True
    if tok != "-" and is_currency(tok):
        return True
    return word_value(tok) is not None and not _is_ambiguous_word(tokens, i)


def find_amounts(tokens: Sequence[str]) -> list[AmountSpan]:
    """Return every number span in the token list, left to right, non-overlapping."""
    spans: list[AmountSpan] = []
    i = 0
    while i < len(tokens):
        span = parse_span(tokens, i) if _can_start(tokens, i) else None
        if span is not None:
            spans.append(span)
            i = span.end
        else:
            # Without a number behind it, the rest of a run of rupee markers has none either.
            i = max(i + 1, _after_currency(tokens, i))
    return spans


def is_money(span: AmountSpan, tokens: Sequence[str],
             keywords: Iterable[str] = (), window: int = 3) -> bool:
    """Decide money vs quantity.

    Money if the span has ₹/rs/rupaye, a scale word, comma grouping, 3+ digits,
    or one of `keywords` (slot keywords such as 'total', 'advance') lies within
    ±`window` tokens. Otherwise a bare number below 100 is a quantity ('3 fan').
    """
    if span.is_marked_money:
        return True
    kw = set(keywords)
    if not kw:
        return False
    before = tokens[max(0, span.start - window):span.start]
    after = tokens[span.end:span.end + window]
    return any(t in kw for t in (*before, *after))


def parse_amount(text: str) -> Optional[int]:
    """Parse the first number expression in `text` and return it in whole rupees."""
    spans = find_amounts(tokenize(text))
    return spans[0].value if spans else None


# Public read-only views of the spelling tables (used by render.py for readback).
HINDI_ROMAN_SPELLINGS: dict[int, tuple[str, ...]] = _HINDI_ROMAN
DEVANAGARI_SPELLINGS: dict[int, tuple[str, ...]] = _DEVANAGARI_RAW
