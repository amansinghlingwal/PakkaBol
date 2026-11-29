"""Indic Soundex + edit distance + name/item matching.

`indic_key` builds a Soundex-like key tuned for Romanised Indian names
(aspirates, doubled letters, long vowels). `similarity` blends key equality
with normalised Damerau-Levenshtein distance; `best_match` picks a client or
work item above a threshold (0.80 by default).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Optional, Sequence

DEFAULT_THRESHOLD = 0.80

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


def romanize(word: str) -> str:
    """Apply steps 1 to 3 (alias, collapse, digraphs, vowel classes) to one word."""
    w = word.strip().lower()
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


def damerau_levenshtein(a: str, b: str) -> int:
    """Edit distance with adjacent transpositions (optimal string alignment)."""
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[la][lb]


def similarity(a: str, b: str) -> float:
    """Word similarity in [0, 1]: 0.5 x key match + 0.5 x (1 - normalised edit distance)."""
    ra, rb = romanize(a), romanize(b)
    if not ra or not rb:
        return 1.0 if ra == rb else 0.0
    key_part = 1.0 if indic_key(a) == indic_key(b) else 0.0
    edit_part = 1.0 - damerau_levenshtein(ra, rb) / max(len(ra), len(rb))
    return 0.5 * key_part + 0.5 * edit_part


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[\s,.\-_/]+", text.lower()) if w]


def strip_honorifics(name: str) -> str:
    """Drop honorifics ('Ramesh ji' -> 'ramesh') for matching; display keeps the original."""
    return " ".join(w for w in _words(name) if w not in HONORIFICS)


def token_set_similarity(a_tokens: Sequence[str], b_tokens: Sequence[str]) -> float:
    """Average, over the longer list's tokens, of each token's best similarity in the other list."""
    if not a_tokens or not b_tokens:
        return 0.0
    longer, shorter = (a_tokens, b_tokens) if len(a_tokens) >= len(b_tokens) else (b_tokens, a_tokens)
    return sum(max(similarity(t, s) for s in shorter) for t in longer) / len(longer)


def name_similarity(a: str, b: str) -> float:
    """Similarity of two person names, ignoring honorifics."""
    return token_set_similarity(_words(strip_honorifics(a)), _words(strip_honorifics(b)))


def _item_tokens(item: str) -> list[str]:
    return [w for w in _words(item) if w not in ITEM_STOPWORDS and not w.isdigit()]


def item_similarity(a: str, b: str) -> float:
    """Similarity of two work-item phrases ('balcony wiring' ~ 'balkani wiring')."""
    return token_set_similarity(_item_tokens(a), _item_tokens(b))


def item_coverage(query: str, item: str) -> float:
    """How well every token of a short `query` ('balcony wala') is found in `item`.

    Averaged over the query's tokens only, so a partial reference to a longer
    item still scores high. Used for remove/patch targets.
    """
    q, it = _item_tokens(query), _item_tokens(item)
    if not q or not it:
        return 0.0
    return sum(max(similarity(t, s) for s in it) for t in q) / len(q)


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
