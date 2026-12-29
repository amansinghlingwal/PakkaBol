"""Indic Soundex + edit distance + name/item matching.

`indic_key` builds a Soundex-like key tuned for Romanised Indian names
(aspirates, doubled letters, long vowels). `similarity` blends key equality
with normalised Damerau-Levenshtein distance; `best_match` picks a client or
work item above a threshold (0.80 by default).
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Callable, Iterable, Optional, Sequence

from .normalize import devanagari_to_roman, fold_devanagari, is_devanagari

DEFAULT_THRESHOLD = 0.80
# Only this much of a name or an item is compared. No real one is longer, and an endless one
# would keep the server busy.
MAX_CHARACTERS = 100
# Words and word pairs to remember. One request compares the same words many times.
CACHE_SIZE = 10_000

# Common written abbreviations expanded before keying.
NAME_ALIASES: dict[str, str] = {
    "mohd": "mohammad", "md": "mohammad", "mohd.": "mohammad", "mohmd": "mohammad",
    "sk": "shaikh", "shk": "shaikh",
}

HONORIFICS = frozenset({
    "ji", "jee", "bhai", "bhaiya", "bhaiyya", "sahab", "saab", "sahib", "sir",
    "madam", "mam", "maam", "shri", "shree", "smt", "mr", "mrs", "ms", "didi",
    "behen", "behenji", "uncle", "aunty", "seth", "babu",
})

# Connector words ignored when comparing work items ("balcony ki wiring").
ITEM_STOPWORDS = frozenset({
    "ka", "ke", "ki", "wala", "wali", "wale", "vala", "vali", "vale",
    "the", "of", "a", "an", "ko", "se", "mein", "me",
})

# Step 2: aspirates and digraphs (longest first).
_DIGRAPHS: tuple[tuple[str, str], ...] = (
    ("chh", "c"), ("ch", "c"), ("sh", "s"), ("bh", "b"), ("dh", "d"),
    ("gh", "g"), ("kh", "k"), ("th", "t"), ("ph", "p"), ("ck", "k"),
    ("q", "k"), ("z", "j"), ("w", "v"),
)
# Step 3: vowel classes (digraphs first; single vowels map to themselves).
_VOWEL_DIGRAPHS: tuple[tuple[str, str], ...] = (
    ("ee", "i"), ("ii", "i"), ("oo", "u"), ("uu", "u"), ("aa", "a"),
    ("ai", "e"), ("ae", "e"), ("au", "o"), ("ao", "o"),
)
VOWELS = frozenset("aeiou")
CONSONANT_CLASS: dict[str, str] = {
    "b": "1", "p": "1", "f": "1", "v": "1",
    "c": "2", "g": "2", "j": "2", "k": "2", "s": "2", "x": "2",
    "d": "3", "t": "3",
    "l": "4",
    "m": "5", "n": "5",
    "r": "6",
}
_NON_ALPHA = re.compile(r"[^a-z]")

# Devanagari letters in the spelling that names usually have in Roman letters.
_CONSONANTS: dict[str, str] = dict(zip(
    "कखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसह",
    "k kh g gh n ch chh j jh n t th d dh n t th d dh n p f b bh m y r l l v sh sh s h".split()))
_VOWELS: dict[str, str] = dict(zip("अआइईउऊऋऍएऐऑओऔ", "a a i i u u ri e e ai o o au".split()))
# Behind a consonant a vowel is written as a sign, always 0x38 further on in Unicode.
_VOWEL_SIGNS: dict[str, str] = {chr(ord(v) + 0x38): r for v, r in _VOWELS.items() if v != "अ"}
_NUKTA, _VIRAMA, _NASALS = "\u093c", "\u094d", "\u0901\u0902"
# कमरा, कमरे and कमरों are one word, so are सीढ़ी and सीढ़ियों, and परदा and पर्दा.
_ENDING = re.compile("(?<=ि)(यां|यों)$|(ा|े|ें|ों)$")
_LONG_VOWELS = str.maketrans("ीूैौॉईऊऐऔऑ", "िुेोाइउएओआ", _VIRAMA)


def _strip_accents(word: str) -> str:
    """Remove diacritics (e.g. 'ā' -> 'a')."""
    out = []
    for ch in unicodedata.normalize("NFD", word):
        if unicodedata.category(ch) == "Mn":
            continue
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def collapse_repeats(word: str) -> str:
    """Step 1: collapse runs of the same letter ('rameshh' -> 'ramesh')."""
    out: list[str] = []
    for ch in word:
        if not out or out[-1] != ch:
            out.append(ch)
    return "".join(out)


def spell_in_roman(word: str) -> str:
    """Spell a Devanagari word the way it sounds: 'राजकुमार' -> 'rajkumar'.

    A consonant without a vowel sign has an "a" behind it. It is silent at the end of a word, and
    in "vowel, consonant, a, consonant, vowel".
    """
    word = unicodedata.normalize("NFD", word).replace("ज्ञ", "ग्य").replace("सिंह", "सिंघ")
    parts: list[list] = []                      # [consonant, vowel, is the vowel an unwritten "a"]
    for ch in word:
        if ch in _CONSONANTS:
            parts.append([_CONSONANTS[ch], "a", True])
        elif ch in _VOWEL_SIGNS and parts:
            parts[-1][1:] = [_VOWEL_SIGNS[ch], False]
        elif ch == _VIRAMA and parts:
            parts[-1][1:] = ["", False]
        elif ch == _NUKTA and parts:
            parts[-1][0] = {"d": "r", "dh": "rh"}.get(parts[-1][0], parts[-1][0])     # ड़, ढ़
        elif ch in _NASALS:
            parts.append(["n", "", False])
        elif ch in _VOWELS or ch.isalpha():
            parts.append(["", _VOWELS.get(ch, ch), False])
    for k in range(len(parts) - 1, 0, -1):
        if parts[k][2] and (k == len(parts) - 1
                            or parts[k - 1][1] and parts[k + 1][0] and parts[k + 1][1]):
            parts[k][1] = ""
    return "".join(consonant + vowel for consonant, vowel, _ in parts)


@lru_cache(CACHE_SIZE)
def romanize(word: str) -> str:
    """Apply steps 1 to 3 (alias, collapse, digraphs, vowel classes) to one word."""
    w = word.strip().lower()
    if is_devanagari(w):
        w = spell_in_roman(w)
    w = NAME_ALIASES.get(w, w)
    w = _strip_accents(w.replace("ś", "s").replace("ṣ", "s"))
    w = _NON_ALPHA.sub("", w)
    w = collapse_repeats(w)
    for src, dst in _DIGRAPHS:
        w = w.replace(src, dst)
    for src, dst in _VOWEL_DIGRAPHS:
        w = w.replace(src, dst)
    if w.endswith("y") and len(w) > 1:
        w = w[:-1] + "i"
    return collapse_repeats(w)


@lru_cache(CACHE_SIZE)
def indic_key(word: str) -> str:
    """Return an Indic Soundex key (up to 6 chars) for a single Roman word.

    The first letter is kept literally; remaining consonants are mapped to
    classes (b,p,f,v=1; c,g,j,k,s,x=2; d,t=3; l=4; m,n=5; r=6), vowels and
    h/y are dropped, and adjacent identical codes collapse.
    """
    w = romanize(word)
    if not w:
        return ""
    # Step 4: drop 'h' after a consonant and a trailing 'a' on long words.
    chars = [c for k, c in enumerate(w) if not (c == "h" and k > 0 and w[k - 1] not in VOWELS)]
    w = "".join(chars)
    if len(w) >= 4 and w.endswith("a"):
        w = w[:-1]
    key = [w[0]]
    prev_code = CONSONANT_CLASS.get(w[0])
    for ch in w[1:]:
        code = CONSONANT_CLASS.get(ch)
        if code is None:          # vowel, h, y: separator, not coded
            prev_code = None if ch in VOWELS else prev_code
            continue
        if code != prev_code:
            key.append(code)
        prev_code = code
    return "".join(key)[:6]


@lru_cache(CACHE_SIZE)
def _letter_bits(word: str) -> dict[str, int]:
    """For each letter of `word`, a number with bit k set where the letter is at position k."""
    bits: dict[str, int] = {}
    for k, ch in enumerate(word):
        bits[ch] = bits.get(ch, 0) | 1 << k
    return bits


def damerau_levenshtein(a: str, b: str) -> int:
    """Edit distance with adjacent transpositions (optimal string alignment).

    This is Hyyrö's bit-vector form of the usual table with a row per letter of `a` and a column
    per letter of `b`. Neighbouring cells differ by at most 1, so two numbers describe a whole
    column: bit k of `up` is set where row k is 1 more than the row above, `down` where it is 1
    less. A column then takes a few operations instead of a loop over all rows. The tests check
    the result against the plain table.
    """
    if len(a) < len(b):
        a, b = b, a
    letters = _letter_bits(a)
    rows = (1 << len(a)) - 1
    up, down, same, before = rows, 0, 0, 0
    for ch in b:
        here = letters.get(ch, 0)
        crossed = ((~same & here) << 1) & before                    # two letters that swapped places
        same = (((here & up) + up) ^ up) | here | down | crossed    # as the cell diagonally above
        grew = (down | ~(same | up)) << 1 | 1                       # more than the column before
        shrank = (same & up) << 1
        up = rows & (shrank | ~(same | grew))
        down = rows & grew & same
        before = here
    # The last column starts at len(b) in its top row. Its bottom row is the answer.
    return len(b) + up.bit_count() - down.bit_count()


def similarity(a: str, b: str) -> float:
    """Word similarity in [0, 1]: 0.5 x key match + 0.5 x (1 - normalised edit distance)."""
    return _similarity(a, b) if a <= b else _similarity(b, a)      # remembered once for both orders


@lru_cache(CACHE_SIZE)
def _similarity(a: str, b: str) -> float:
    ra, rb = romanize(a), romanize(b)
    if not ra or not rb:                        # no letters it can read, such as Tamil ones
        return 1.0 if a == b else 0.0
    key_part = 1.0 if indic_key(a) == indic_key(b) else 0.0
    edit_part = 1.0 - damerau_levenshtein(ra, rb) / max(len(ra), len(rb))
    return 0.5 * key_part + 0.5 * edit_part


def _words(text: str) -> list[str]:
    text = text[:MAX_CHARACTERS]
    if is_devanagari(text):
        text = text[:MAX_CHARACTERS * 2 // 3]       # two letters take up to three in Roman
    return [w for w in re.split(r"[\s,.\-_/]+", text.lower()) if w]


def strip_honorifics(name: str) -> str:
    """Drop honorifics ('Ramesh ji' -> 'ramesh') for matching; display keeps the original."""
    return " ".join(w for w in _words(name) if devanagari_to_roman(w) not in HONORIFICS)


def _token_scores(a_tokens: Sequence[str], b_tokens: Sequence[str],
                  compare: Callable[[str, str], float] = similarity) -> list[float]:
    """For each token of the longer list, its best similarity in the other list."""
    if not a_tokens or not b_tokens:
        return [0.0]
    longer, shorter = (a_tokens, b_tokens) if len(a_tokens) >= len(b_tokens) else (b_tokens, a_tokens)
    return [max(compare(t, s) for s in shorter) for t in longer]


def name_similarity(a: str, b: str) -> float:
    """Similarity of two person names, ignoring honorifics: the average of the two worst words.

    With all three words of "Narendra Kumar Sharma" and "Harendra Kumar Sharma" in the average,
    the two that are the same would hide the one that is not.
    """
    return _name_similarity(strip_honorifics(a), strip_honorifics(b))


@lru_cache(CACHE_SIZE)                          # a text can be read twice, for two deals
def _name_similarity(a: str, b: str) -> float:
    worst = sorted(_token_scores(a.split(), b.split()))[:2]
    return sum(worst) / len(worst)


@lru_cache(CACHE_SIZE)
def _item_word_similarity(a: str, b: str) -> float:
    """As `similarity`, but नल (tap) and नाली (drain) only look alike in Roman letters."""
    if is_devanagari(a) and is_devanagari(b):
        a, b = (_ENDING.sub("", fold_devanagari(w).translate(_LONG_VOWELS)) for w in (a, b))
        return float(a == b)
    return similarity(a, b)


def _item_tokens(item: str) -> list[str]:
    return [w for w in map(devanagari_to_roman, _words(item))
            if w not in ITEM_STOPWORDS and not w.isdigit()]


def _tokens_to_compare(a: str, b: str) -> tuple[list[str], list[str]]:
    """The words of two items. "ka kaam" at the end of both does not make a gate a mattress."""
    words, others = _item_tokens(a), _item_tokens(b)
    if words[-1:] == others[-1:] == ["kaam"]:
        return words[:-1], others[:-1]
    return words, others


def item_similarity(a: str, b: str) -> float:
    """Similarity of two work-item phrases ('balcony wiring' ~ 'balkani wiring')."""
    scores = _token_scores(*_tokens_to_compare(a, b), _item_word_similarity)
    return sum(scores) / len(scores)


def item_coverage(query: str, item: str) -> float:
    """How well every token of a short `query` ('balcony wala') is found in `item`.

    Averaged over the query's tokens only, so a partial reference to a longer
    item still scores high. Used for remove/patch targets.
    """
    q, it = _tokens_to_compare(query, item)
    if not q or not it:
        return 0.0
    return sum(max(_item_word_similarity(t, s) for s in it) for t in q) / len(q)


def best_match(name: str, candidates: Iterable[str],
               threshold: float = DEFAULT_THRESHOLD) -> Optional[tuple[str, float]]:
    """Return `(candidate, score)` for the best name match at or above `threshold`, else None."""
    best: Optional[tuple[str, float]] = None
    for cand in candidates:
        score = name_similarity(name, cand)
        if best is None or score > best[1]:
            best = (cand, score)
    if best is None or best[1] < threshold:
        return None
    return best


def best_item_match(query: str, items: Iterable[str],
                    threshold: float = DEFAULT_THRESHOLD) -> Optional[tuple[str, float]]:
    """Return `(item, score)` for the work item best matching `query`, else None.

    Score is the larger of full-phrase similarity and query coverage.
    """
    best: Optional[tuple[str, float]] = None
    for item in items:
        score = max(item_similarity(query, item), item_coverage(query, item))
        if best is None or score > best[1]:
            best = (item, score)
    if best is None or best[1] < threshold:
        return None
    return best
