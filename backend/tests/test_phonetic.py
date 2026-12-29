"""Tests for parser.phonetic (SPEC 5.4)."""

import random

import pytest

from backend.parser.normalize import fold_devanagari
from backend.parser.phonetic import (
    best_item_match, best_match, collapse_repeats, damerau_levenshtein,
    indic_key, item_similarity, name_similarity, romanize, similarity,
)

MUST_MATCH = [
    ("Ramesh", "Rameshh"), ("Ramesh", "Ramesh jee"), ("Rameshh", "Ramesh jee"),
    ("Sharma", "Sarma"), ("Sharma", "Sharmaa"), ("Sarma", "Sharmaa"),
    ("Suresh", "Sureshh"),
    ("Mohd", "Mohammad"), ("Mohd", "Muhammad"), ("Mohd", "Mohammed"),
    ("Mohammad", "Muhammad"), ("Mohammad", "Mohammed"), ("Muhammad", "Mohammed"),
    ("Kumar", "Kumaar"), ("Singh", "Sing"), ("Venkat", "Wenkat"), ("Khan", "Kaan"),
    # Speech-to-text writes names in Hindi letters, typed ones are often in Roman letters.
    ("रमेश", "Ramesh"), ("रमेश जी", "Ramesh"), ("रमेश जी", "रमेश भाई"), ("शर्मा साहब", "Sharma sir"),
    ("राजकुमार", "Rajkumar"), ("सलमान", "Salman"), ("मोहम्मद", "Mohd"), ("सिंह", "Singh"),
    ("लक्ष्मी", "Laxmi"), ("ज्ञानेश", "Gyanesh"), ("अरोड़ा", "Arora"), ("कृष्णा", "Krishna"),
    ("दीपक", "Deepak"), ("कैलाश", "Kailash"), ("फ़ातिमा", "Fatima"), ("संजय", "Sanjay"),
    ("Jai Sharma", "जय शर्मा"),
    ("Anil Kumar Sharma", "Aneel Kumaar Sarma"), ("अनिल कुमार शर्मा जी", "Anil Kumar Sharma"),
    ("मोहम्मद इमरान खान", "Mohd Imran Khan"), ("Ramesh Bhai Patel", "रमेश पटेल जी"),
]

MUST_NOT_MATCH = [
    ("Ramesh", "Rakesh"), ("Suresh", "Mahesh"), ("Sharma", "Verma"),
    ("रमेश", "सुरेश"), ("रमेश", "राकेश"), ("सुरेश", "महेश"), ("शर्मा", "वर्मा"), ("रमेश", "Suresh"),
    # Two words in common don't make up for a different first name.
    ("Narendra Kumar Sharma", "Harendra Kumar Sharma"), ("नरेंद्र कुमार शर्मा", "हरेंद्र कुमार शर्मा"),
    ("Anil Kumar Sharma", "Kumar Sharma"),
]


@pytest.mark.parametrize("a,b", MUST_MATCH)
def test_must_match(a, b):
    assert name_similarity(a, b) >= 0.80
    assert best_match(a, [b]) is not None


@pytest.mark.parametrize("a,b", MUST_NOT_MATCH)
def test_must_not_match(a, b):
    assert name_similarity(a, b) < 0.80
    assert best_match(a, [b]) is None


@pytest.mark.parametrize("a,b", [p for p in MUST_MATCH if " " not in p[0] + p[1]])
def test_matching_words_share_a_key(a, b):
    assert indic_key(a) == indic_key(b)


@pytest.mark.parametrize("a,b", MUST_NOT_MATCH)
def test_non_matching_words_differ(a, b):
    assert indic_key(a) != indic_key(b)


def test_key_shape():
    assert collapse_repeats("rameshh") == "ramesh"
    assert collapse_repeats("guptaa") == "gupta"
    assert indic_key("Ramesh") == "r52"
    assert len(indic_key("Bhattacharyaaaaaa Chaudhary")) <= 6
    assert indic_key("") == ""


@pytest.mark.parametrize("hindi,roman", [
    ("कमल", "Kamal"), ("राजकुमार", "Rajkumar"), ("मनमोहन", "Manmohan"), ("गढ़वाल", "Garhwal"),
    ("ज़ाकिर", "Zakir"), ("कौशल", "Kaushal"), ("ऋषि", "Rishi"), ("चाँद", "Chand"),
])
def test_hindi_letters_read_like_the_usual_roman_spelling(hindi, roman):
    assert romanize(hindi) == romanize(roman)


def test_damerau_levenshtein():
    assert damerau_levenshtein("", "abc") == 3
    assert damerau_levenshtein("abc", "abc") == 0
    assert damerau_levenshtein("ca", "ac") == 1        # transposition
    assert damerau_levenshtein("kitten", "sitting") == 3


def distance_table(a, b):
    """The textbook way: slow but easy to check by eye."""
    d = [[i + j if i * j == 0 else 0 for j in range(len(b) + 1)] for i in range(len(a) + 1)]
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def test_damerau_levenshtein_agrees_with_the_textbook_table():
    rnd = random.Random(1)
    for longest in [8] * 3000 + [90] * 30:
        a, b = ("".join(rnd.choice("abc") for _ in range(rnd.randint(0, longest))) for _ in "ab")
        assert damerau_levenshtein(a, b) == distance_table(a, b), (a, b)


def test_similarity_bounds():
    assert similarity("ramesh", "ramesh") == 1.0
    assert 0.0 <= similarity("abc", "xyz") <= 1.0
    assert similarity("", "") == 1.0
    # A script it can't read, here Tamil: the same only if every letter is.
    assert similarity("முருகன்", "முருகன்") == 1.0
    assert similarity("முருகன்", "குமார்") == 0.0


@pytest.mark.parametrize("pair,letters", [("ta", 100), ("तप", 66)])
def test_only_the_start_of_an_endless_name_is_compared(pair, letters):
    # Two letters of Devanagari take up to three in Roman, so it stops there a third earlier.
    start = pair * (letters // 2)
    assert name_similarity(start + pair[0], start + "z") == 1.0
    assert name_similarity(start[:-2] + pair[0], start[:-2] + "z") < 1.0


def test_best_match_picks_closest():
    clients = ["Rakesh ji", "Ramesh ji", "Suresh bhai"]
    match = best_match("Rameshh", clients)
    assert match is not None and match[0] == "Ramesh ji"
    assert best_match("Mahesh", clients) is None
    assert best_match("Anyone", []) is None


def test_item_matching():
    assert item_similarity("balcony wiring", "balkani wiring") >= 0.80
    assert item_similarity("Balcony ki wiring", "balkani wiring") >= 0.80
    assert item_similarity("balcony wiring", "fan fitting") < 0.80
    items = ["Poore ghar ki wiring", "3 fan fitting", "Balcony ki wiring"]
    assert best_item_match("balkani wiring", items)[0] == "Balcony ki wiring"
    assert best_item_match("balcony wala", items)[0] == "Balcony ki wiring"
    assert best_item_match("pankha", items) is None


def test_ka_kaam_makes_no_two_items_alike():
    assert best_item_match("छत का काम", ["Wiring", "Chhat ka kaam"])[0] == "Chhat ka kaam"
    assert best_item_match("छत का काम", ["नई छत का काम"])[0] == "नई छत का काम"
    assert best_item_match("गेट का काम", ["गद्दे का काम"]) is None
    assert best_item_match("gate ka kaam", ["Gadi ka kaam"]) is None


@pytest.mark.parametrize("a,b,same", [
    ("नल", "नाली", False), ("गाड़ी", "घड़ी", False), ("कमरा", "कैमरा", False), ("सफाई", "सोफे", False),
    ("मिट्टी", "मिठाई", False), ("नाला", "नाली", False), ("फूल", "फॉल", False), ("ढुलाई", "धुलाई", False),
    ("कमरा", "कमरे", True), ("कमरे", "कमरों", True), ("दीवार", "दीवारें", True), ("सीढ़ी", "सीढ़ियों", True),
    ("सीढ़ी", "सीढी", True), ("परदा", "पर्दे", True), ("शॉवर", "शावर", True), ("बेडरूम", "बैडरूम", True),
])
def test_items_in_devanagari_are_compared_as_spelled(a, b, same):
    assert (best_item_match(f"{a} का काम", ["Wiring", f"{b} का काम"]) is not None) == same
    assert (best_item_match(f"{b} की पेंटिंग", [f"{a} की पेंटिंग"]) is not None) == same


@pytest.mark.parametrize("one,other,same", [
    ("पम्प", "पंप", True), ("खम्भा", "खंभा", True), ("ठण्डा", "ठंडा", True), ("सन्तोष", "संतोष", True),
    ("मन्ज़िल", "मंजिल", True), ("शङ्कर", "शंकर", True), ("पञ्जाब", "पंजाब", True), ("डान्स", "डांस", True),
    # In front of anything else it is a sound of its own.
    ("अन्ना", "अंना", False), ("उन्हें", "उंहें", False), ("अम्मा", "अंमा", False), ("जन्म", "जंम", False),
    ("न्यू", "ंयू", False), ("नमक", "नंक", False),
])
def test_a_nasal_in_front_of_a_consonant_has_two_spellings(one, other, same):
    assert (fold_devanagari(one) == fold_devanagari(other)) == same
