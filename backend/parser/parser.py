"""Slot extraction, intent detection, patch grammar.

Pipeline (SPEC 5.6): normalise -> undo/redo exit -> client name -> dates and
amounts (with slot assignment and in-utterance self-correction) -> work items
-> patch ops -> intent (SPEC 5.7). Every rule that fires appends a short
string to `trace`, which the UI shows in the "Kaise samjha?" panel.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Iterable, Optional, Sequence, Union

from . import dates, numbers, phonetic
from . import lexicon as lx
from .normalize import (
    FILLER_WORDS, Token, fold_devanagari, is_devanagari, strip_fillers, tokenize,
)

CLIENT_PH = "<client>"
DATE_PH = "<date>"
MONEY_CONTEXT = lx.TOTAL_WORDS | lx.ADVANCE_WORDS | lx.DISCOUNT_WORDS | lx.EXTRA_WORDS
POSSESSIVES = frozenset(lx.NAME_POSSESSIVES)
_HERE = frozenset({"यहाँ", "यहां", "yahan", "yahaan"})           # "at Ramesh's" in "रमेश के यहाँ"
WEAK_CONTEXT = frozenset({"kaam", "order", "function", "party"}) | _HERE
SLOT_WINDOW = 3
DATE_WINDOW = 4
MAX_ITEMS = 50                 # in one deal, more than a real one has
# Every item of a text is compared with every item of the deal: 20 at a time for a full deal.
MAX_COMPARISONS = 20 * MAX_ITEMS


class TooManyItems(ValueError):
    """The text names more items than one deal, or one request, can take."""


@dataclass
class ParseResult:
    """Output of `parse_utterance`."""

    intent: str = "no_change"
    slots: dict[str, Any] = field(default_factory=dict)
    patch_ops: list[dict[str, Any]] = field(default_factory=list)
    item_ops: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Plain-dict form for JSON responses."""
        return asdict(self)


@dataclass
class _Money:
    start: int
    end: int
    value: int
    chunk: int = -1
    slot: Optional[str] = None
    item: Optional[_Item] = None       # the item it is the price of


@dataclass
class _Chunk:
    start: int
    end: int
    clause: int
    next_sep: Optional[str]


@dataclass
class _Item:
    start: int
    end: int
    chunk: int
    text: str
    trigger: Optional[str] = None      # 'add', 'remove' or None
    trigger_word: str = ""
    existing: Optional[str] = None     # matched active item, if any
    amount: Optional[int] = None
    chunks: set[int] = field(default_factory=set)   # this chunk + trailing head-less chunks


def _empty_slots() -> dict[str, Any]:
    return {
        "client_name": None, "client_source": None, "client_pattern": None,
        "client_match": None, "client_score": None,
        "current_total": None, "previous_total": None, "advance_due": None,
        "advance_due_by": None, "deadline": None, "total_adjust": 0,
        "implied_baseline": False,
    }


# ---------------------------------------------------------------------------
# Step 1: undo / redo early exit
# ---------------------------------------------------------------------------

def _undo_redo(words: Sequence[str]) -> Optional[tuple[str, str]]:
    """Return ('undo'|'redo', phrase) if the utterance starts with (or is) an undo/redo command."""
    if not words:
        return None
    for kind, table in (("redo", lx.REDO_KW), ("undo", lx.UNDO_KW)):
        ph = lx.phrase_at(words, 0, table)
        if ph:
            return kind, " ".join(ph)
    if len(words) <= 4:
        for kind in ("redo", "undo"):
            if kind in words:
                return kind, kind
    return None


# ---------------------------------------------------------------------------
# Step 2: client name
# ---------------------------------------------------------------------------

_NOT_NAMES = (
    frozenset(lx.NAME_BLOCKLIST) | lx.ITEM_STOP | lx.words(lx.FILLERS) | lx.words(lx.REPAIR_VERBS) | lx.TRADE_NOUN_SET | lx.HONORIFIC_WORDS
    | frozenset(lx.ITEM_GLOSS) | frozenset(dates.DAY_WORDS) | frozenset(dates.WEEKDAYS)
    | frozenset(dates.MONTHS) | lx.NAME_CONTEXT_SET | POSSESSIVES
)


def _form(tok: str) -> str:
    """How a word is looked up in the lists below: as spelled in Devanagari, by sound in Roman."""
    return fold_devanagari(tok) if is_devanagari(tok) else phonetic.romanize(tok)


def _forms(table: Iterable[str]) -> frozenset[str]:
    names = {phonetic.romanize(w) for w in lx.NAMES_LIKE_WORDS}
    return frozenset(map(_form, table)) | {phonetic.romanize(w) for w in table} - names


# Ways to type one sound. "bh" and "b" are two sounds: the surname Bagga is not भागा.
_SAME_SOUND = {"eh": "ah", "ee": "i", "oo": "u", "z": "j", "w": "v"}
_SAME_SOUND_RE = re.compile("|".join(_SAME_SOUND))


def _sound(tok: str) -> str:
    """How a word of Hindi sounds that somebody typed: "pooch" like पूछ, "kehta" like कहता."""
    word = phonetic.spell_in_roman(tok) if is_devanagari(tok) else tok
    return phonetic.collapse_repeats(_SAME_SOUND_RE.sub(lambda m: _SAME_SOUND[m[0]], word))


def _sounds(table: Iterable[str]) -> frozenset[str]:
    """Words as spelled in Devanagari and by sound, also for "thoda", which is थोडा without a dot."""
    spelled = {fold_devanagari(w) for w in table}
    return frozenset(spelled) | {_sound(w) for w in {*table, *spelled}}


_ORDINARY, _TITLES = _forms(lx.ORDINARY_WORDS), _forms(lx.NOT_THIRD_NAMES)
_ABOUT_CLIENT = _sounds(lx.ABOUT_CLIENT)
# With "दरवाजे" and "पर्दे", as दरवाजा and पर्दा are in front of "का काम".
_JOBS = _sounds({*lx.JOB_WORDS, *(w[:-1] + "े" for w in lx.JOB_WORDS if w.endswith("ा"))})
_TRADES, _NO_JOBS, _NAMES_LIKE_JOBS, _BELONGINGS = map(
    _sounds, (lx.TRADES, lx.NO_JOBS, lx.NAMES_LIKE_JOBS, lx.BELONGINGS))
# No name stands in front of these: a new clause begins, as in "पेट्रोल का खर्चा अलग है, छत का काम ...",
# also without the comma, or it is "after", "with" or "because of": "तूफान के बाद छत का काम".
_NOT_BEFORE_WORK = frozenset("""
    , client naam hai hain tha thi थे hoga होगी होंगे jayega bola kaha chahiye lekin
    baad pehle saath साथ bina बिना कारण वजह चलते दौरान अलावा बजाय मुताबिक हिसाब
""".split())
# Behind a verb, or behind "kar" and "ho": "client jhagda kar raha hai", "client late ho gaya".
_HELPERS = _sounds("रहा रहे रही चुका चुके चुकी सकता सकते सकती करता करते करती करके किया".split())
_HELPERS_BEHIND_KAR = _HELPERS | _sounds("गया गए गयी गई दिया लिया".split())


def _is_name(tok: str) -> bool:
    if len(tok) < 2 or tok in _NOT_NAMES:
        return False
    if numbers.word_value(tok) is not None:
        return tok in lx.NAMES_LIKE_NUMBERS
    return (tok.isascii() and tok.isalpha()) or is_devanagari(tok)


def _is_ordinary(tok: str, by_sound: bool = False) -> bool:
    """Whether a word is no part of a name. Only the third word of a name may go by sound in Roman
    letters: Abhi and Kaul are names, but sound like अभी (now) and कॉल (call)."""
    return (by_sound or is_devanagari(tok)) and _form(tok) in _ORDINARY


def _in(tok: str, forms: frozenset[str]) -> bool:
    return (fold_devanagari(tok) if is_devanagari(tok) else _sound(tok)) in forms


def _says_something(tok: str) -> bool:
    """Whether a word belongs to what is said about a client: "bolta", "khush", "batayega"."""
    return tok not in lx.CLIENT_NAMES and (
        _in(tok, _ABOUT_CLIENT) or _sound(tok).endswith(("ega", "enge", "egi")))


def _is_job(tok: str) -> bool:
    """Whether "... का काम" says what the work is: "छत", "टाइल लगाने", "कपड़ों", "वेल्डिंग"."""
    return _in(tok, _JOBS) or (tok.endswith(("ने", "ों", "िंग", "ne", "ing"))
                               and not _in(tok, _NO_JOBS) and not _in(tok, _NAMES_LIKE_JOBS))


def _is_no_client(tok: str) -> bool:
    """Whether "... का काम" is about the work, the place or the time: "छत", "मकान", "दो घंटे", "आप"."""
    return (_is_job(tok) or _in(tok, _NO_JOBS)
            or _is_ordinary(tok, by_sound=True) and tok not in lx.CLIENT_NAMES)


def _work_next(texts: Sequence[str], start: int) -> Optional[str]:
    """What the work is if it follows behind a name: दीवार in "रमेश की" + "नई छत और दीवार का काम",
    but nothing in "कानपुर के" + "रमेश का काम"."""
    for i in range(start, min(start + 5, len(texts) - 2)):
        if texts[i] in _NOT_BEFORE_WORK:
            return None
        if texts[i + 1] in POSSESSIVES:
            if texts[i] in lx.HONORIFIC_WORDS and i > start:            # "कानपुर के" + "रमेश जी का काम"
                return None
            if _is_name(texts[i]) and not (_is_no_client(texts[i]) or _in(texts[i], _BELONGINGS)):
                return None
            if texts[i + 2] == "kaam":
                return texts[i]
    return None


def _stays_a_number(tokens: Sequence[Token], texts: Sequence[str], i: int) -> bool:
    """Whether "das" means ten here: "client das fan chahiye", "Das hazar", "flat number das ke ghar",
    but not "Ramesh Das ji", "client Das painting" or "client das, painting"."""
    if texts[i] not in lx.NAMES_LIKE_NUMBERS:
        return False
    before = texts[i - 1] if i else ""
    # In Devanagari there is no doubt: दस is ten, the surname is दास.
    if (is_devanagari(tokens[i].surface) or before in lx.ADDRESS_WORDS
            or numbers.parse_span(texts[i:i + 2], 0).end > 1):
        return True
    capitals = [t.surface[:1].isupper() for t in tokens[i:i + 3]] + [False, False]
    end = i + 1
    if capitals[1] and _is_name(texts[end]):    # "client Das Gupta painting"
        end += 1
    return not (capitals[0] and not capitals[end - i] or before == "naam"
                or _name_ends(texts, end) or texts[end] == "ne")


def _is_about_client(tokens: Sequence[Token], texts: Sequence[str], i: int) -> bool:
    """Whether the word behind "client" or "naam" is no name: "client बोल रहा है"."""
    word, after, next_after = [*texts[i:i + 3], ",", ","][:3]
    if after in ("mein", "me") or _stays_a_number(tokens, texts, i):    # "client Delhi mein hai"
        return True
    surname = (_is_name(after) and not _says_something(after)
               and not _stays_a_number(tokens, texts, i + 1))
    if texts[i - 1] == "naam" and (after == "hai" or surname and next_after == "hai"):
        return False                            # "naam Abhi hai", "naam Abhi Sharma hai"
    # A capital letter that the next word doesn't have is there on purpose: "client Amir hai".
    title_case = i + 1 < len(tokens) and tokens[i + 1].surface[:1].isupper()
    if tokens[i].surface[:1].isupper() and (surname or not title_case):
        return False
    return (_says_something(word) or after == word or _in(after, _HELPERS)
            or after in ("kar", "ho") and _in(next_after, _HELPERS_BEHIND_KAR))


def _is_full_name(first: Token, second: Token) -> bool:
    """Whether two words can belong to one name: both with a capital letter, or in Devanagari,
    which has none. A word said twice is a greeting: "Ram Ram ji"."""
    if not _is_name(first.text) or _is_ordinary(first.text) or first.text == second.text:
        return False
    if is_devanagari(first.text) and is_devanagari(second.text):
        return True
    return first.surface[:1].isupper() and second.surface[:1].isupper()


def _name_start(tokens: Sequence[Token], last: int) -> int:
    """Where the name that ends with tokens[last] starts. It has up to three words."""
    start = last
    while start > 0 and last - start < 2 and _is_full_name(tokens[start - 1], tokens[start]):
        word = tokens[start - 1].text
        if start < last and (_is_ordinary(word, by_sound=True) or _form(word) in _TITLES):
            break           # "Suno Anil Sharma ji", "डॉक्टर अनिल शर्मा जी"
        start -= 1
    return start


def _name_ends(texts: Sequence[str], j: int) -> bool:
    """Whether a name can end in front of texts[j]: at 'ji', 'hai', 'ke ghar', 'ki chhat ka kaam',
    'se baat', a comma or the end."""
    after = texts[j + 1] if j + 1 < len(texts) else ""
    return (j == len(texts) or texts[j] in lx.HONORIFIC_WORDS or texts[j] in ("hai", ",")
            or texts[j] == "se" and after == "baat"
            or texts[j] in POSSESSIVES and (after in lx.NAME_CONTEXT_SET and after not in WEAK_CONTEXT
                                            or _work_next(texts, j + 1) is not None))


def _is_bhai_name(tokens: Sequence[Token], texts: Sequence[str], i: int) -> bool:
    """Whether "bhai" can be the middle of a name that starts at i, as in "Ramesh Bhai Patel"."""
    return (i + 2 < len(texts) and texts[i + 1] == "bhai"
            and _is_name(texts[i + 2]) and not _is_ordinary(texts[i + 2], by_sound=True)
            and _is_full_name(tokens[i], tokens[i + 2]) and _name_ends(texts, i + 3))


def _name_end(tokens: Sequence[Token], texts: Sequence[str], start: int) -> int:
    """Where the name ends that starts at `start`, behind "client" or "naam"."""
    if _is_bhai_name(tokens, texts, start):
        return start + 3
    end = start + 1
    while (end < min(start + 3, len(texts)) and _is_name(texts[end])
           and (tokens[end].surface[:1].isupper() or is_devanagari(texts[end]))
           and not _is_ordinary(texts[end], by_sound=end == start + 2)
           and not (is_devanagari(texts[end])
                    and (_says_something(texts[end]) or _is_no_client(texts[end])))
           and not _stays_a_number(tokens, texts, end)):
        end += 1
    # Capital letters show how far a name goes. In Devanagari only the next word can.
    if is_devanagari(texts[end - 1]) and not _name_ends(texts, end):
        return start + 1
    return end


def _display(tok: Token) -> str:
    s = tok.surface
    return s[:1].upper() + s[1:].lower() if s.isascii() else s


def extract_client(tokens: Sequence[Token]) -> Optional[dict[str, Any]]:
    """Find a client name via the SPEC 5.5 context patterns.

    Returns {display, key, pattern, start, end} where display keeps the
    honorific ("Ramesh ji") and key is the stripped form used for matching.
    """
    texts = [t.text for t in tokens]
    n = len(texts)
    for i in range(n):
        if texts[i] in ("name", "नेम") and "client" in texts[max(i - 2, 0):i]:
            texts[i] = "naam"                   # "client name Anil", "client ka name Anil hai"
    for i in range(n):
        if (texts[i] in ("client", "naam") and i + 1 < n and _is_name(texts[i + 1])
                and not _is_about_client(tokens, texts, i + 1)):
            start = i + 1
            # "client Dr Anil Sharma": a full name goes without its title.
            if (_form(texts[start]) in _TITLES and start + 1 < n and _is_name(texts[start + 1])
                    and _name_end(tokens, texts, start + 1) > start + 2):
                start += 1
            name_end = j = _name_end(tokens, texts, start)
            if j < n and texts[j] in lx.HONORIFIC_WORDS:
                j += 1
            if texts[i] == "naam" and j < n and texts[j] == "hai":
                j += 1
            return _client_record(tokens, start, name_end, j, texts[i], span_start=i)
        if not _is_name(texts[i]) or _stays_a_number(tokens, texts, i):
            continue
        start, name_end = _name_start(tokens, i), i + 1
        at_clause_start = start == 0 or texts[start - 1] == ","
        if _is_bhai_name(tokens, texts, i):
            after = texts[i + 3] if i + 3 < n else ""
            # "Ramesh bhai naraaz hai" is one name, "Are Suresh bhai, Ramesh ji ke ghar" are two.
            if after != "hai" and (at_clause_start or after not in lx.HONORIFIC_WORDS):
                start, name_end = i, i + 3
        j = name_end
        if j < n and texts[j] in lx.HONORIFIC_WORDS:
            j += 1
        has_honorific = j > i + 1
        # Speech-to-text capitalises words at random ("Ghar Ki TV"), so capitals are not
        # evidence of a name; only an honorific or Devanagari script is.
        looks_like_name = has_honorific or is_devanagari(texts[i]) and (
            not _is_no_client(texts[i]) or start < i and _in(texts[i], _TRADES))
        pattern = None
        if j + 1 < n and texts[j] in POSSESSIVES and texts[j + 1] in lx.NAME_CONTEXT_SET:
            # "chhat ka kaam" is roof work, not a client: weak nouns need a name-like word.
            if texts[j + 1] not in WEAK_CONTEXT or looks_like_name:
                pattern = f"{texts[j]} {texts[j + 1]}"
        elif j + 1 < n and texts[j] == "se" and texts[j + 1] == "baat":
            pattern = "se baat"
        elif (has_honorific and at_clause_start and (start == i or texts[j - 1] in ("ji", "jee"))
              # "das ji" can also be the answer "ten, sir".
              and (texts[i] not in lx.NAMES_LIKE_NUMBERS or tokens[i].surface[:1].isupper())
              and not any(_is_ordinary(word, by_sound=start < i) for word in texts[start:i + 1])):
            # "Ramesh Ji ghar ka kaam ..." (no "ke"): a name + honorific opening the clause. Behind
            # two words or more only "ji" shows a name: "maan jaiye sir" asks somebody to agree.
            return _client_record(tokens, start, name_end, j, "honorific", span_start=start)
        elif j < n and texts[j] in POSSESSIVES and looks_like_name:
            work = _work_next(texts, j + 1)
            # "फैक्ट्री की पेंटिंग का काम" is work in the open deal. In front of a trade noun nothing
            # but an honorific tells a client from a place.
            if work and (has_honorific or work not in lx.TRADE_NOUN_SET):
                return _client_record(tokens, start, name_end, j + 1, f"{texts[j]} ... kaam",
                                      span_start=start)
        if pattern:
            return _client_record(tokens, start, name_end, j + 2, pattern, span_start=start)
    return None


def _client_record(tokens, start, name_end, end, pattern, span_start) -> dict[str, Any]:
    parts = [_display(t) for t in tokens[start:name_end]]
    parts += [t.surface.lower() if t.surface.isascii() else t.surface
              for t in tokens[name_end:end] if t.text in lx.HONORIFIC_WORDS]
    display = " ".join(parts)
    return {"display": display, "key": phonetic.strip_honorifics(display), "pattern": pattern,
            "start": span_start, "end": end}


# ---------------------------------------------------------------------------
# Working state
# ---------------------------------------------------------------------------

class _Work:
    """Mutable token/label arrays shared by the pipeline steps."""

    def __init__(self, tokens: Sequence[Token]):
        self.toks = [t.text for t in tokens]
        self.spoken = [t.surface for t in tokens]
        self.labels: list[Optional[str]] = [None] * len(tokens)
        self.chunk_of: list[int] = [-1] * len(tokens)

    def window(self, start: int, end: int, radius: int, stop_at_amount: bool = True):
        """Tokens around [start, end) as (distance, side, token); stops at commas and other amounts."""
        out = []
        for side, rng in ((0, range(start - 1, -1, -1)), (1, range(end, len(self.toks)))):
            for k in rng:
                dist = start - k if side == 0 else k - end + 1
                if dist > radius or self.toks[k] == ",":
                    break
                if stop_at_amount and self.labels[k] == "amount":
                    break
                out.append((dist, side, self.toks[k]))
        return out


def _nearest(window, vocab) -> Optional[tuple[int, int, str]]:
    hits = [w for w in window if w[2] in vocab]
    return min(hits) if hits else None


# ---------------------------------------------------------------------------
# Steps 3-5: dates, amounts, chunks
# ---------------------------------------------------------------------------

def _find_dates(w: _Work, today: datetime, trace: list[str]) -> list[dates.DateMatch]:
    found = dates.find_dates(w.toks, today)
    for m in found:
        for k in range(m.start, m.end):
            w.labels[k] = "date"
    return found


def _find_money(w: _Work, warnings: list[str], trace: list[str]) -> list[_Money]:
    masked = [DATE_PH if lab == "date" else t for t, lab in zip(w.toks, w.labels)]
    money: list[_Money] = []
    for span in numbers.find_amounts(masked):
        if numbers.is_money(span, masked, MONEY_CONTEXT):
            label = "amount"
            if span.value <= numbers.MAX_AMOUNT:
                money.append(_Money(span.start, span.end, span.value))
            else:
                warnings.append("AMOUNT_TOO_LARGE")
                trace.append(f"number above {numbers.MAX_AMOUNT} -> left out")
        else:
            label = "qty"
            trace.append(f"number {span.value} -> quantity")
        for k in range(span.start, span.end):
            w.labels[k] = label
    return money


def _split_chunks(w: _Work) -> list[_Chunk]:
    """Split on clause commas, then on item splitters (aur, and, +, plus, bhi, saath mein)."""
    chunks: list[_Chunk] = []
    toks, n = w.toks, len(w.toks)
    clause, start, i = 0, 0, 0
    while i <= n:
        sep_len, sep = 0, None
        if i == n:
            sep_len, sep = 1, None
        elif toks[i] == ",":
            sep_len, sep = 1, ","
        elif w.labels[i] is None:
            ph = lx.phrase_at(toks, i, lx.ITEM_SPLITTERS)
            if ph and ph != (",",):
                sep_len, sep = len(ph), " ".join(ph)
        if sep_len:
            if i > start:
                chunks.append(_Chunk(start, i, clause, sep))
            if sep in (",", None):
                clause += 1
            i += sep_len
            start = i
        else:
            i += 1
    for idx, c in enumerate(chunks):
        for k in range(c.start, c.end):
            w.chunk_of[k] = idx
    return chunks


# ---------------------------------------------------------------------------
# Step 6: items
# ---------------------------------------------------------------------------

def _item_heads(w: _Work, chunk: _Chunk) -> list[int]:
    """Where a chunk names its items: at the trade nouns or, without any, at छत in "छत का काम"."""
    nouns = [k for k in range(chunk.start, chunk.end)
             if w.toks[k] in lx.TRADE_NOUN_SET and w.labels[k] is None]
    return nouns or [k for k in range(chunk.start, chunk.end - 2) if w.toks[k + 1] in POSSESSIVES
                     and w.toks[k + 2] == "kaam" and _is_job(w.toks[k])]


def _item_bounds(w: _Work, head: int, chunk: _Chunk) -> tuple[int, int]:
    s = head
    while (s - 1 >= chunk.start and head - (s - 1) < 5 and w.labels[s - 1] in (None, "qty")
           and w.toks[s - 1] not in lx.ITEM_STOP):
        s -= 1
    while s < head and (w.toks[s] in POSSESSIVES or w.toks[s] in ("liye", "लिए")
                        or w.labels[s] == "qty" and s + 1 < head and w.labels[s + 1] == "qty"):
        s += 1
    e = head + 1
    while e < chunk.end:
        if w.toks[e] in lx.TRADE_NOUN_SET and w.labels[e] is None:
            e += 1
        elif (w.toks[e] in POSSESSIVES and e + 1 < chunk.end
              and (w.toks[e + 1] in lx.TRADE_NOUN_SET or w.toks[e + 1] == "kaam")):
            e += 2
        else:
            break
    return s, e


def _item_text(w: _Work, s: int, e: int) -> str:
    words = list(w.toks[s:e])
    first = words[0]
    if w.labels[s] == "qty":
        val = numbers.word_value(first)
        if val is None and numbers.is_digit_token(first):
            val = numbers.round_half_up(float(first.replace(",", "")))
        if val is not None:
            words[0] = str(val)
    words = [t.upper() if t in lx.UPPERCASE_SET else t for t in words]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def _triggers(w: _Work, tokens: Sequence[str]) -> Optional[tuple[str, str]]:
    rem = lx.contains_phrase(tokens, lx.REMOVE_KW)
    if rem:
        return "remove", rem
    add = next((t for t in tokens if t in lx.ADD_WORDS), None)
    return ("add", add) if add else None


def _active_items(active_state: Optional[dict]) -> list[str]:
    if not active_state:
        return []
    return [it["item"] for it in active_state.get("work_items", []) if it.get("status") != "removed"]


def _find_items(w: _Work, chunks: list[_Chunk], active_state: Optional[dict],
                warnings: list[str], trace: list[str]) -> list[_Item]:
    items: list[_Item] = []
    existing = _active_items(active_state)
    heads = [_item_heads(w, c) for c in chunks]
    for ci, c in enumerate(chunks):
        # Trigger context: this chunk, plus following head-less chunks in the same clause.
        context = list(w.toks[c.start:c.end])
        if c.next_sep == "bhi":
            context.append("bhi")
        owned = {ci}
        for cj in range(ci + 1, len(chunks)):
            if not heads[ci] or chunks[cj].clause != c.clause or heads[cj]:
                break
            context += w.toks[chunks[cj].start:chunks[cj].end]
            owned.add(cj)
        k = c.start
        found_here = False
        while k < c.end:
            if k in heads[ci]:
                s, e = _item_bounds(w, k, c)
                text = " ".join(w.spoken[s:e]) if is_devanagari(w.toks[k]) else _item_text(w, s, e)
                verb_at = e
                if (e == c.end and c.next_sep == "bhi" and ci + 1 < len(chunks)
                        and chunks[ci + 1].clause == c.clause):
                    verb_at = chunks[ci + 1].start          # "laptop bhi sahi karna"
                if (verb_at < len(w.toks) and w.toks[verb_at] in lx.REPAIR_VERB_SET
                        and w.labels[verb_at] is None):
                    # "TV sahi karna" / "laptop theek karna" -> "TV repair"
                    verb = w.toks[verb_at]
                    suffix = verb if verb in ("servicing", "service") else "repair"
                    if suffix not in text.lower().split():
                        text = f"{text} {suffix}"
                    trace.append(f"item '{text}' (repair verb: {verb})")
                    if verb_at == e:
                        e += 1
                item = _Item(s, e, ci, text, chunks=set(owned))
                outside = context[:s - c.start] + context[e - c.start:]
                trig = _triggers(w, outside)
                if trig:
                    item.trigger, item.trigger_word = trig
                    if trig[0] == "remove" and w.toks[k] not in lx.TRADE_NOUN_SET:
                        item.text = " ".join(w.toks[s:k + 1])       # may be "Balcony ki wiring"
                items.append(item)
                found_here = True
                k = e
            else:
                k += 1
        if not found_here:
            trig = _triggers(w, context[:c.end - c.start])
            if trig and trig[0] == "remove":
                target = [t for t, lab in zip(w.toks[c.start:c.end], w.labels[c.start:c.end])
                          if lab is None and t not in lx.ITEM_STOP]
                if target:
                    items.append(_Item(c.start, c.end, ci, " ".join(target), "remove", trig[1]))
    if len(items) > MAX_ITEMS or len(items) * len(existing) > MAX_COMPARISONS:
        raise TooManyItems
    for item in items:
        if not existing:
            continue
        match = phonetic.best_item_match(item.text, existing)
        if match:
            item.existing = match[0]
            trace.append(f"item '{item.text}' ~ '{match[0]}' ({match[1]:.2f})")
        elif item.trigger == "remove":
            warnings.append("ITEM_NOT_FOUND")
            trace.append(f"remove '{item.text}': no item above 0.80 -> ITEM_NOT_FOUND")
    return items


# ---------------------------------------------------------------------------
# Slot assignment
# ---------------------------------------------------------------------------

def _baseline_after(after_tokens: Sequence[str]) -> Optional[str]:
    for pos in (0, 1):
        ph = lx.phrase_at(after_tokens, pos, lx.BASELINE_AFTER)
        if ph:
            return " ".join(ph)
    return None


def _correction_between(w: _Work, old: _Money, new: _Money) -> Optional[str]:
    """The word between two amounts that takes the first one back ('nahi', 'sorry'), if any."""
    return next((t for t in w.toks[old.end:new.start] if t in lx.CORRECTION_WORDS), None)


def _assign_slot(w: _Work, m: _Money, prev: Optional[_Money],
                 item_chunks: set[int]) -> tuple[str, str]:
    """Return (slot, reason) for one money span."""
    win = w.window(m.start, m.end, SLOT_WINDOW)
    after = [t for d, side, t in win if side == 1]
    before2 = [t for d, side, t in win if side == 0 and d <= 2]
    adv = _nearest(win, lx.ADVANCE_WORDS)
    if adv is None and lx.contains_phrase(after, ["pehle dena", "pehle de"]):
        return "advance_due", "kw: pehle dena"
    tot = _nearest(win, lx.TOTAL_WORDS)
    marker = _baseline_after(after)
    if adv is None and marker:
        return "previous_total", f"baseline marker: {marker}"
    if adv or tot:
        best = min(x for x in (adv, tot) if x)
        slot = "advance_due" if best is adv else "current_total"
        return slot, f"kw: {best[2]}"
    if any(t in lx.words(lx.BASELINE_BEFORE) for t in before2):
        return "previous_total", "baseline marker: pehle"
    disc = _nearest(win, lx.DISCOUNT_WORDS)
    if disc:
        return "discount", f"kw: {disc[2]}"
    if m.chunk in item_chunks:
        return "item", "next to item"
    extra = _nearest(win, lx.EXTRA_WORDS)
    if extra:
        return "extra", f"kw: {extra[2]}"
    setter = _nearest(win, lx.SETTER_WORDS)
    if setter:
        return "current_total", f"setter: {setter[2]}"
    if prev is not None and prev.slot:
        corr = _correction_between(w, prev, m)
        if corr:
            return prev.slot, f"correction after '{corr}'"
    return "unassigned", "no keyword"


def _override_reason(w: _Work, old: _Money, new: _Money) -> str:
    between = w.toks[old.end:new.start]
    if any(t in lx.CORRECTION_WORDS for t in between):
        return "self-correction"
    if lx.contains_phrase(between, lx.REVISION_KW):
        return "revision"
    return "last value wins"


def _advance_zero(w: _Work, money: list[_Money]) -> Optional[str]:
    """'advance nahi', 'koi advance nahi', 'advance hata do' -> advance 0."""
    for i, tok in enumerate(w.toks):
        if tok not in lx.ADVANCE_WORDS:
            continue
        if any(m.slot == "advance_due" and abs(m.start - i) <= SLOT_WINDOW for m in money):
            continue
        ahead = []
        for k in range(i + 1, min(i + 4, len(w.toks))):
            if w.toks[k] == "," or w.labels[k] == "amount":
                break
            ahead.append(w.toks[k])
        if any(t in lx.words(lx.ADVANCE_ZERO_KW) for t in ahead):
            return f"advance {' '.join(ahead)}"
        if i > 0 and w.toks[i - 1] in ("koi", "bina", "no"):
            return f"{w.toks[i - 1]} advance"
    return None


def _classify_dates(w: _Work, found: list[dates.DateMatch], slots: dict, trace: list[str]) -> None:
    for m in found:
        win = w.window(m.start, m.end, DATE_WINDOW, stop_at_amount=False)
        adv = _nearest(win, lx.ADVANCE_WORDS)
        dl = _nearest(win, lx.DEADLINE_WORDS)
        if adv and (dl is None or adv[0] < dl[0]):
            slot, why = "advance_due_by", f"kw: {adv[2]}"
        else:
            slot, why = "deadline", f"kw: {dl[2]}" if dl else "lone date"
        if slots[slot] is not None:
            trace.append(f"date {slot}: '{slots[slot]['phrase']}' replaced (last wins)")
        slots[slot] = m.to_dict()
        trace.append(f"date '{m.phrase}' -> {slot} {m.day.isoformat()} ({why})")


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------

def _corrects_the_name(w: _Work, active_state: dict) -> bool:
    """Whether "client Anil" corrects the name in the open deal. It does so on its own, also as
    "client Anil hai, Suresh nahi", and in "nahi, client Anil hai, total 18000". With anything else,
    such as work, it is about a deal of Anil's own."""
    if w.toks[0] in lx.CORRECTION_WORDS:
        return (lx.TRADE_NOUN_SET | lx.NAME_CONTEXT_SET - _HERE).isdisjoint(w.toks)
    old_name = {t.text for t in tokenize(active_state["client_name"])}
    return lx.AROUND_A_NAME | old_name >= set(w.toks)


def parse_utterance(text: str, today: Optional[datetime] = None,
                    active_state: Optional[dict] = None,
                    known_clients: Iterable[str] = ()) -> ParseResult:
    """Parse one utterance into slots, item ops, patch ops and an intent.

    `active_state` is the current state (SPEC 3.1) of the active deal or None;
    `known_clients` lists client names of existing deals.
    """
    today = dates.ensure_ist(today)
    res = ParseResult(slots=_empty_slots())
    trace, slots = res.trace, res.slots
    known = list(dict.fromkeys([*known_clients, *(
        [active_state["client_name"]] if active_state and active_state.get("client_name") else [])]))

    raw_tokens = tokenize(text or "")
    mapped = sum(1 for t in raw_tokens if is_devanagari(t.surface) and not is_devanagari(t.text))
    trace.append(f"normalize: {len(raw_tokens)} tokens")
    if mapped:
        trace.append(f"devanagari: {mapped} tokens mapped to Roman")

    words = [t.text for t in raw_tokens if t.text not in (",", "+") and t.text not in FILLER_WORDS]
    ur = _undo_redo(words)
    if ur:
        res.intent = ur[0]
        trace.append(f"intent: {ur[0]} (kw: {ur[1]})")
        return res

    # Step 2: client name (before honorifics are stripped).
    client = extract_client(raw_tokens)
    tokens = list(raw_tokens)
    if client:
        tokens[client["start"]:client["end"]] = [Token(CLIENT_PH, CLIENT_PH, -1, -1)]
        slots.update(client_name=client["display"], client_source="spoken",
                     client_pattern=client["pattern"])
        trace.append(f"client: '{client['display']}' (pattern: {client['pattern']})")
        # Of clients that sound the same, prefer the open deal's, then the one spelled this way.
        active_name = active_state.get("client_name") if active_state else None
        known.sort(key=lambda name: (name != active_name, name != client["display"]))
        match = phonetic.best_match(client["display"], known, threshold=0.0) if known else None
        if match:
            slots["client_score"] = round(match[1], 2)
            if match[1] >= phonetic.DEFAULT_THRESHOLD:
                slots["client_match"] = match[0]
            trace.append(f"client: '{client['display']}' vs '{match[0]}' ({match[1]:.2f})")
    elif active_state and active_state.get("client_name"):
        slots.update(client_name=active_state["client_name"], client_source="active",
                     client_match=active_state["client_name"])
        trace.append(f"client: none spoken, using active deal's '{active_state['client_name']}'")

    before = len(tokens)
    tokens = strip_fillers(tokens)
    if len(tokens) < before:
        trace.append(f"fillers: stripped {before - len(tokens)}")
    w = _Work(tokens)

    # Steps 3-5: dates first (so their numbers are not read as money), then amounts.
    found_dates = _find_dates(w, today, trace)
    money = _find_money(w, res.warnings, trace)
    if (client and active_state and slots["client_match"] is None
            and (client["pattern"] not in ("client", "naam")
                 or active_state.get("client_name") and not _corrects_the_name(w, active_state))):
        # The open deal is another client's: its items and total have nothing to do with this.
        active_state = None
        trace.append("client: not among known deals, so the open deal does not count")
    chunks = _split_chunks(w)
    for m in money:
        m.chunk = w.chunk_of[m.start]
    items = _find_items(w, chunks, active_state, res.warnings, trace)
    item_chunks = {c for it in items if it.trigger != "remove" for c in it.chunks}

    prev: Optional[_Money] = None
    holders: dict[str, _Money] = {}
    for m in money:
        m.slot, why = _assign_slot(w, m, prev, item_chunks)
        trace.append(f"amount {m.value} -> {m.slot} ({why})")
        corrects = prev is not None and prev.slot == m.slot and _correction_between(w, prev, m)
        if m.slot in ("current_total", "previous_total", "advance_due"):
            if m.slot in holders:
                trace.append(f"{m.slot}: {holders[m.slot].value} -> {m.value} "
                             f"({_override_reason(w, holders[m.slot], m)})")
            holders[m.slot] = m
            slots[m.slot] = m.value
        elif m.slot in ("discount", "extra"):
            change = m.value - (prev.value if corrects else 0)
            slots["total_adjust"] += change if m.slot == "extra" else -change
        elif m.slot == "item":
            near = [it for it in items if m.chunk in it.chunks and it.trigger != "remove"]
            # With no item near, it corrects the price before ("wiring 5000, sorry 6000").
            m.item = min(near, key=lambda it: abs(it.start - m.start)) if near else prev.item
            if corrects and m.item is not prev.item and m.item.text == prev.item.text:
                # "wiring 5000, sorry wiring 6000" is one item, not two.
                items.remove(m.item)
                prev.item.chunks |= m.item.chunks
                m.item = prev.item
            m.item.amount = m.value
        elif corrects:
            prev.slot = None                   # only the new amount is left to find a place for
        prev = m

    _place_lone_amount(money, items, slots, active_state, trace)
    zero = _advance_zero(w, money)
    if zero and slots["advance_due"] is None:
        slots["advance_due"] = 0
        trace.append(f"advance -> 0 ({zero})")

    _classify_dates(w, found_dates, slots, trace)
    _build_item_ops(res, items, active_state, trace)
    _build_patch_ops(res, items, active_state, client, trace)

    if active_state is None and slots["previous_total"] is not None:
        slots["implied_baseline"] = True
        trace.append(f"implied baseline: previous total {slots['previous_total']} with no deal")

    res.intent = _decide_intent(res, w, active_state, client, known)
    if res.intent == "no_change":
        res.warnings.append("NOTHING_UNDERSTOOD")
    return res


def _place_lone_amount(money: list[_Money], items: list[_Item], slots: dict,
                       active_state: Optional[dict], trace: list[str]) -> None:
    """Give a single keyword-less amount a home instead of dropping it.

    "laptop sahi karna, 2000 rupaye": with exactly one new item still lacking a
    price, the amount is that item's price. With no item at all and no total
    yet, it is the total ("2000 rupaye" alone).
    """
    loose = [m for m in money if m.slot == "unassigned"]
    if len(loose) != 1:
        return
    m = loose[0]
    new_items = [it for it in items if it.trigger != "remove"
                 and not (active_state is not None and it.existing and it.trigger != "add")]
    unpriced = [it for it in new_items if it.amount is None]
    if len(new_items) == 1 and unpriced:
        unpriced[0].amount = m.value
        m.slot = "item"
        trace.append(f"amount {m.value} -> item '{unpriced[0].text}' (only new item, lone amount)")
    elif not new_items and slots["current_total"] is None and slots["previous_total"] is None:
        slots["current_total"] = m.value
        m.slot = "current_total"
        trace.append(f"amount {m.value} -> current_total (lone amount)")


def _build_item_ops(res: ParseResult, items: list[_Item], active_state: Optional[dict],
                    trace: list[str]) -> None:
    for it in items:
        if it.trigger == "remove":
            if it.existing:
                res.item_ops.append({"op": "remove", "item": it.existing, "spoken": it.text,
                                     "implicit": False})
                trace.append(f"item - '{it.existing}' (trigger: {it.trigger_word})")
            continue
        if active_state is not None and it.existing and it.trigger != "add":
            continue  # a reference to an existing item, not a new one
        implicit = it.trigger != "add"
        res.item_ops.append({"op": "add", "item": it.text, "amount": it.amount,
                             "implicit": implicit})
        why = "new deal" if active_state is None else (
            f"trigger: {it.trigger_word}" if not implicit else "new trade noun")
        amt = f" amount {it.amount}" if it.amount is not None else ""
        trace.append(f"item + '{it.text}'{amt} ({why})")


def _build_patch_ops(res: ParseResult, items: list[_Item], active_state: Optional[dict],
                     client: Optional[dict], trace: list[str]) -> None:
    s, ops = res.slots, res.patch_ops
    if s["current_total"] is not None:
        ops.append({"op": "set_total", "value": s["current_total"]})
    if s["total_adjust"]:
        ops.append({"op": "adjust_total", "value": s["total_adjust"]})
    if s["advance_due"] is not None:
        ops.append({"op": "set_advance", "value": s["advance_due"]})
    if s["advance_due_by"] is not None:
        ops.append({"op": "set_advance_by", "value": s["advance_due_by"]})
    if s["deadline"] is not None:
        ops.append({"op": "set_deadline", "value": s["deadline"]})
    if client and client["pattern"] in ("client", "naam") and active_state is not None:
        ops.append({"op": "set_client", "value": client["display"]})
    for op in res.item_ops:
        if op["op"] == "remove":
            ops.append({"op": "remove_item", "item": op["item"]})
    if active_state is not None:
        for it in items:
            if it.existing and it.trigger is None and it.amount is not None:
                ops.append({"op": "set_item_amount", "item": it.existing, "value": it.amount})
    if ops:
        trace.append("patch ops: " + ", ".join(o["op"] for o in ops))


def _decide_intent(res: ParseResult, w: _Work, active_state: Optional[dict],
                   client: Optional[dict], known: list[str]) -> str:
    """Apply SPEC 5.7 in order (undo/redo is handled earlier)."""
    s, trace = res.slots, res.trace
    understood = (res.item_ops or res.patch_ops or client
                  or s["previous_total"] is not None)
    if not understood:
        trace.append("intent: no_change (nothing extracted)")
        return "no_change"
    if active_state is None:
        trace.append("intent: new_deal (no active deal)")
        return "new_deal"
    first = next((t for t in w.toks if t not in (",", CLIENT_PH)), "")
    value_ops = [o for o in res.patch_ops if o["op"] != "remove_item"]
    if res.item_ops and first in lx.CORRECTION_WORDS and value_ops \
            and all(o["op"] == "add" and o["implicit"] for o in res.item_ops):
        trace.append(f"'{first}' prefers patch: dropped implicit items")
        res.item_ops.clear()
    if res.item_ops:
        trace.append("intent: scope_change (item ops)")
        return "scope_change"
    if s["previous_total"] is not None and s["current_total"] is not None:
        trace.append("intent: scope_change (new total with baseline)")
        return "scope_change"
    if res.patch_ops:
        trace.append("intent: patch")
        return "patch"
    trace.append("intent: no_change (no patch grammar matched)")
    return "no_change"


def detect_intent(text_or_result: Union[str, ParseResult], active_state: Optional[dict] = None,
                  known_clients: Iterable[str] = (), today: Optional[datetime] = None) -> str:
    """Return the intent for an utterance (or an existing ParseResult)."""
    if isinstance(text_or_result, ParseResult):
        return text_or_result.intent
    return parse_utterance(text_or_result, today, active_state, known_clients).intent
