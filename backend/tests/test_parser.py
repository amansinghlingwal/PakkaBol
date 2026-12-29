"""Tests for the deterministic parser (SPEC 5.1, 5.5-5.8)."""

from datetime import datetime, timedelta, timezone

import pytest

from backend.parser import ParseResult, detect_intent, parse_utterance
from backend.parser.lexicon import ITEM_GLOSS, gloss
from backend.parser.normalize import clean_text, normalize_text, strip_fillers, tokenize

TODAY = datetime(2026, 11, 27, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))

DEMO_1 = ("Ramesh ji ke ghar ka kaam — poore ghar ki wiring aur teen fan fitting, "
          "total pandra hazar, advance paanch hazar parso tak.")
DEMO_2 = ("Ramesh ji ke ghar ka kaam — pehle 15,000 bola tha par ab balcony ki wiring bhi "
          "add karni hai, total 18,500 hoga, aur advance 5,000 kal sham tak.")
DEMO_3 = "Nahi, total 18,000 kar do."

V1 = {
    "client_name": "Ramesh ji",
    "work_items": [
        {"item": "Poore ghar ki wiring", "status": "added", "delta_amount": 0},
        {"item": "3 fan fitting", "status": "added", "delta_amount": 0},
    ],
    "previous_total": None, "current_total": 15000, "advance_due": 5000,
    "deadline": "", "missing_fields": ["deadline"],
}
V2 = {
    "client_name": "Ramesh ji",
    "work_items": [
        {"item": "Poore ghar ki wiring", "status": "unchanged", "delta_amount": 0},
        {"item": "3 fan fitting", "status": "unchanged", "delta_amount": 0},
        {"item": "Balcony ki wiring", "status": "added", "delta_amount": 3500},
    ],
    "previous_total": 15000, "current_total": 18500, "advance_due": 5000,
    "deadline": "", "missing_fields": ["deadline"],
}
KNOWN = ["Ramesh ji"]


def parse(text, active=None, known=()):
    return parse_utterance(text, TODAY, active, list(known))


def ops(result, name):
    return [o for o in result.patch_ops if o["op"] == name]


# ---------------------------------------------------------------------------
# Normalisation (5.1)
# ---------------------------------------------------------------------------

def test_normalize_punctuation_and_case():
    assert clean_text("Total — 15,000; advance: 5000.") == "Total, 15,000, advance, 5000"
    assert normalize_text("Rs. 15,000/- TOTAL") == "rs 15,000 total"
    assert normalize_text("1.5 lakh") == "1.5 lakh"


def test_tokenizer_offsets_and_devanagari():
    toks = tokenize("कल शाम १८,५०० रुपये")
    assert [t.text for t in toks] == ["kal", "sham", "18,500", "rupaye"]
    cleaned = clean_text("कल शाम १८,५०० रुपये")
    assert all(cleaned[t.start:t.end] == t.surface for t in toks)


def test_devanagari_lexicon_words():
    text = "नहीं कल परसों हज़ार हजार लाख सवा डेढ़ ढाई साढ़े पौने टोटल एडवांस और भी हटा दो कर अगले सोमवार"
    assert normalize_text(text).split() == [
        "nahi", "kal", "parso", "hazar", "hazar", "lakh", "sawa", "dedh", "dhai", "sadhe",
        "paune", "total", "advance", "aur", "bhi", "hata", "do", "kar", "agle", "somwar"]
    assert normalize_text("पंद्रह सौ") == "pandrah sau"


def test_strip_fillers_keeps_matlab():
    toks = tokenize("acha bhai matlab theek hai total 500 sir")
    assert [t.text for t in strip_fillers(toks)] == ["matlab", "total", "500"]


def test_lexicon_gloss_table():
    assert len(ITEM_GLOSS) >= 30
    assert gloss("Balcony ki wiring")["hi"] == "बालकनी की वायरिंग"
    assert gloss("Chhat ka kaam")["hi"] == "छत का काम" and gloss("Upar ka kaam")["hi"] == "ऊपर का काम"
    assert gloss("Kuch aur")["hi"] == "Kuch aur"


# ---------------------------------------------------------------------------
# Demo transcripts (section 8), slot level
# ---------------------------------------------------------------------------

def test_demo_1_initial_quote():
    r = parse(DEMO_1)
    assert r.intent == "new_deal"
    s = r.slots
    assert s["client_name"] == "Ramesh ji"
    assert [o["item"] for o in r.item_ops] == ["Poore ghar ki wiring", "3 fan fitting"]
    assert all(o["op"] == "add" and o["amount"] is None for o in r.item_ops)
    assert s["previous_total"] is None
    assert s["current_total"] == 15000
    assert s["advance_due"] == 5000
    assert s["advance_due_by"]["display"] == "Sun, 29 Nov 2026"
    assert s["deadline"] is None
    assert "amount 15000 -> current_total (kw: total)" in r.trace


def test_demo_2_scope_addition_on_active_deal():
    r = parse(DEMO_2, V1, KNOWN)
    assert r.intent == "scope_change"
    s = r.slots
    assert s["client_match"] == "Ramesh ji"
    assert r.item_ops == [{"op": "add", "item": "Balcony ki wiring", "amount": None,
                           "implicit": False}]
    assert s["previous_total"] == 15000
    assert s["current_total"] == 18500
    assert s["advance_due"] == 5000
    assert s["advance_due_by"]["display"] == "Sat, 28 Nov 2026, shaam"
    assert s["advance_due_by"]["iso"] == "2026-11-28T18:00:00+05:30"
    assert s["deadline"] is None
    assert any("previous_total (baseline marker" in t for t in r.trace)


def test_demo_2_without_deal_is_implied_baseline():
    r = parse(DEMO_2)
    assert r.intent == "new_deal"
    assert r.slots["implied_baseline"] is True
    assert r.slots["previous_total"] == 15000 and r.slots["current_total"] == 18500


def test_demo_3_price_correction_is_patch():
    r = parse(DEMO_3, V2, KNOWN)
    assert r.intent == "patch"
    assert r.patch_ops == [{"op": "set_total", "value": 18000}]
    assert r.item_ops == []
    assert r.slots["client_name"] == "Ramesh ji"       # carried from the active deal


# ---------------------------------------------------------------------------
# Corrections, advance, discount, removal
# ---------------------------------------------------------------------------

def test_self_correction_last_value_wins():
    r = parse("total 15,000... nahi 16,000", V1, KNOWN)
    assert r.slots["current_total"] == 16000
    assert "current_total: 15000 -> 16000 (self-correction)" in r.trace
    assert r.intent == "patch"
    assert parse("2000 rupaye, nahi 2500").slots["current_total"] == 2500


@pytest.mark.parametrize("text,items", [
    ("wiring 5000, sorry 6000", [("add", "Wiring", 6000)]),
    ("वायरिंग 5000, नहीं 6000", [("add", "Wiring", 6000)]),
    ("वायरिंग 5000, सॉरी 6000", [("add", "Wiring", 6000)]),
    ("wiring 5000, sorry wiring 6000", [("add", "Wiring", 6000)]),
    ("wiring 5000, nahi painting 6000", [("add", "Wiring", 5000), ("add", "Painting", 6000)]),
    ("wiring 5000, sorry 6000, nahi 7000", [("add", "Wiring", 7000)]),
    ("wiring 5000 aur fan 800, nahi 900", [("add", "Wiring", 5000), ("add", "Fan", 900)]),
    ("wiring 5000, sorry wiring 6000 500 advance dena hai unko 7000", [("add", "Wiring", 7000)]),
    ("laptop sahi karna, 2000 rupaye, nahi 2500", [("add", "Laptop repair", 2500)]),
])
def test_corrected_price_after_a_comma(text, items):
    assert items_of(parse(text)) == items


def test_corrected_price_of_an_item_in_the_deal():
    r = parse("balcony ki wiring 3000, nahi 3500", V2, KNOWN)
    assert r.patch_ops == [{"op": "set_item_amount", "item": "Balcony ki wiring", "value": 3500}]


def test_revision_is_not_a_correction():
    r = parse("pehle 15,000 bola tha par ab total 18,500")
    assert r.slots["previous_total"] == 15000
    assert r.slots["current_total"] == 18500


@pytest.mark.parametrize("text", ["advance nahi", "koi advance nahi", "advance hata do"])
def test_advance_nahi_sets_zero(text):
    r = parse(text, V2, KNOWN)
    assert r.slots["advance_due"] == 0
    assert r.patch_ops == [{"op": "set_advance", "value": 0}]
    assert r.intent == "patch"
    assert r.item_ops == []


@pytest.mark.parametrize("text,delta", [
    ("500 kam kar do", -500), ("1000 ghata do", -1000), ("2000 ka discount", -2000),
    ("1500 off", -1500), ("2000 badha do", 2000), ("upar se 700", 700),
    ("500 kam kar do, sorry 600", -600), ("500 badha do, nahi 600", 600),
    ("500 kam kar do, sorry 600 kam kar do", -600), ("500 kam kar do, aur 600 kam kar do", -1100),
])
def test_discount_and_extra(text, delta):
    r = parse(text, V2, KNOWN)
    assert r.intent == "patch"
    assert ops(r, "adjust_total") == [{"op": "adjust_total", "value": delta}]


def test_set_advance_and_deadline_patches():
    r = parse("advance 3000 kar do", V2, KNOWN)
    assert r.patch_ops == [{"op": "set_advance", "value": 3000}]
    r = parse("deadline agle somwar", V2, KNOWN)
    assert r.intent == "patch"
    assert ops(r, "set_deadline")[0]["value"]["display"] == "Mon, 30 Nov 2026"
    r = parse("kaam 5 december tak kar do", V2, KNOWN)
    assert r.slots["deadline"]["iso"].startswith("2026-12-05")
    r = parse("advance parso tak", V2, KNOWN)
    assert ops(r, "set_advance_by")[0]["value"]["phrase"] == "parso"


def test_total_setters():
    assert parse("18000 hi rakho", V2, KNOWN).slots["current_total"] == 18000
    assert parse("17,500 mein final karo", V2, KNOWN).slots["current_total"] == 17500


def test_item_removal_phonetic():
    r = parse("balcony wala hata do", V2, KNOWN)
    assert r.intent == "scope_change"
    assert r.item_ops[0]["op"] == "remove" and r.item_ops[0]["item"] == "Balcony ki wiring"
    assert {"op": "remove_item", "item": "Balcony ki wiring"} in r.patch_ops
    r = parse("balkani ki wiring nahi chahiye", V2, KNOWN)
    assert r.item_ops[0]["item"] == "Balcony ki wiring"


def test_item_removal_not_found():
    r = parse("kitchen wala hata do", V2, KNOWN)
    assert "ITEM_NOT_FOUND" in r.warnings
    assert r.item_ops == []


def test_item_with_amount_and_set_item_amount():
    r = parse("kitchen ki wiring bhi add karo 4000 extra", V2, KNOWN)
    assert r.item_ops == [{"op": "add", "item": "Kitchen ki wiring", "amount": 4000,
                           "implicit": False}]
    r = parse("balcony ki wiring ka 3000 kar do", V2, KNOWN)
    assert r.intent == "patch"
    assert {"op": "set_item_amount", "item": "Balcony ki wiring", "value": 3000} in r.patch_ops


@pytest.mark.parametrize("text", [
    "Suresh ji ke ghar balcony ki wiring 3000, 3 fan fitting",
    "Suresh ji ke ghar balcony ki wiring, 3000 rupaye",
    "Suresh ji ke ghar, balcony ki wiring hata do",
    "Suresh ji se baat hui, pehle 15000 bola tha par ab total 18500",
    "client Suresh, wiring, total 9000", "naam Suresh hai, total 9000", "client सुरेश वायरिंग 9000",
    "client Suresh, no advance", "client Suresh, painting", "client Suresh, deadline kal",
    "client Suresh ne mana kar diya", "naya client Suresh", "nahi, client Suresh ke ghar ka kaam",
    "nahi, Suresh ji ke ghar wiring, total 9000",
])
def test_open_deal_of_another_client_does_not_count(text):
    alone, beside = parse(text, None, KNOWN), parse(text, V2, KNOWN)
    for part in ("intent", "slots", "item_ops", "patch_ops", "warnings"):
        assert getattr(beside, part) == getattr(alone, part)


def test_client_patterns():
    assert parse("client Suresh, painting 5000").slots["client_name"] == "Suresh"
    assert parse("naam Mohd Imran hai").slots["client_name"] == "Mohd Imran"
    assert parse("Sharma ji se baat hui, tile ka kaam").slots["client_name"] == "Sharma ji"
    assert parse("poore ghar ka kaam, wiring").slots["client_name"] is None
    assert parse("chhat ka kaam, total 9000").slots["client_name"] is None
    # Speech-to-text capitalises at random, so a capital alone is not a name...
    assert parse("Verma ka kaam, total 9000").slots["client_name"] is None
    assert parse("Ghay ka kaam karna ghar Ki TV Sahi kahana").slots["client_name"] is None
    # ...but a name + honorific opening the sentence is, even without "ke ghar".
    assert parse("Ramesh Ji ghar ka kaam kar denge pandrah sau Mein.").slots["client_name"] == "Ramesh ji"
    assert parse("kaam karna hai Ramesh ji").slots["client_name"] is None
    assert parse("theek hai ji, total 5000").slots["client_name"] is None
    assert parse("verma ji ka kaam").slots["client_name"] == "Verma ji"
    assert parse("ramesh ke ghar ka kaam").slots["client_name"] == "Ramesh"


@pytest.mark.parametrize("text,name", [
    ("Anil Kumar Sharma ji ke ghar wiring 5000", "Anil Kumar Sharma ji"),
    ("Kal Anil Kumar Sharma ke ghar wiring 5000", "Anil Kumar Sharma"),
    ("Anil Kumar Sharma ji se baat hui, wiring 5000", "Anil Kumar Sharma ji"),
    ("Anil Kumar Sharma ji ka kaam, wiring 5000", "Anil Kumar Sharma ji"),
    ("Anil Kumar Sharma ji, wiring 5000", "Anil Kumar Sharma ji"),
    ("Anil Sharma ji, wiring 5000", "Anil Sharma ji"),
    ("client Anil Kumar Sharma, wiring 5000", "Anil Kumar Sharma"),
    ("client Anil Kumar Sharma ji wiring 5000", "Anil Kumar Sharma ji"),
    ("client Dr Anil Kumar Sharma, wiring 5000", "Anil Kumar Sharma"),
    ("client Dr Sharma, wiring 5000", "Dr Sharma"),
    ("wiring 5000, naam Anil Kumar Sharma hai", "Anil Kumar Sharma"),
    ("Ramesh Bhai Patel ke ghar wiring 5000", "Ramesh Bhai Patel"),
    ("Kal Ramesh bhai Patel ke ghar wiring 5000", "Ramesh Bhai Patel"),
    ("Ramesh Bhai Patel, wiring 5000", "Ramesh Bhai Patel"),
    ("Ramesh Bhai Patel ji ke ghar wiring 5000", "Ramesh Bhai Patel ji"),
    ("Ramesh Bhai Patel se baat hui, wiring 5000", "Ramesh Bhai Patel"),
    ("client Ramesh Bhai Patel, wiring 5000", "Ramesh Bhai Patel"),
    # The first word of a sentence has a capital letter too.
    ("Suno Anil Sharma ji ke ghar wiring 5000", "Anil Sharma ji"),
    ("Suno Anil ji ke ghar wiring 5000", "Anil ji"),
    ("Dr Anil Sharma ji ke ghar wiring 5000", "Anil Sharma ji"),
    ("Dr Sharma ji ke ghar wiring 5000", "Dr Sharma ji"),
    ("Abhi Anil Sharma ji ke ghar wiring 5000", "Anil Sharma ji"),
    ("Abhi Sharma ji ke ghar wiring 5000", "Abhi Sharma ji"),
    # These only sound like "mera", "gaya" and "call".
    ("Meera Kumari Sharma ji ke ghar wiring 5000", "Meera Kumari Sharma ji"),
    ("Gaya Prasad Sharma ji ke ghar wiring 5000", "Gaya Prasad Sharma ji"),
    ("Kaul ji, wiring 5000", "Kaul ji"), ("client Anil Kaul, wiring 5000", "Anil Kaul"),
    # Three words at most.
    ("Suno Anil Kumar Singh Sharma ji ke ghar wiring 5000", "Kumar Singh Sharma ji"),
    ("client Anil Kumar Singh Sharma, wiring 5000", "Anil Kumar Singh"),
])
def test_full_names(text, name):
    r = parse(text)
    assert r.slots["client_name"] == name
    assert [(o["item"], o["amount"]) for o in r.item_ops] == [("Wiring", 5000)]


@pytest.mark.parametrize("text,name", [
    # Speech-to-text writes some words with a capital letter for no reason.
    ("client Anil Sharma Abhi wiring 5000", "Anil Sharma"),
    ("Ramesh Bhai Wiring, total 5000", "Ramesh bhai"),
    ("client Anil jhoomar 5000", "Anil"), ("Suresh bhai jhoomar, wiring 5000", "Suresh bhai"),
    ("client अनिल बरामदे की वायरिंग 5000", "अनिल"), ("client रमेश बरामदे का काम 5000", "रमेश"),
    ("client रमेश तैयार है, वायरिंग 5000", "रमेश"), ("रमेश भाई नाराज है, वायरिंग 5000", "रमेश भाई"),
    ("रमेश भाई बरामदे की वायरिंग 5000", "रमेश भाई"), ("सुरेश भाई सुनो, वायरिंग 5000", "सुरेश भाई"),
])
def test_the_word_behind_a_name_is_no_part_of_it(text, name):
    assert parse(text).slots["client_name"] == name


@pytest.mark.parametrize("text", [
    "Haan ji, total 18000 kar do", "haan ji total 18000 kar do", "हाँ जी, टोटल 18000 कर दो",
    "Arre bhai total 18000 kar do", "सुनो भाई टोटल 18000 कर दो", "Namaste ji, total 18000 kar do",
    "Ram Ram ji, total 18000 kar do", "मान जाओ भाई टोटल 18000 कर दो",
    "Good Morning Sir, total 18000 kar do", "Jai Hind ji, total 18000 kar do",
    "मान जाइए सर, टोटल 18000 कर दो", "भगवान कसम साहब, टोटल 18000 कर दो",
    # Whoever is spoken to like this already has a deal, the open one.
    "Bilkul Ramesh ji, total 18000 kar do", "नमस्ते रमेश जी टोटल 18000 कर दो",
])
def test_polite_words_are_no_client(text):
    r = parse(text, V2, KNOWN)
    assert r.intent == "patch"
    assert r.slots["client_name"] == "Ramesh ji" and r.slots["current_total"] == 18000


@pytest.mark.parametrize("said", [
    "ne bola", "bola", "bolta hai", "bol raha hai", "keh raha tha", "chahta hai", "maang raha hai",
    "poochh raha tha", "maan gaya", "sochega", "sochegi", "sochenge", "abhi bola", "bahut pareshan hai", "khush hai",
    "raazi ho gaya", "ready hai", "jhagda kar raha hai", "said", "wants", "is happy, make",
    "shaam ko aaya,", "sochke bola", "baar baar bola", "neeche aaya tha,", "udhaar mein bola",
    "Delhi mein hai,", "dilli me hai,", "name plate lagana hai,",
    "kehta tha", "poochta tha", "naraaz hai", "wahi bola", "bada aadmi hai", "bill maanga",
    # Not in any list: what follows shows that it is no name.
    "dhamka raha hai", "postpone kiya", "bargain kar raha hai", "impatient ho gaya",
    # Capital letters at random, as speech-to-text writes them.
    "Maan Gaya", "Bahut Khush Hai,",
    "ने बोला", "बोल रहा है", "बोलता है", "कहता है", "चाहता है", "मांग रहा है", "मान गया", "सोचेगा",
    "अभी बोला", "बहुत परेशान है", "खुश है", "राज़ी हो गया", "रेडी है", "झगड़ा कर रहा है",
    "शाम को आया", "सोचकर बोला", "बार बार बोला", "yaad dila raha hai", "अलग बोल रहा है",
    "ka naam batana bhool gaya hai,", "ka naam yaad nahi hai,", "का नाम याद नहीं है",
])
def test_what_is_said_about_the_client_is_no_name(said):
    r = parse(f"client {said} total 18000 kar do", V2, KNOWN)
    assert r.intent == "patch"
    assert r.slots["client_name"] == "Ramesh ji" and r.slots["current_total"] == 18000


@pytest.mark.parametrize("text,name", [
    ("client Ramesh bol raha hai total 18000", "Ramesh"), ("client रमेश बोल रहा है टोटल 18000", "रमेश"),
    ("client Ramesh ne bola total 18000", "Ramesh"), ("client Ramesh gaya, total 18000", "Ramesh"),
    # First names that sound like an ordinary word.
    ("client Abhi Sharma, total 18000", "Abhi Sharma"), ("client Abhi ji, total 18000", "Abhi ji"),
    ("client Abhi, total 18000", "Abhi"), ("client Meera, total 18000", "Meera"),
    ("client Lata hai, total 18000", "Lata"), ("client Rakhi ne bola total 18000", "Rakhi"),
    ("client राखी, टोटल 18000", "राखी"), ("client दिया शर्मा, टोटल 18000", "दिया शर्मा"),
    ("client Reddy hai, total 18000", "Reddy"), ("client Negi bola total 18000", "Negi"),
    ("client Anil Rahi, total 18000", "Anil Rahi"), ("client shri ramesh, total 18000", "Shri"),
    ("client Suresh Jana, total 18000", "Suresh Jana"), ("name tag lagana, total 18000", None),
    ("naam Happy hai, total 18000", "Happy"), ("client रमेश खुश है, टोटल 18000", "रमेश"),
    # A capital letter that the next word doesn't have is there on purpose.
    ("client Amir hai, total 18000", "Amir"), ("client Happy bol raha hai total 18000", "Happy"),
    # "bh" is not "b": भागा, थोड़ी, सौदा and घणी are no reason to miss these.
    ("client bagga ji, total 18000", "Bagga ji"), ("client todi, total 18000", "Todi"),
    ("client sodha ne bola total 18000", "Sodha"), ("client thakkar, total 18000", "Thakkar"),
    ("client saeed bhai, total 18000", "Saeed bhai"), ("client amir, total 18000", "Amir"),
    ("naam abhi hai, total 18000", "Abhi"), ("नाम अभी शर्मा है, टोटल 18000", "अभी शर्मा"),
    ("client name Anil, total 18000", "Anil"), ("client ka name Anil hai", "Anil"),
    # Typed like a form.
    ("Client Name: Anil, total 18000", "Anil"), ("client - anil, total 18000", "Anil"),
    ("naam — Anil, total 18000", "Anil"), ("नाम: अनिल, टोटल 18000", "अनिल"),
    ("क्लाइंट – अनिल, टोटल 18000", "अनिल"), ("क्लाइंट नेम: अनिल, टोटल 18000", "अनिल"),
])
def test_a_name_behind_client_stays_a_name(text, name):
    assert parse(text).slots["client_name"] == name


@pytest.mark.parametrize("said,name", [
    ("Ramesh Das ji ke ghar painting", "Ramesh Das ji"), ("Ramesh Das ke ghar painting", "Ramesh Das"),
    ("Das ji, painting", "Das ji"), ("das ji ke ghar painting", "Das ji"),
    ("Das se baat hui, painting", "Das"), ("Anil Kumar Das ji ke ghar painting", "Anil Kumar Das ji"),
    ("Ramesh Das Gupta ji ke ghar painting", "Ramesh Das Gupta ji"),
    ("Ramesh Bhai Das ke ghar painting", "Ramesh Bhai Das"),
    ("client Ramesh Das, painting", "Ramesh Das"), ("client Ramesh Das painting", "Ramesh Das"),
    ("client Das painting", "Das"), ("client das, painting", "Das"), ("client das ne bola painting", "Das"),
    ("naam Das hai, painting", "Das"), ("naam Ramesh Das hai, painting", "Ramesh Das"),
    ("client ka naam das kar do, painting", "Das"), ("client Das Gupta painting", "Das Gupta"),
    ("Client Das Ne Bola Painting", "Das"), ("Client Ramesh Das Hai, Painting", "Ramesh Das"),
    ("Baijayant Panda ji ke ghar painting", "Baijayant Panda ji"), ("Sattar bhai ke ghar painting", "Sattar bhai"),
    ("Abdul Sattar ji, painting", "Abdul Sattar ji"),
    ("Ramesh Bais ji ke ghar painting", "Ramesh Bais ji"), ("Satra ji ke ghar painting", "Satra ji"),
    ("Pankaj Chauvan ji ke ghar painting", "Pankaj Chauvan ji"),
])
def test_a_number_word_can_be_a_surname(said, name):
    r = parse(f"{said}, total 7000")
    assert r.slots["client_name"] == name and r.slots["current_total"] == 7000


@pytest.mark.parametrize("work", [
    "छत", "दीवार", "गेट", "बिजली", "नल", "सीढ़ी", "सीढी", "गाड़ी", "एसी", "नाली", "बेसिन",
    "नई छत", "मेन गेट", "पानी की टंकी", "किचन की दीवार", "लोहे के गेट", "छत और दीवार",
    "दरवाजे", "पर्दे", "दीवारों", "सीढ़ियों", "सफाई", "वेल्डिंग", "वॉटरप्रूफिंग",
    "टाइल लगाने", "दीवार तोड़ने", "कपड़े सिलने", "पेंटर", "मिस्त्री", "अंदर", "नीचे",
    "मकान", "बिल्डिंग", "दो घंटे", "कितने", "आप", "यहाँ", "दोनों", "इस तरह", "अच्छी क्वालिटी",
])
def test_what_the_work_is_names_no_client(work):
    assert parse(f"{work} का काम, टोटल 9000").slots["client_name"] is None
    assert parse(f"{work} के काम का टोटल 9000").slots["client_name"] is None


@pytest.mark.parametrize("name", [
    "रमेश", "रमेश शर्मा", "अनिल कुमार शर्मा", "राज", "सोनी", "माली", "पूजा", "मूर्ति", "रमेश जी",
    "माने", "रमेश साने", "ढिल्लों", "हरप्रीत सिंग", "राजू पेंटर", "फिरोज मिस्त्री", "मिस्त्री जी",
    "स्कूल", "मंदिर",
])
def test_a_name_in_front_of_ka_kaam_is_the_client(name):
    assert parse(f"{name} का काम, टोटल 9000").slots["client_name"] == name


@pytest.mark.parametrize("text,name", [
    ("रमेश की छत का काम", "रमेश"), ("रमेश का छत का काम", "रमेश"), ("रमेश के मेन गेट का काम", "रमेश"),
    ("रमेश शर्मा की नई छत का काम", "रमेश शर्मा"), ("रमेश की नई छत और दीवार का काम", "रमेश"),
    ("कल रमेश जी की छत का काम", "रमेश जी"), ("kal Ramesh ji ki chhat ka kaam", "Ramesh ji"),
    ("रमेश के दो कमरों का काम", "रमेश"), ("रमेश के किचन का काम", "रमेश"),
    ("रमेश के ऊपर वाले कमरे का काम", "रमेश"), ("रमेश के सब कमरों का काम", "रमेश"),
    ("रमेश के मकान का काम", "रमेश"), ("रमेश के यहाँ का काम", "रमेश"), ("रमेश के यहाँ छत का काम", "रमेश"),
    ("रमेश का बाकी का काम", "रमेश"), ("kal Ramesh ji ka baki ka kaam", "Ramesh ji"),
    ("रमेश के होटल का काम", "रमेश"), ("होटल का काम", "होटल"),
    ("रमेश के होटल की छत का काम", "रमेश"), ("रमेश के बेटे का काम", "रमेश"), ("कानपुर के रमेश का काम", "रमेश"),
    ("कल रमेश जी की पेंटिंग का काम", "रमेश जी"), ("kal Ramesh ji ka painting ka kaam", "Ramesh ji"),
    ("रमेश के किचन में नल का काम", "रमेश"), ("रमेश के लिए छत का काम", "रमेश"),
    # A floor, a brand or a factory can't be told from a name here, so only "ji" makes it one.
    ("पहले माले की पेंटिंग का काम", None), ("हैवेल्स की वायरिंग का काम", None), ("फैक्ट्री की पेंटिंग का काम", None),
    ("पहले माले की छत का काम", None), ("हैवेल्स के तार का काम", None), ("दो बीएचके की छत का काम", None),
    ("कानपुर के रमेश जी का काम", "रमेश जी"), ("रमेश के भाई का काम", "रमेश"),
    ("पेट्रोल का खर्चा अलग है छत का काम", None), ("तूफान के बाद छत का काम", None),
    ("वजन के हिसाब से छत का काम", None), ("Ramesh ka painting ka kaam", None),
    ("मुंबई की गाड़ी पकड़ कर जल्दी वापस आओ छत का काम", None),
    ("छत का काम रमेश के यहाँ", "रमेश"), ("chhat ka kaam Ramesh ji ke yahan", "Ramesh ji"),
    ("छत का काम रमेश के यहां", "रमेश"), ("chhat ka kaam Ramesh ji ke yahaan", "Ramesh ji"),
    ("chhat ka kaam Ramesh ke yahan", None), ("chhat ka kaam Ramesh ke yahaan", None),
    ("किसी के यहाँ छत का काम", None), ("आप के यहाँ छत का काम", None),
    ("client रमेश शर्मा की छत का काम", "रमेश शर्मा"), ("client रमेश नाली की सफाई का काम", "रमेश"),
    ("महेश भाई पटेल का सीलिंग का काम", "महेश भाई पटेल"),
    ("Mahesh Bhai Patel ka painting ka kaam", "Mahesh Bhai Patel"),
    ("राजू पेंटर की छत का काम", "राजू पेंटर"), ("स्कूल की छत का काम", "स्कूल"),
    ("पानी की टंकी का काम", None), ("टीन की छत का काम", None), ("नीचे की दीवार का काम", None),
    ("रमेश की, छत का काम", None), ("Ramesh ki chhat ka kaam", None),
])
def test_whose_roof_it_is(text, name):
    assert parse(f"{text}, टोटल 9000").slots["client_name"] == name


@pytest.mark.parametrize("text,items", [
    ("छत का काम 3000", [("छत का काम", 3000)]), ("chhat ka kaam 3000", [("Chhat ka kaam", 3000)]),
    ("नई छत का काम 3000", [("नई छत का काम", 3000)]), ("छत के काम के 3000", [("छत के काम", 3000)]),
    ("छत का काम भी जोड़ दो 3000", [("छत का काम", 3000)]),
    ("किचन का काम 3000", [("Kitchen ka kaam", 3000)]), ("gate ka kaam 3000", [("Gate ka kaam", 3000)]),
    ("दीवार तोड़ने का काम 3000", [("दीवार तोड़ने का काम", 3000)]),
    ("रमेश की छत का काम 3000", [("छत का काम", 3000)]), ("रमेश के लिए छत का काम 3000", [("छत का काम", 3000)]),
    ("Ramesh ji ke liye chhat ka kaam 3000", [("Chhat ka kaam", 3000)]),
    ("छत का काम 3000 और गेट का काम 2000", [("छत का काम", 3000), ("गेट का काम", 2000)]),
    ("छत का काम 3000 और पेंटिंग 2000", [("छत का काम", 3000), ("Painting", 2000)]),
    ("टाइल लगाने का काम 3000", [("Tile", 3000)]),
    ("marammat ka kaam 3000", [("Marammat ka kaam", 3000)]), ("pankhe ka kaam 3000", [("Pankhe ka kaam", 3000)]),
    ("sajawat ka kaam 3000", [("Sajawat ka kaam", 3000)]),
    # पंप, खंभा, बैंड, लंच and पेंटिंग in their other spelling
    ("पम्प का काम 3000", [("पम्प का काम", 3000)]), ("खम्भे का काम 3000", [("खम्भे का काम", 3000)]),
    ("बैण्ड का काम 3000", [("बैण्ड का काम", 3000)]), ("लन्च का काम 3000", [("लन्च का काम", 3000)]),
    ("पेन्टिंग 3000", [("Painting", 3000)]),
    # These say nothing about the work.
    ("रमेश जी के मकान का काम, पेंटिंग 3000", [("Painting", 3000)]), ("घर का काम, पेंटिंग 3000", [("Painting", 3000)]),
    ("दो घंटे का काम, पेंटिंग 3000", [("Painting", 3000)]), ("आप का काम, पेंटिंग 3000", [("Painting", 3000)]),
    ("Verma ka kaam, painting 3000", [("Painting", 3000)]), ("kitne ka kaam hai, painting 3000", [("Painting", 3000)]),
    ("do mahine ka kaam, painting 3000", [("Painting", 3000)]),
])
def test_ka_kaam_is_a_work_item(text, items):
    assert [(op["item"], op["amount"]) for op in parse(text).item_ops] == items


@pytest.mark.parametrize("text,name,total", [
    ("client das hazar dega", None, 10000), ("client Das hazar dega", None, 10000),
    ("client das fan chahiye, total 9000", None, 9000), ("Client Das Fan Chahiye, Total 9000", None, 9000),
    ("client Ramesh das hazar dega", "Ramesh", 10000), ("Client Ramesh Das Hazar Dega", "Ramesh", 10000),
    ("client Ramesh Das rupaye kam karo, total 9000", "Ramesh", 9000),
    ("client bees hazar dega", None, 20000), ("client das log, total 9000", None, 9000),
    ("Client Das Din Baad Aayega, Total 9000", None, 9000),
    ("Client Ramesh Das Din Baad Aayega, Total 9000", "Ramesh", 9000),
    ("Client Sirf Das Hazar Dega", None, 10000), ("Client Abhi Das Hazar Dega", None, 10000),
    ("das bhai aayenge, total 9000", None, 9000), ("nahi, das ji, total 9000", None, 9000),
    ("दस जी के घर पेंटिंग, टोटल 9000", None, 9000), ("क्लाइंट दस, टोटल 9000", None, 9000),
    ("क्लाइंट रमेश दस, टोटल 9000", "रमेश", 9000),
    ("total das hazar sir", None, 10000), ("Ramesh ji ke ghar das fan, total 9000", "Ramesh ji", 9000),
])
def test_a_number_word_in_an_amount_is_no_surname(text, name, total):
    r = parse(text)
    assert r.slots["client_name"] == name and r.slots["current_total"] == total


@pytest.mark.parametrize("place", ["flat number", "makan nambar", "sector", "block", "flat", "plot",
                                   "gali", "ward", "room"])
def test_a_number_in_an_address_is_no_surname(place):
    for text in (f"{place} das ke ghar painting", f"{place} Das ke ghar painting"):
        assert parse(text).slots["client_name"] is None
        assert parse(text.title()).slots["client_name"] is None


@pytest.mark.parametrize("text,name", [
    ("डॉक्टर साहब के घर वायरिंग 5000", "डॉक्टर साहब"), ("Doctor sahab, wiring 5000", "Doctor sahab"),
    ("पंडित जी, वायरिंग 5000", "पंडित जी"),
])
def test_a_title_can_stand_for_the_client(text, name):
    assert parse(text).slots["client_name"] == name


# ---------------------------------------------------------------------------
# Devanagari input
# ---------------------------------------------------------------------------

def test_devanagari_new_deal():
    r = parse("रमेश जी के घर का काम — वायरिंग और पंखा फिटिंग, टोटल पंद्रह हज़ार, "
              "एडवांस पाँच हज़ार परसों तक")
    assert r.intent == "new_deal"
    assert r.slots["client_name"] == "रमेश जी"
    assert [o["item"] for o in r.item_ops] == ["Wiring", "Pankha fitting"]
    assert r.slots["current_total"] == 15000
    assert r.slots["advance_due"] == 5000
    assert r.slots["advance_due_by"]["display"] == "Sun, 29 Nov 2026"
    assert any(t.startswith("devanagari:") for t in r.trace)


def test_devanagari_patch_and_digits():
    r = parse("नहीं, टोटल अठारह हज़ार कर दो", V2, KNOWN)
    assert r.intent == "patch" and r.slots["current_total"] == 18000
    r = parse("टोटल १८,५०० होगा, एडवांस कल शाम तक", V2, KNOWN)
    assert r.slots["current_total"] == 18500
    assert r.slots["advance_due_by"]["display"] == "Sat, 28 Nov 2026, shaam"


@pytest.mark.parametrize("text,name", [
    ("रमेश शर्मा जी के घर वायरिंग 5000", "रमेश शर्मा जी"),
    ("कल रमेश शर्मा के घर वायरिंग 5000", "रमेश शर्मा"),
    ("रमेश शर्मा जी से बात हुई, वायरिंग 5000", "रमेश शर्मा जी"),
    ("client रमेश शर्मा जी वायरिंग 5000", "रमेश शर्मा जी"),
    ("क्लाइंट रमेश शर्मा के घर वायरिंग 5000", "रमेश शर्मा"),
    ("client रमेश शर्मा, वायरिंग 5000", "रमेश शर्मा"),
    ("नाम रमेश शर्मा है", "रमेश शर्मा"),
    ("वायरिंग 5000, client रमेश शर्मा", "रमेश शर्मा"),
    ("रमेश शर्मा जी वायरिंग 5000", "रमेश शर्मा जी"),
    ("कल अनिल कुमार शर्मा जी के घर वायरिंग 5000", "अनिल कुमार शर्मा जी"),
    ("अनिल कुमार शर्मा जी से बात हुई, वायरिंग 5000", "अनिल कुमार शर्मा जी"),
    ("अनिल कुमार शर्मा जी वायरिंग 5000", "अनिल कुमार शर्मा जी"),
    ("client अनिल कुमार शर्मा, वायरिंग 5000", "अनिल कुमार शर्मा"),
    ("नाम अनिल कुमार शर्मा है", "अनिल कुमार शर्मा"),
    ("रमेश भाई पटेल के घर वायरिंग 5000", "रमेश भाई पटेल"),
    # A word that only stands in front of the name or behind it is not part of it.
    ("हमारे रमेश जी के घर वायरिंग 5000", "रमेश जी"),
    ("अरे सुनो रमेश जी के घर वायरिंग 5000", "रमेश जी"),
    ("सुरेश ने रमेश जी के घर वायरिंग 5000", "रमेश जी"),
    ("शायद रमेश शर्मा जी के घर वायरिंग 5000", "रमेश शर्मा जी"),
    ("डॉक्टर रमेश शर्मा जी के घर वायरिंग 5000", "रमेश शर्मा जी"),
    ("डॉक्टर शर्मा जी के घर वायरिंग 5000", "डॉक्टर शर्मा जी"),
    ("अरे सुरेश भाई रमेश जी के घर वायरिंग 5000", "रमेश जी"),
    ("अरे सुरेश भाई रमेश साहब के घर वायरिंग 5000", "रमेश साहब"),
    ("client रमेश छत की वायरिंग 5000", "रमेश"),
    ("client रमेश छत का काम 5000", "रमेश"),
])
def test_full_names_in_devanagari(text, name):
    assert parse(text).slots["client_name"] == name


# ---------------------------------------------------------------------------
# Intent order (5.7)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,intent", [
    ("undo", "undo"), ("Undo last change", "undo"), ("pehle jaisa kar do", "undo"),
    ("wapas karo", "undo"), ("redo", "redo"), ("phir se lagao", "redo"),
])
def test_undo_redo_first(text, intent):
    # Undo/redo wins even with an active deal and even with no deal.
    assert detect_intent(text, V2, KNOWN, TODAY) == intent
    assert detect_intent(text, None, (), TODAY) == intent


def test_intent_no_active_deal_is_new_deal():
    assert detect_intent("total 18,000 kar do", None, (), TODAY) == "new_deal"


def test_intent_unknown_client_is_new_deal():
    r = parse("Suresh ji ke ghar ka kaam, painting, total 8000", V2, KNOWN)
    assert r.intent == "new_deal"
    assert r.slots["client_match"] is None


def test_intent_known_client_phonetic_match():
    r = parse("Rameshh ji ke ghar ka kaam, total 19000 kar do", V2, KNOWN)
    assert r.slots["client_match"] == "Ramesh ji"
    assert r.intent == "patch"


def test_intent_items_before_patch():
    r = parse("geyser installation bhi, total 21000", V2, KNOWN)
    assert r.intent == "scope_change"
    assert r.item_ops[0]["item"] == "Geyser installation"


def test_intent_implicit_new_trade_noun_is_scope_change():
    assert detect_intent("painting 4000", V2, KNOWN, TODAY) == "scope_change"


def test_nahi_prefers_patch_over_implicit_items():
    r = parse("nahi, total 16,000 kar do, painting", V2, KNOWN)
    assert r.intent == "patch"
    assert r.item_ops == []
    assert any("prefers patch" in t for t in r.trace)


def test_intent_patch_and_no_change():
    assert detect_intent("deadline agle somwar", V2, KNOWN, TODAY) == "patch"
    r = parse("kuch samajh nahi aaya", V2, KNOWN)
    assert r.intent == "no_change"
    assert r.warnings == ["NOTHING_UNDERSTOOD"]
    assert parse("", V2, KNOWN).intent == "no_change"


def test_detect_intent_accepts_result():
    r = parse(DEMO_3, V2, KNOWN)
    assert isinstance(r, ParseResult) and detect_intent(r) == "patch"


def test_trace_present_for_every_rule():
    r = parse(DEMO_2, V1, KNOWN)
    joined = " | ".join(r.trace)
    for fragment in ("normalize:", "client:", "amount 15000", "amount 18500", "amount 5000",
                     "date 'kal sham'", "item + 'Balcony ki wiring'", "patch ops:", "intent:"):
        assert fragment in joined
    assert r.to_dict()["intent"] == "scope_change"


# ---------------------------------------------------------------------------
# Real speech-to-text transcripts from a user session (devices, "sahi karna", mishearings)
# ---------------------------------------------------------------------------

def items_of(r):
    return [(o["op"], o["item"], o.get("amount")) for o in r.item_ops]


@pytest.mark.parametrize("text,item", [
    ("TV sahi karna", "TV repair"),
    ("Ghar Ki TV Sahi Kahana Advance 15,000.", "Ghar ki TV repair"),
    ("Yami Ji ke ghar ka kaam TV Sahi karna.", "TV repair"),
    ("laptop theek karna hai", "Laptop repair"),
    ("Repair laptop.", "Repair laptop"),
    ("fridge ki servicing", "Fridge ki servicing"),
    ("टीवी सही करना", "TV repair"),
    ("लैपटॉप सही करना", "Laptop repair"),
    ("Client ka naam vamish kaam Ki list laiten lagaana", "Lights"),
])
def test_device_and_repair_items(text, item):
    r = parse(text)
    assert r.intent == "new_deal"
    assert r.item_ops and r.item_ops[0]["item"] == item


def test_real_session_amounts():
    r = parse("Ghar Ki TV Sahi Kahana Advance 15,000.")
    assert r.slots["advance_due"] == 15000
    r = parse("laptop sahi karna, advance 500")
    assert items_of(r) == [("add", "Laptop repair", None)] and r.slots["advance_due"] == 500
    r = parse("लैपटॉप सही करना 2000 रुपये")
    assert items_of(r) == [("add", "Laptop repair", 2000)]
    r = parse("laptop sahi karna, 2000 rupaye")        # amount in its own clause
    assert items_of(r) == [("add", "Laptop repair", 2000)]
    r = parse("2000 rupaye")                           # nothing else: it is the total
    assert r.slots["current_total"] == 2000
    r = parse("Kaam TV se he karna tote panda sau advance paanch sau deadline.")
    assert r.slots["current_total"] == 1500 and r.slots["advance_due"] == 500


def test_real_session_with_active_deal():
    active = {"client_name": "Yami Ji", "work_items": [], "previous_total": None,
              "current_total": 1500, "advance_due": 500, "deadline": "", "missing_fields": []}
    r = parse("laptop bhi sahi karna hai 3000", active, ["Yami Ji"])
    assert r.intent == "scope_change"
    assert items_of(r) == [("add", "Laptop repair", 3000)]
    r = parse("Kaam TV Sahi kahana total pandrah sau.", active, ["Yami Ji"])
    assert r.slots["current_total"] == 1500
