"""Relative Indian dates, weekdays, time of day.

All dates are computed against a timezone-aware `today` in a fixed +05:30
offset (no zoneinfo/tzdata dependency). Output for each match is
`{iso, display, phrase}`, e.g. `kal sham` ->
`{"iso": "2026-11-28T18:00:00+05:30", "display": "Sat, 28 Nov 2026, shaam", "phrase": "kal sham"}`.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, Optional, Sequence, Union

from . import numbers

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_HOUR = 18

DAY_WORDS: dict[str, int] = {
    "aaj": 0, "aj": 0, "today": 0,
    "kal": 1, "kalh": 1, "tomorrow": 1,
    "parso": 2, "parson": 2, "parsoon": 2, "parsho": 2,
    "narso": 3, "narson": 3, "narsoon": 3,
}

WEEKDAYS: dict[str, int] = {
    "somwar": 0, "somvar": 0, "monday": 0, "mon": 0,
    "mangalwar": 1, "mangalvar": 1, "mangal": 1, "tuesday": 1, "tue": 1,
    "budhwar": 2, "budhvar": 2, "budh": 2, "wednesday": 2, "wed": 2,
    "guruwar": 3, "guruvar": 3, "brihaspatiwar": 3, "veerwar": 3,
    "thursday": 3, "thu": 3,
    "shukrawar": 4, "shukravar": 4, "shukarwar": 4, "friday": 4, "fri": 4,
    "shaniwar": 5, "shanivar": 5, "saturday": 5, "sat": 5,
    "raviwar": 6, "ravivar": 6, "itwar": 6, "itvar": 6, "sunday": 6, "sun": 6,
}

# Canonical display word and hour for each time-of-day word.
TIME_OF_DAY: dict[str, tuple[str, int]] = {
    "subah": ("subah", 9), "subha": ("subah", 9), "savere": ("subah", 9),
    "morning": ("subah", 9),
    "dopahar": ("dopahar", 13), "dopehar": ("dopahar", 13),
    "dupahar": ("dopahar", 13), "afternoon": ("dopahar", 13),
    "sham": ("shaam", 18), "shaam": ("shaam", 18), "evening": ("shaam", 18),
    "raat": ("raat", 21), "rat": ("raat", 21), "night": ("raat", 21),
}

MONTHS: dict[str, int] = {
    "january": 1, "jan": 1, "janvari": 1, "janwari": 1,
    "february": 2, "feb": 2, "farvari": 2, "farwari": 2,
    "march": 3, "mar": 3, "april": 4, "apr": 4, "aprail": 4,
    "may": 5, "june": 6, "jun": 6, "joon": 6, "july": 7, "jul": 7, "julai": 7,
    "august": 8, "aug": 8, "agast": 8,
    "september": 9, "sep": 9, "sept": 9, "sitambar": 9, "sitembar": 9,
    "october": 10, "oct": 10, "aktubar": 10, "aktoobar": 10,
    "november": 11, "nov": 11, "navambar": 11, "novembar": 11,
    "december": 12, "dec": 12, "disambar": 12, "dasambar": 12,
}

NEXT_WORDS = frozenset({"agle", "agla", "agli", "aagle", "next", "aane", "aanewale"})
THIS_WORDS = frozenset({"is", "iss", "ye", "yeh", "this", "isi"})
WEEK_WORDS = frozenset({"hafte", "hafta", "haftey", "hafton", "week", "weeks", "saptah"})
DAY_UNITS = frozenset({"din", "dino", "dinon", "day", "days"})
WITHIN_WORDS = frozenset({"mein", "me", "mai", "main", "baad", "bad", "later", "andar"})
DATE_SUFFIX = frozenset({"tareekh", "tarikh", "taarikh", "tarik", "tareek", "date"})
MONTH_WORDS = frozenset({"mahine", "mahina", "month", "maheene"})
END_WORDS = frozenset({"end", "aakhir", "akhir", "ant", "last", "khatam"})
ORDINAL_SUFFIX = frozenset({"st", "nd", "rd", "th"})

_WD_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MON_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
              "Oct", "Nov", "Dec")


def ensure_ist(today: Optional[datetime] = None) -> datetime:
    """Return `today` as an aware datetime in +05:30 (now if None; naive is taken as IST)."""
    if today is None:
        return datetime.now(IST)
    if today.tzinfo is None:
        return today.replace(tzinfo=IST)
    return today.astimezone(IST)


def parse_today(value: Optional[str]) -> datetime:
    """Parse an optional ISO datetime string from the client; fall back to current IST time."""
    if not value:
        return ensure_ist(None)
    try:
        return ensure_ist(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return ensure_ist(None)


def format_display(day: date, tod: Optional[str] = None) -> str:
    """Format as 'Sat, 28 Nov 2026' plus ', shaam' when a time-of-day word was spoken."""
    text = f"{_WD_NAMES[day.weekday()]}, {day.day} {_MON_NAMES[day.month - 1]} {day.year}"
    return f"{text}, {tod}" if tod else text


@dataclass
class DateMatch:
    """A date phrase found in a token list. `end` is exclusive."""

    start: int
    end: int
    day: date
    tod: Optional[str]
    hour: int
    phrase: str

    @property
    def value(self) -> datetime:
        """The resolved moment as an aware IST datetime."""
        return datetime.combine(self.day, time(self.hour), IST)

    def to_dict(self) -> dict:
        """Return the `{iso, display, phrase}` output shape."""
        return {"iso": self.value.isoformat(), "display": format_display(self.day, self.tod),
                "phrase": self.phrase}


# ---------------------------------------------------------------------------
# Date arithmetic helpers
# ---------------------------------------------------------------------------

def next_weekday(today: date, weekday: int, strictly_after: bool) -> date:
    """Next date with the given weekday (0=Mon); same day allowed unless strictly_after."""
    delta = (weekday - today.weekday()) % 7
    if delta == 0 and strictly_after:
        delta = 7
    return today + timedelta(days=delta)


def _clamped(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def next_day_of_month(today: date, day: int) -> date:
    """Next occurrence (on or after today) of a day-of-month, clamped to month length."""
    candidate = _clamped(today.year, today.month, day)
    if candidate >= today:
        return candidate
    year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return _clamped(year, month, day)


def next_date(today: date, month: int, day: int) -> Optional[date]:
    """Next occurrence (on or after today) of a calendar date; None if never valid."""
    for year in (today.year, today.year + 1, today.year + 4):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate >= today:
            return candidate
    return None


def end_of_month(today: date) -> date:
    """Last day of today's month."""
    return date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])


# ---------------------------------------------------------------------------
# Pattern matchers: each returns (end_index, date) or None
# ---------------------------------------------------------------------------

Matcher = Callable[[Sequence[str], int, date], Optional[tuple[int, date]]]


def _small_int(tok: str) -> Optional[int]:
    if numbers.is_digit_token(tok) and "," not in tok and "." not in tok:
        return int(tok)
    return numbers.word_value(tok)


def _match_next(t: Sequence[str], i: int, today: date):
    if t[i] not in NEXT_WORDS or i + 1 >= len(t):
        return None
    nxt = t[i + 1]
    if nxt in WEEKDAYS:
        return i + 2, next_weekday(today, WEEKDAYS[nxt], strictly_after=True)
    if nxt in WEEK_WORDS:
        return i + 2, today + timedelta(days=7)
    if nxt in MONTH_WORDS:
        year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        return i + 2, date(year, month, 1)
    return None


def _match_this_weekday(t: Sequence[str], i: int, today: date):
    if t[i] in THIS_WORDS and i + 1 < len(t) and t[i + 1] in WEEKDAYS:
        return i + 2, next_weekday(today, WEEKDAYS[t[i + 1]], strictly_after=False)
    return None


def _match_bare_weekday(t: Sequence[str], i: int, today: date):
    if t[i] in WEEKDAYS and len(t[i]) > 3:
        return i + 1, next_weekday(today, WEEKDAYS[t[i]], strictly_after=False)
    return None


def _match_day_word(t: Sequence[str], i: int, today: date):
    if t[i] in DAY_WORDS:
        return i + 1, today + timedelta(days=DAY_WORDS[t[i]])
    return None


def _match_offset(t: Sequence[str], i: int, today: date):
    """'3 din mein', 'do hafte baad', 'in 3 days'."""
    j = i + 1 if t[i] == "in" else i
    if j + 1 >= len(t):
        return None
    n = _small_int(t[j])
    if n is None or n > 365:
        return None
    unit = t[j + 1]
    if unit in DAY_UNITS:
        days = n
    elif unit in WEEK_WORDS:
        days = 7 * n
    else:
        return None
    end = j + 2
    if end < len(t) and t[end] in WITHIN_WORDS:
        end += 1
    elif t[i] != "in":
        return None  # bare "3 din" is a duration, not a date
    return end, today + timedelta(days=days)


def _match_calendar_date(t: Sequence[str], i: int, today: date):
    """'5 december', '5th dec', '15 tareekh', 'december 5'."""
    if t[i] in MONTHS and i + 1 < len(t):
        d = _small_int(t[i + 1])
        if d and 1 <= d <= 31:
            found = next_date(today, MONTHS[t[i]], d)
            return (i + 2, found) if found else None
        return None
    d = _small_int(t[i])
    if d is None or not 1 <= d <= 31:
        return None
    j = i + 1
    if j < len(t) and t[j] in ORDINAL_SUFFIX:
        j += 1
    if j >= len(t):
        return None
    if t[j] in MONTHS:
        found = next_date(today, MONTHS[t[j]], d)
        return (j + 1, found) if found else None
    if t[j] in DATE_SUFFIX:
        return j + 1, next_day_of_month(today, d)
    return None


def _match_month_end(t: Sequence[str], i: int, today: date):
    """'mahine ke end tak', 'month end', 'is mahine ke aakhir'."""
    j = i + 1 if t[i] in THIS_WORDS else i
    if j >= len(t) or t[j] not in MONTH_WORDS:
        return None
    k = j + 1
    if k < len(t) and t[k] in ("ke", "ka", "ki"):
        k += 1
    if k < len(t) and t[k] in END_WORDS:
        return k + 1, end_of_month(today)
    return None


_MATCHERS: tuple[Matcher, ...] = (
    _match_next, _match_this_weekday, _match_month_end, _match_offset,
    _match_calendar_date, _match_day_word, _match_bare_weekday,
)


def _attach_time(t: Sequence[str], end: int) -> tuple[int, Optional[str], int]:
    """Look for a time-of-day word right after the date (optionally after 'ko')."""
    for k in (end, end + 1):
        if k < len(t) and t[k] in TIME_OF_DAY:
            if k == end + 1 and t[end] != "ko":
                break
            word, hour = TIME_OF_DAY[t[k]]
            return k + 1, word, hour
    return end, None, DEFAULT_HOUR


def find_dates(tokens: Sequence[str], today: datetime) -> list[DateMatch]:
    """Find every date phrase in `tokens` (lowercase), resolved against `today`."""
    base = ensure_ist(today).date()
    matches: list[DateMatch] = []
    i = 0
    while i < len(tokens):
        hit = None
        for matcher in _MATCHERS:
            hit = matcher(tokens, i, base)
            if hit:
                break
        if not hit:
            i += 1
            continue
        end, day = hit
        end, tod, hour = _attach_time(tokens, end)
        phrase = " ".join(tokens[i:end])
        matches.append(DateMatch(start=i, end=end, day=day, tod=tod, hour=hour, phrase=phrase))
        i = end
    return matches


def parse_date(text: Union[str, Sequence[str]], today: datetime) -> Optional[dict]:
    """Parse the first date phrase in `text` and return `{iso, display, phrase}` or None."""
    tokens = numbers.tokenize(text) if isinstance(text, str) else list(text)
    found = find_dates(tokens, today)
    return found[0].to_dict() if found else None
