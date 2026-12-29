"""Texts written to keep the parser busy: each gets a result or a clear error within a second (issue #1)."""

import random
import time

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.parser import parse_utterance, phonetic

TODAY = "2026-11-27T10:00:00+05:30"
DEVICE = {"X-Device-Id": "s" * 32}
MAX_ITEMS = 50


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(create_app(str(tmp_path / "slow.db"))) as c:
        yield c


def send(client, text, deal_id=None):
    return client.post("/api/parse-commitment", headers=DEVICE,
                       json={"transcript": text, "deal_id": deal_id, "today": TODAY})


def within_a_second(run):
    """Run it and return its result. Counts CPU time, so other programs can't fail the test."""
    start = time.process_time()
    result = run()
    used = time.process_time() - start
    assert used < 1, f"took {used:.1f} s"
    return result


def made_up_word(rnd, letters):
    """Different words that sound alike, so each pair has to be compared letter by letter."""
    rest = "".join(rnd.choice("aeiou") + rnd.choice("bpfv") for _ in range(letters // 2))
    return ("t" + rest)[:letters]


def made_up_items(count):
    rnd = random.Random(1)
    return ", ".join(" ".join(made_up_word(rnd, 6) for _ in range(4)) + " tv" for _ in range(count))


@pytest.mark.parametrize("text", [
    pytest.param("₹" * 8000, id="rupee signs"),
    pytest.param("a+" * 4000, id="plus signs"),
    pytest.param(("tv" + " x" * 80 + " ") * 50, id="many words around the items"),
])
def test_time_grows_with_the_text_and_not_with_its_square(text):
    # Four times as long as the API allows: twice the text may take twice as long, not four times.
    within_a_second(lambda: parse_utterance(text))


def test_very_long_client_names(client):
    rnd = random.Random(1)
    for _ in range(2):
        text = made_up_word(rnd, 1940) + " ji ke ghar ka kaam, total 5000"
        r = within_a_second(lambda: send(client, text))
        assert r.status_code == 200 and r.json()["intent"] == "new_deal"


@pytest.mark.parametrize("letters", [40, 950])
def test_one_name_against_many_known_ones(letters):
    rnd = random.Random(1)
    spoken, *known = [f"{made_up_word(rnd, letters)} {made_up_word(rnd, letters)}" for _ in range(501)]
    assert within_a_second(lambda: phonetic.best_match(spoken, known, threshold=0.0))


def test_deal_full_of_endless_items():
    endless = "tv " * 600                       # nouns in a row are one item
    deal = {"work_items": [{"item": endless, "status": "added"}] * 50}
    result = within_a_second(lambda: parse_utterance(endless, active_state=deal))
    assert result.item_ops == []                # nothing to add, the deal has it


def test_twenty_items_at_a_time_for_a_full_deal(client):
    full = within_a_second(lambda: send(client, made_up_items(MAX_ITEMS))).json()
    assert len(full["state"]["work_items"]) == MAX_ITEMS
    r = within_a_second(lambda: send(client, made_up_items(20) + ", total 5000", full["deal_id"]))
    assert r.status_code == 200
    assert r.json()["state"]["work_items"] == full["state"]["work_items"]     # the same twenty
    r = within_a_second(lambda: send(client, made_up_items(21) + ", total 5000", full["deal_id"]))
    assert r.status_code == 422 and r.json()["error"]["code"] == "TOO_MANY_ITEMS"


@pytest.mark.parametrize("text", ["tv, " * (MAX_ITEMS + 1), "tv a " * 400])
def test_too_many_items_in_one_text(client, text):
    r = within_a_second(lambda: send(client, text))
    assert r.status_code == 422
    error = r.json()["error"]
    assert error["code"] == "TOO_MANY_ITEMS"
    assert str(MAX_ITEMS) in error["message_en"] and str(MAX_ITEMS) in error["message_hi"]
    assert client.get("/api/deals", headers=DEVICE).json() == []


def test_full_deal_takes_no_more_items_until_one_is_removed(client):
    full = send(client, made_up_items(MAX_ITEMS - 1) + ", laptop repair, total 5000").json()
    deal_id = full["deal_id"]
    r = send(client, "balcony ki wiring bhi add karo", deal_id)
    assert r.status_code == 422 and r.json()["error"]["code"] == "TOO_MANY_ITEMS"
    now = client.get(f"/api/deals/{deal_id}", headers=DEVICE).json()
    assert now["state"] == full["state"] and len(now["history"]) == 1

    assert send(client, "laptop hata do", deal_id).status_code == 200
    added = send(client, "balcony ki wiring bhi add karo", deal_id)
    assert added.status_code == 200
    assert added.json()["state"]["work_items"][-1]["item"] == "Balcony ki wiring"
