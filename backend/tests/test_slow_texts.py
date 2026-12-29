"""Texts written to keep the parser busy: each gets a result or a clear error within a second (issue #1)."""

import random
import time

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.parser import parse_utterance, phonetic

TODAY = "2026-11-27T10:00:00+05:30"
DEVICE = {"X-Device-Id": "s" * 32}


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
