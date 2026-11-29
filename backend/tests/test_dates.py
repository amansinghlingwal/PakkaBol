"""Tests for parser.dates (SPEC 5.3), with today = Fri 2026-11-27 10:00 +05:30."""

from datetime import datetime, timedelta, timezone

import pytest

from backend.parser.dates import IST, find_dates, parse_date, parse_today
from backend.parser.numbers import tokenize

TODAY = datetime(2026, 11, 27, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))


@pytest.mark.parametrize("text,iso,display", [
    ("kal sham", "2026-11-28T18:00:00+05:30", "Sat, 28 Nov 2026, shaam"),
    ("parso", "2026-11-29T18:00:00+05:30", "Sun, 29 Nov 2026"),
    ("agle somwar", "2026-11-30T18:00:00+05:30", "Mon, 30 Nov 2026"),
    ("is somwar", "2026-11-30T18:00:00+05:30", "Mon, 30 Nov 2026"),
    ("agle hafte", "2026-12-04T18:00:00+05:30", "Fri, 4 Dec 2026"),
    ("5 december", "2026-12-05T18:00:00+05:30", "Sat, 5 Dec 2026"),
    ("3 din mein", "2026-11-30T18:00:00+05:30", "Mon, 30 Nov 2026"),
])
def test_spec_examples(text, iso, display):
    result = parse_date(text, TODAY)
    assert result == {"iso": iso, "display": display, "phrase": text}


@pytest.mark.parametrize("text,expected_date", [
    ("aaj", "2026-11-27"),
    ("narso", "2026-11-30"),
    ("next monday", "2026-11-30"),
    ("agle shukrawar", "2026-12-04"),      # strictly after today (a Friday)
    ("is shukrawar", "2026-11-27"),        # on or after today
    ("shukravar", "2026-11-27"),
    ("mangalwar", "2026-12-01"),
    ("itwar", "2026-11-29"),
    ("guruwar", "2026-12-03"),
    ("do hafte mein", "2026-12-11"),
    ("10 din baad", "2026-12-07"),
    ("in 3 days", "2026-11-30"),
    ("mahine ke end tak", "2026-11-30"),
    ("15 tareekh", "2026-12-15"),
    ("27 tarikh", "2026-11-27"),
    ("5th dec", "2026-12-05"),
    ("december 5", "2026-12-05"),
    ("2 jan", "2027-01-02"),
    ("20 november", "2027-11-20"),         # already passed this year
    ("paanch disambar", "2026-12-05"),
])
def test_more_dates(text, expected_date):
    assert parse_date(text, TODAY)["iso"][:10] == expected_date


@pytest.mark.parametrize("text,hour,word", [
    ("kal subah", 9, "subah"),
    ("parso dopahar", 13, "dopahar"),
    ("kal shaam", 18, "shaam"),
    ("agle somwar raat", 21, "raat"),
    ("kal ko subah", 9, "subah"),
])
def test_time_of_day(text, hour, word):
    result = parse_date(text, TODAY)
    assert datetime.fromisoformat(result["iso"]).hour == hour
    assert result["display"].endswith(", " + word)


def test_date_in_sentence_with_positions():
    tokens = tokenize("Ramesh ji, advance paanch hazar parso tak, aur kaam agle somwar tak")
    found = find_dates(tokens, TODAY)
    assert [m.phrase for m in found] == ["parso", "agle somwar"]
    assert tokens[found[0].start] == "parso"
    assert found[0].to_dict()["display"] == "Sun, 29 Nov 2026"


def test_no_date_and_durations():
    assert parse_date("total pandra hazar", TODAY) is None
    assert parse_date("3 din", TODAY) is None          # duration, not a deadline
    assert parse_date("3 fan fitting", TODAY) is None


def test_today_handling():
    assert parse_today("2026-11-27T10:00:00+05:30") == TODAY
    utc = parse_today("2026-11-27T04:30:00Z")
    assert utc == TODAY and utc.utcoffset() == timedelta(hours=5, minutes=30)
    assert parse_today(None).tzinfo is not None
    assert parse_today("garbage").utcoffset() == timedelta(hours=5, minutes=30)
    naive = datetime(2026, 11, 27, 10, 0)
    assert parse_date("kal", naive)["iso"] == "2026-11-28T18:00:00+05:30"
    assert IST.utcoffset(None) == timedelta(hours=5, minutes=30)
