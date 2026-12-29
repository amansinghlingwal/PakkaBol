"""Tests for parser.numbers (SPEC 5.2)."""

import pytest

from backend.parser.numbers import (
    MAX_AMOUNT, NUM_WORDS, find_amounts, is_money, parse_amount, tokenize, word_value,
)

SPEC_TABLE = [
    ("pandra hazar", 15000),
    ("paanch hazar paanch sau", 5500),
    ("dedh hazar", 1500),
    ("dhai sau", 250),
    ("sawa lakh", 125000),
    ("sadhe teen hazar", 3500),
    ("paune do lakh", 175000),
    ("ek lakh pachas hazar", 150000),
    ("15,000", 15000),
    ("₹15000", 15000),
    ("Rs. 15,000/-", 15000),
    ("1,50,000", 150000),
    ("18k", 18000),
    ("1.5 lakh", 150000),
    ("bees rupaye", 20),
    ("do hazar", 2000),
]


@pytest.mark.parametrize("text,expected", SPEC_TABLE)
def test_spec_table(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("पंद्रह हज़ार", 15000),
    ("पन्द्रह हजार", 15000),
    ("१८,५००", 18500),
    ("₹१५०००", 15000),
    ("पाँच हज़ार पांच सौ", 5500),
    ("डेढ़ लाख", 150000),
    ("साढ़े तीन हज़ार", 3500),
    ("अठारह हज़ार पाँच सौ", 18500),
    ("बीस रुपये", 20),
])
def test_devanagari(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("18,500", 18500),
    ("18500", 18500),
    ("athara hazar paanch sau", 18500),
    ("unnis hazar", 19000),
    ("pacchis hazar", 25000),
    ("pachhattar hazar", 75000),
    ("ninyanve sau", 9900),
    ("ek sau pachas hazar", 150000),
    ("twenty five thousand", 25000),
    ("twenty-five thousand", 25000),
    ("fifteen thousand", 15000),
    ("2 crore", 20000000),
    ("sawa sau", 125),
    ("dhai lakh", 250000),
    ("1,000,000", 1000000),
    ("15 hazar 500", 15500),
    ("rs 250", 250),
])
def test_more_amounts(text, expected):
    assert parse_amount(text) == expected


def test_num_words_cover_0_to_99_with_two_roman_spellings():
    for n in range(100):
        spellings = [w for w, v in NUM_WORDS.items() if v == n]
        assert len(spellings) >= 2, (n, spellings)
    for word, n in [("pandrah", 15), ("pandra", 15), ("fifteen", 15), ("unnis", 19),
                    ("unees", 19), ("nineteen", 19), ("pachis", 25), ("pacchis", 25),
                    ("pachattar", 75), ("pachhattar", 75), ("ninyanve", 99), ("ninaanve", 99)]:
        assert word_value(word) == n


def _spans(text, keywords=()):
    tokens = tokenize(text)
    return [(s.value, is_money(s, tokens, keywords)) for s in find_amounts(tokens)]


def test_quantity_vs_money():
    assert _spans("3 fan") == [(3, False)]
    assert _spans("3 hazar") == [(3000, True)]
    assert _spans("teen fan fitting") == [(3, False)]
    assert _spans("50 rupaye") == [(50, True)]
    assert _spans("150") == [(150, True)]          # 3+ digits
    assert _spans("total 80", keywords={"total"}) == [(80, True)]
    assert _spans("total 80") == [(80, False)]     # no keyword table supplied


def test_multiple_spans_and_stop_on_non_numeric():
    tokens = tokenize("total pandra hazar, advance paanch hazar parso tak")
    spans = find_amounts(tokens)
    assert [s.value for s in spans] == [15000, 5000]
    assert tokens[spans[0].start:spans[0].end] == ["pandra", "hazar"]


def test_do_after_verb_is_not_a_number():
    assert [s.value for s in find_amounts(tokenize("total 18,000 kar do"))] == [18000]
    assert [s.value for s in find_amounts(tokenize("balcony hata do"))] == []


def test_saath_mein_is_not_sixty():
    assert find_amounts(tokenize("saath mein fan bhi")) == []


def test_comma_grouping_and_rounding():
    assert parse_amount("3,4") == 3          # not a valid grouping
    assert parse_amount("1.25 hazar") == 1250
    assert parse_amount("0.5") == 1          # half rounds up


def test_numbers_over_the_largest_amount():
    assert parse_amount("99,99,99,999") == MAX_AMOUNT
    for text in ("100 crore", "9876543210", "9" * 29, "9" * 400):
        assert [s.value > MAX_AMOUNT for s in find_amounts(tokenize(text))] == [True], text


def test_nothing_numeric():
    assert parse_amount("kuch nahi") is None
    assert parse_amount("rupaye") is None
    assert parse_amount("hazar") is None
