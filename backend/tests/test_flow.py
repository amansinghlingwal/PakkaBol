"""End-to-end via FastAPI TestClient on a temp DB."""

import sqlite3
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from backend.engine import DEMO_PRESETS
from backend.main import create_app
from backend.render import format_inr, to_hindi_words, to_roman_words
from backend.store import GENESIS_HASH, compute_hash

TODAY = "2026-11-27T10:00:00+05:30"
OFFLINE_LABEL = "Running in Offline Deterministic Mode (Optional LLM key not set)"

V1_STATE = {
    "client_name": "Ramesh ji",
    "work_items": [
        {"item": "Poore ghar ki wiring", "status": "added", "delta_amount": 0},
        {"item": "3 fan fitting", "status": "added", "delta_amount": 0},
    ],
    "previous_total": None, "current_total": 15000, "advance_due": 5000,
    "deadline": "", "missing_fields": ["deadline"],
}
V2_STATE = {
    "client_name": "Ramesh ji",
    "work_items": [
        {"item": "Poore ghar ki wiring", "status": "unchanged", "delta_amount": 0},
        {"item": "3 fan fitting", "status": "unchanged", "delta_amount": 0},
        {"item": "Balcony ki wiring", "status": "added", "delta_amount": 3500},
    ],
    "previous_total": 15000, "current_total": 18500, "advance_due": 5000,
    "deadline": "", "missing_fields": ["deadline"],
}
V2R1_STATE = {
    **V2_STATE,
    "work_items": [
        {"item": "Poore ghar ki wiring", "status": "unchanged", "delta_amount": 0},
        {"item": "3 fan fitting", "status": "unchanged", "delta_amount": 0},
        {"item": "Balcony ki wiring", "status": "added", "delta_amount": 3000},
    ],
    "current_total": 18000,
}


@pytest.fixture()
def db_path(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return str(tmp_path / "test.db")


@pytest.fixture()
def client(db_path):
    with TestClient(create_app(db_path)) as c:
        yield c


def post(client, transcript, deal_id=None, **extra):
    r = client.post("/api/parse-commitment",
                    json={"transcript": transcript, "deal_id": deal_id, "today": TODAY, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def preset(n):
    return DEMO_PRESETS[n]["transcript"]


def verify_chain(db_path, deal_id):
    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT state_json, aux_json, prev_hash, hash FROM events "
                        "WHERE deal_id = ? ORDER BY id", (deal_id,)).fetchall()
    conn.close()
    import json
    prev = GENESIS_HASH
    for state_json, aux_json, prev_hash, digest in rows:
        assert prev_hash == prev
        assert compute_hash(prev, json.loads(state_json), json.loads(aux_json)) == digest
        prev = digest
    return len(rows)


def test_health_offline_label(client):
    r = client.get("/api/health").json()
    assert r == {"status": "ok", "mode": "offline_deterministic", "mode_label": OFFLINE_LABEL}


def test_demo_presets(client):
    r = client.get("/api/demo").json()
    assert [p["label_hi"] for p in r] == ["① Pehla Quote", "② Kaam Badha", "③ Rate Sudhaar"]
    assert r[2]["transcript"] == "Nahi, total 18,000 kar do."


def test_three_presets_undo_redo_export_and_chain(client, db_path):
    # ① Initial quote
    r1 = post(client, preset(0))
    deal = r1["deal_id"]
    assert deal.startswith("d_") and len(deal) == 8
    assert (r1["intent"], r1["version"], r1["revision"]) == ("new_deal", 1, 0)
    assert r1["parser_mode"] == "offline_deterministic"
    assert r1["state"] == V1_STATE
    assert r1["aux"]["advance_due_by"]["display"] == "Sun, 29 Nov 2026"
    assert r1["baseline"] is None and r1["changes"] == []
    assert r1["export"]["ref"].startswith("PB-")

    # ② Mid-job scope addition
    r2 = post(client, preset(1), deal)
    assert r2["deal_id"] == deal
    assert (r2["intent"], r2["version"], r2["revision"]) == ("scope_change", 2, 0)
    assert r2["state"] == V2_STATE
    assert r2["aux"]["advance_due_by"]["display"] == "Sat, 28 Nov 2026, shaam"
    assert r2["aux"]["item_amount_derived"] == {"Balcony ki wiring": True}
    assert r2["baseline"] == V1_STATE
    assert {"field": "current_total", "old": 15000, "new": 18500} in r2["changes"]
    assert {"field": "advance_due_by", "old": "Sun, 29 Nov 2026",
            "new": "Sat, 28 Nov 2026, shaam"} in r2["changes"]
    assert r2["warnings"] == []
    receipt2 = r2["export"]["receipt_text"]
    assert "• Balcony ki wiring / बालकनी की वायरिंग — ➕ ₹3,500 (naya / new)" in receipt2
    assert "Kul / कुल: ~₹15,000~ → *₹18,500*" in receipt2

    # ③ Voice price correction
    r3 = post(client, preset(2), deal)
    assert (r3["intent"], r3["version"], r3["revision"]) == ("patch", 2, 1)
    assert r3["state"] == V2R1_STATE
    assert r3["aux"]["advance_due_by"]["display"] == "Sat, 28 Nov 2026, shaam"
    assert r3["baseline"] == V1_STATE
    assert "Kul / कुल: ~₹15,000~ → *₹18,000*" in r3["export"]["receipt_text"]
    rb = r3["readback"]
    assert "अठारह हज़ार" in rb["tts_text"] and "atharah hazaar" in rb["display_text"]
    assert len(rb["tts_text"].split()) <= 35
    assert rb["tts_text"].endswith("क्या यह सही है?")
    assert r3["can_undo"] and not r3["can_redo"]

    # Undo: V2/r1 -> V2/r0 -> V1; redo forward.
    u1 = post(client, "Undo last change", deal)
    assert (u1["intent"], u1["version"], u1["revision"]) == ("undo", 2, 0)
    assert u1["state"] == V2_STATE and u1["can_redo"]
    u2 = client.post(f"/api/deals/{deal}/undo").json()
    assert (u2["version"], u2["revision"]) == (1, 0)
    assert u2["state"] == V1_STATE
    rd = post(client, "redo", deal)
    assert (rd["version"], rd["revision"]) == (2, 0) and rd["state"] == V2_STATE
    rd2 = client.post(f"/api/deals/{deal}/redo").json()
    assert (rd2["version"], rd2["revision"]) == (2, 1) and rd2["state"] == V2R1_STATE
    assert not rd2["can_redo"]
    assert [h["undone"] for h in rd2["history"]] == [False, False, False]

    # Export
    ex = client.get(f"/api/deals/{deal}/export").json()
    assert ex["wa_url"].startswith("https://wa.me/?text=")
    decoded = urllib.parse.unquote(ex["wa_url"].split("?text=", 1)[1])
    assert decoded == ex["receipt_text"]
    assert "₹18,000" in decoded and ex["ref"] in decoded
    assert ex["ref"] == rd2["export"]["ref"]
    with_phone = client.post(f"/api/deals/{deal}/export",
                             json={"client_phone": "98765 43210"}).json()
    assert with_phone["wa_url"].startswith("https://wa.me/919876543210?text=")

    # Hash chain recomputes from the raw rows.
    assert verify_chain(db_path, deal) == 3
    assert client.app.state.engine().store.verify_chain(deal)

    # Other routes
    deals = client.get("/api/deals").json()
    assert deals[0]["deal_id"] == deal and deals[0]["current_total"] == 18000
    assert deals[0]["version"] == 2 and deals[0]["client_name"] == "Ramesh ji"
    assert client.get(f"/api/deals/{deal}").json()["state"] == V2R1_STATE
    assert client.get(f"/api/deals/{deal}/readback").json()["lang"] == "hi-IN"


def test_new_event_after_undo_truncates_history(client, db_path):
    deal = post(client, preset(0))["deal_id"]
    post(client, preset(1), deal)
    post(client, "undo", deal)
    r = post(client, "advance nahi", deal)
    assert (r["intent"], r["version"], r["revision"]) == ("patch", 1, 1)
    assert r["state"]["advance_due"] == 0 and not r["can_redo"]
    assert [h["intent"] for h in r["history"]] == ["new_deal", "patch"]
    assert verify_chain(db_path, deal) == 2


def test_undo_only_event_returns_empty_state(client):
    deal = post(client, preset(0))["deal_id"]
    r = client.post(f"/api/deals/{deal}/undo").json()
    assert r["state"] is None and r["version"] == 0 and not r["can_undo"] and r["can_redo"]
    r = client.post(f"/api/deals/{deal}/undo").json()
    assert r["warnings"][0]["code"] == "NOTHING_TO_UNDO"


def test_implied_baseline_without_deal(client):
    r = post(client, preset(1))
    assert (r["intent"], r["version"]) == ("scope_change", 2)
    assert r["baseline"]["work_items"] == [
        {"item": "Pehle ka kaam", "status": "unchanged", "delta_amount": 0}]
    assert r["state"]["work_items"][-1] == {"item": "Balcony ki wiring", "status": "added",
                                             "delta_amount": 3500}
    assert r["state"]["previous_total"] == 15000 and r["state"]["current_total"] == 18500
    assert [h["intent"] for h in r["history"]] == ["implied_baseline", "scope_change"]


def test_no_change_and_errors(client):
    deal = post(client, preset(0))["deal_id"]
    r = post(client, "kuch samajh nahi aaya", deal)
    assert r["intent"] == "no_change" and r["state"] == V1_STATE
    assert r["warnings"][0]["code"] == "NOTHING_UNDERSTOOD"
    for body in ({"transcript": ""}, {"transcript": "   "}, {}):
        e = client.post("/api/parse-commitment", json=body)
        assert e.status_code == 422
        assert e.json()["error"]["code"] == "EMPTY_TRANSCRIPT"
    e = client.post("/api/parse-commitment", json={"transcript": "x" * 2001})
    assert e.status_code == 422
    e = client.post("/api/parse-commitment", json={"transcript": "total 5000", "deal_id": "d_nope00"})
    assert e.status_code == 404 and e.json()["error"]["code"] == "DEAL_NOT_FOUND"
    assert client.get("/api/deals/d_nope00").status_code == 404


def test_warnings_scope_and_patch(client):
    deal = post(client, preset(0))["deal_id"]
    r = post(client, "Ramesh ji ke ghar ka kaam, pehle 14,000 bola tha, ab kitchen ki wiring "
                     "bhi add karni hai, total 18,000", deal)
    codes = [w["code"] for w in r["warnings"]]
    assert "BASELINE_MISMATCH" in codes
    assert r["state"]["previous_total"] == 15000
    assert r["state"]["work_items"][-1]["delta_amount"] == 3000
    r = post(client, "advance 25000 kar do", deal)
    assert "ADVANCE_EXCEEDS_TOTAL" in [w["code"] for w in r["warnings"]]
    r = post(client, "painting aur tile ka kaam bhi add karo, total 30000", deal)
    assert "DELTA_UNATTRIBUTED" in [w["code"] for w in r["warnings"]]
    assert "Kul badlav / कुल बदलाव: +₹12,000" in r["export"]["receipt_text"]


def test_known_client_switches_deal(client):
    d1 = post(client, preset(0))["deal_id"]
    d2 = post(client, "Suresh ji ki dukaan ka kaam, painting, total 8000")["deal_id"]
    assert d2 != d1
    r = post(client, "Rameshh ji ke ghar ka kaam, total 16000 kar do", d2)
    assert r["deal_id"] == d1 and r["state"]["current_total"] == 16000


def totals(client):
    return {d["client_name"]: d["current_total"] for d in client.get("/api/deals").json()}


@pytest.mark.parametrize("surname", ["", " शर्मा"])
def test_clients_in_hindi_letters_are_told_apart(client, surname):
    ramesh = post(client, f"रमेश{surname} जी के घर वायरिंग, टोटल 15000")["deal_id"]
    suresh = post(client, f"सुरेश{surname} जी के घर पेंटिंग, टोटल 9000", ramesh)
    assert suresh["intent"] == "new_deal"
    assert totals(client) == {f"रमेश{surname} जी": 15000, f"सुरेश{surname} जी": 9000}
    r = post(client, f"रमेश{surname} भाई के घर का काम, टोटल 16000 कर दो", suresh["deal_id"])
    assert r["deal_id"] == ramesh
    assert totals(client) == {f"रमेश{surname} जी": 16000, f"सुरेश{surname} जी": 9000}


def test_work_for_das_leaves_the_open_deal_alone(client):
    suresh = post(client, "Suresh ji ke ghar wiring, total 20000")["deal_id"]
    das = post(client, "Ramesh Das ji ke ghar painting 7000", suresh)
    assert das["intent"] == "new_deal"
    assert totals(client) == {"Suresh ji": 20000, "Ramesh Das ji": 7000}
    assert post(client, "रमेश दास जी के घर टोटल 9000", suresh)["deal_id"] == das["deal_id"]


@pytest.mark.parametrize("text,total", [
    ("छत का काम टोटल 9000", 9000), ("छत के काम का टोटल 9000", 9000), ("बिजली का काम, टोटल 25000", 25000),
    ("छत का काम भी जोड़ दो 3000", 23000), ("छत का काम भी जोड़ दो, 3000", 23000), ("छत का काम 3000", 23000),
    ("3000 का छत का काम भी जोड़ दो", 23000), ("छत का काम 3000 एक्स्ट्रा", 23000),
    ("chhat ka kaam bhi jod do 3000", 23000), ("deewar todne ka kaam bhi jod do 3000", 23000),
    ("welding ka kaam bhi jod do 3000", 23000), ("किचन का काम भी जोड़ दो 3000", 23000),
    ("दीवार तोड़ने का काम भी है, 3000", 23000), ("नीचे का काम भी जोड़ दो 3000", 23000),
    ("छत का काम, एडवांस 2000", 20000), ("छत का काम हटा दो", 20000), ("आप का काम टोटल 9000", 9000),
])
def test_roof_work_goes_into_the_open_deal(client, text, total):
    suresh = post(client, "Suresh ji ke ghar wiring, total 20000")["deal_id"]
    assert post(client, text, suresh)["deal_id"] == suresh
    assert totals(client) == {"Suresh ji": total}


@pytest.mark.parametrize("text,name", [
    ("रमेश की छत का काम टोटल 9000", "रमेश"), ("रमेश का छत का काम 9000", "रमेश"),
    ("रमेश का काम टोटल 9000", "रमेश"), ("कल रमेश जी की छत का काम टोटल 9000", "रमेश जी"),
])
def test_work_for_ramesh_leaves_the_open_deal_alone(client, text, name):
    suresh = post(client, "Suresh ji ke ghar wiring, total 20000")["deal_id"]
    assert post(client, text, suresh)["intent"] == "new_deal"
    assert totals(client) == {"Suresh ji": 20000, name: 9000}


def test_roof_work_can_be_changed_and_taken_away_again(client):
    deal = post(client, "Suresh ji ke ghar wiring, total 20000")["deal_id"]
    post(client, "छत का काम 3000", deal)
    r = post(client, "गद्दे का काम 1000", deal)
    assert [it["item"] for it in r["state"]["work_items"]] == ["Wiring", "छत का काम", "गद्दे का काम"]
    assert r["state"]["current_total"] == 24000
    r = post(client, "गेट का काम 2000", deal)               # a gate sounds a bit like a mattress
    assert [it["item"] for it in r["state"]["work_items"]] == ["Wiring", "छत का काम", "गद्दे का काम", "गेट का काम"]
    r = post(client, "chhat ka kaam hata do", deal)         # said in Hindi, taken away in Roman
    assert r["state"]["current_total"] == 23000
    assert {it["item"]: it["status"] for it in r["state"]["work_items"]}["छत का काम"] == "removed"


def test_a_tap_is_no_drain(client):
    deal = post(client, "Suresh ji ke ghar wiring, total 20000")["deal_id"]
    post(client, "नल का काम 3000", deal)
    r = post(client, "नाली का काम 2000", deal)
    assert [it["item"] for it in r["state"]["work_items"]] == ["Wiring", "नल का काम", "नाली का काम"]
    assert r["state"]["current_total"] == 25000


def test_the_polish_goes_and_the_tiles_stay(client):
    deal = post(client, "Ramesh ji ke ghar tile fitting 5000, tile polish 3000")["deal_id"]
    r = post(client, "tile polish hata do", deal)
    assert [it["item"] for it in r["state"]["work_items"] if it["status"] == "removed"] == ["Tile polish"]


def test_balcony_work_still_means_the_balcony_wiring(client):
    deal = post(client, "Ramesh ji ke ghar painting 5000, balcony ki wiring 3000")["deal_id"]
    r = post(client, "balcony ka kaam hata do", deal)
    assert {it["item"]: it["status"] for it in r["state"]["work_items"]}["Balcony ki wiring"] == "removed"


@pytest.mark.parametrize("text,total", [
    ("client Anil, wiring 5000", 5000), ("client Anil ne bola total 18000 kar do", 18000),
    ("naam Anil hai, total 5000", 5000), ("client Anil, wiring", None),
    ("client Anil ne mana kiya", None), ("client: Anil, wiring 5000", 5000),
])
def test_work_for_another_client_leaves_the_open_deal_alone(client, text, total):
    suresh = post(client, "Suresh ji ke ghar wiring, total 20000")["deal_id"]
    r = post(client, text, suresh)
    assert r["intent"] == "new_deal" and r["deal_id"] != suresh
    assert totals(client) == {"Suresh ji": 20000, "Anil": total}


@pytest.mark.parametrize("text,total", [
    ("client Anil", 20000), ("client ka naam Anil hai", 20000), ("इसका client Anil कर दो", 20000),
    ("client Anil hai, Suresh ji nahi", 20000), ("haan bhai, client Anil hai", 20000),
    ("client ka sahi naam Anil hai", 20000), ("client Anil hona chahiye tha", 20000),
    ("nahi, client Anil hai, total 18000", 18000), ("nahi, client Anil hai yahan, total 18000", 18000),
])
def test_client_of_the_open_deal_can_be_corrected(client, text, total):
    deal = post(client, "Suresh ji ke ghar wiring, total 20000")["deal_id"]
    assert post(client, text, deal)["deal_id"] == deal
    assert totals(client) == {"Anil": total}


def test_open_deal_without_a_client_takes_the_first_one_named(client):
    deal = post(client, "wiring, total 20000")["deal_id"]
    assert post(client, "client Anil, advance 5000", deal)["deal_id"] == deal
    assert totals(client) == {"Anil": 20000}


@pytest.mark.parametrize("one,other", [
    ("Anil Kumar Sharma", "Sunil Kumar Sharma"), ("अनिल कुमार शर्मा", "सुनील कुमार शर्मा"),
    ("Narendra Kumar Sharma", "Harendra Kumar Sharma"), ("Ramesh Bhai Patel", "Ramesh Bhai Shah"),
])
def test_clients_that_share_two_of_three_names_are_told_apart(client, one, other):
    first = post(client, f"{one} ke ghar wiring, total 15000")["deal_id"]
    second = post(client, f"{other} ke ghar painting, total 9000", first)
    assert second["intent"] == "new_deal"
    r = post(client, f"{one} ke ghar ka kaam, total 16000 kar do", second["deal_id"])
    assert r["deal_id"] == first
    assert totals(client) == {one: 16000, other: 9000}


@pytest.mark.parametrize("name", ["Suresh ji ke ghar", "सुरेश जी के घर"])
def test_new_client_with_the_same_work_as_the_open_deal(client, name):
    ramesh = post(client, "Ramesh ji ke ghar wiring 5000, tile 3000")["deal_id"]
    state = post(client, f"{name} wiring 4000, tile 2000", ramesh)["state"]
    assert [(i["item"], i["delta_amount"]) for i in state["work_items"]] == [
        ("Wiring", 4000), ("Tile", 2000)]
    assert state["current_total"] == 6000


def test_items_in_hindi_letters_are_told_apart(client):
    r = post(client, "रमेश जी के घर छत की वायरिंग 3000 और गैराज की वायरिंग 4000")
    r = post(client, "गैराज की वायरिंग हटा दो", r["deal_id"])
    assert {i["item"]: i["status"] for i in r["state"]["work_items"]} == {
        "छत ki wiring": "unchanged", "गैराज ki wiring": "removed"}
    assert r["state"]["current_total"] == 3000


def test_client_typed_in_roman_and_spoken_in_hindi_is_one_client(client):
    deal = post(client, preset(0))["deal_id"]
    r = post(client, "रमेश जी के घर का काम, टोटल 16000 कर दो", deal)
    assert r["deal_id"] == deal and totals(client) == {"Ramesh ji": 16000}


def test_two_deals_with_the_same_client_in_two_scripts(client):
    typed = post(client, "Ramesh ji ke ghar wiring, total 15000")["deal_id"]
    spoken = post(client, "रमेश जी के घर पेंटिंग, टोटल 9000")["deal_id"]
    other = post(client, "Suresh ji ke ghar tile, total 5000")["deal_id"]
    # The open deal keeps its client, whatever the honorific or the script.
    for open_deal in (typed, spoken):
        for name in ("Ramesh bhai ke ghar", "रमेश भाई के घर"):
            assert post(client, f"{name}, advance 500", open_deal)["deal_id"] == open_deal
    # From another deal, the exact spelling decides.
    assert post(client, "Ramesh ji ke ghar, advance 600", other)["deal_id"] == typed
    assert post(client, "रमेश जी के घर, advance 600", other)["deal_id"] == spoken


def test_with_two_deals_of_one_client_the_open_one_is_meant(client):
    deals = [post(client, f"Ramesh ji ke ghar {work}")["deal_id"] for work in ("wiring", "tile")]
    for deal in deals:
        assert post(client, "Ramesh ji ke ghar, advance 500", deal)["deal_id"] == deal


def test_known_client_without_active_deal_starts_new_deal(client):
    d1 = post(client, preset(0))["deal_id"]
    r = post(client, preset(0))
    assert r["deal_id"] != d1
    assert (r["intent"], r["version"], r["revision"]) == ("new_deal", 1, 0)


def test_store_falls_back_when_path_unwritable(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.chdir(tmp_path)
    from backend.store import Store
    s = Store(str(blocker / "sub" / "x.db"))
    assert s.path == "./pakkabol.db"
    s.close()


@pytest.mark.parametrize("n,hi,ro", [
    (0, "शून्य", "shunya"),
    (18500, "अठारह हज़ार पाँच सौ", "atharah hazaar paanch sau"),
    (5000, "पाँच हज़ार", "paanch hazaar"),
    (118500, "एक लाख अठारह हज़ार पाँच सौ", "ek lakh atharah hazaar paanch sau"),
    (999999999, "निन्यानवे करोड़ निन्यानवे लाख निन्यानवे हज़ार नौ सौ निन्यानवे",
     "ninyanve crore ninyanve lakh ninyanve hazaar nau sau ninyanve"),
    (1_200_000_000, "एक सौ बीस करोड़", "ek sau bees crore"),
])
def test_hindi_number_words(n, hi, ro):
    assert to_hindi_words(n) == hi
    assert to_roman_words(n) == ro


@pytest.mark.parametrize("number", ["100 crore", "9876543210", "9" * 29, "9" * 1900])
def test_number_too_large_for_an_amount_is_left_out(client, number):
    r = post(client, f"wiring, total {number}")
    assert r["state"]["current_total"] is None
    assert [w["code"] for w in r["warnings"]] == ["AMOUNT_TOO_LARGE"]
    assert all("₹99,99,99,999" in r["warnings"][0][key] for key in ("message_hi", "message_en"))
    assert client.get(f"/api/deals/{r['deal_id']}").json()["state"] == r["state"]
    assert totals(client) == {"": None}


def test_phone_number_does_not_change_a_deal(client):
    r = post(client, "Ramesh ji ke ghar wiring 5000, number 9876543210")
    assert r["state"]["work_items"] == [{"item": "Wiring", "status": "added", "delta_amount": 5000}]
    assert r["state"]["current_total"] == 5000
    again = post(client, "9876543210", r["deal_id"])
    assert again["intent"] == "no_change" and again["state"] == r["state"]


def test_total_that_adds_up_to_more_than_the_largest_amount(client):
    r = post(client, "wiring 60 crore aur painting 60 crore")
    assert r["state"]["current_total"] == 1_200_000_000 and r["warnings"] == []
    assert "कुल एक सौ बीस करोड़ रुपये" in r["readback"]["tts_text"]
    assert client.get(f"/api/deals/{r['deal_id']}").status_code == 200


def test_readback_word_budget():
    from backend.render import readback
    state = {**V2_STATE, "work_items": [
        {"item": f"Kamre {n} ki wiring aur switch board", "status": "added", "delta_amount": 1000}
        for n in range(6)] + [{"item": "Balcony ki wiring", "status": "removed", "delta_amount": -3500}],
        "current_total": 1_85_000, "advance_due": 25_000}
    aux = {"advance_due_by": {"iso": "2026-11-28T18:00:00+05:30",
                              "display": "Sat, 28 Nov 2026, shaam", "phrase": "kal sham"}}
    rb = readback(state, aux)
    assert len(rb["tts_text"].split()) <= 35
    assert "एक लाख पचासी हज़ार" in rb["tts_text"] and rb["tts_text"].endswith("क्या यह सही है?")


def test_format_inr():
    assert format_inr(118500) == "₹1,18,500"
    assert format_inr(15000) == "₹15,000"
    assert format_inr(500) == "₹500"
    assert format_inr(12345678) == "₹1,23,45,678"


def test_item_without_price_keeps_total_then_next_total_prices_it(client):
    deal = post(client, "Yami Ji ke ghar ka kaam TV Sahi karna, total pandrah sau, advance 500")["deal_id"]
    r = post(client, "Repair laptop.", deal)
    assert r["intent"] == "scope_change"
    assert r["state"]["current_total"] == 1500          # was wiped to null before the fix
    assert r["state"]["work_items"][-1] == {"item": "Repair laptop", "status": "added",
                                            "delta_amount": 0}
    assert r["warnings"] == []
    r = post(client, "KUL 3,500 Mein.", deal)
    assert (r["intent"], r["state"]["current_total"]) == ("patch", 3500)
    assert r["state"]["work_items"][-1]["delta_amount"] == 2000   # priced from the new total
    assert r["state"]["advance_due"] == 500


def test_real_session_tv_and_laptop(client):
    r = post(client, "टीवी सही करना, एडवांस पांच सौ, total 1500")
    assert [i["item"] for i in r["state"]["work_items"]] == ["TV repair"]
    assert (r["state"]["current_total"], r["state"]["advance_due"]) == (1500, 500)
    r = post(client, "laptop bhi sahi karna hai 3000", r["deal_id"])
    assert r["state"]["work_items"][-1] == {"item": "Laptop repair", "status": "added",
                                            "delta_amount": 3000}
    assert r["state"]["current_total"] == 4500
