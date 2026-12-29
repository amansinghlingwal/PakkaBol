"""Tests for the guarded Gemini enhancer (SPEC 5.9). No network: `_post` is patched."""

import socket
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend import llm
from backend.main import create_app
from backend.parser import parse_utterance

TODAY = datetime(2026, 11, 27, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
LLM_LABEL = "LLM-Assisted Mode (Gemini) · deterministic validator on"


def candidate(**over):
    state = {"client_name": "", "work_items": [], "previous_total": None, "current_total": None,
             "advance_due": None, "deadline": "", "missing_fields": []}
    state.update(over)
    return state


@pytest.fixture()
def keyed(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    calls = []

    def fake(reply):
        def _post(transcript):
            calls.append(transcript)
            if isinstance(reply, Exception):
                raise reply
            return reply
        monkeypatch.setattr(llm, "_post", _post)
    fake.calls = calls
    return fake


@pytest.fixture(autouse=True)
def fresh_budgets(monkeypatch):
    from backend.security import RateLimiter
    monkeypatch.setattr(llm, "CALLER_BUDGET", RateLimiter(1000, 3600))
    monkeypatch.setattr(llm, "DAILY_BUDGET", RateLimiter(1000, 86_400))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("tests must not open network connections")
    monkeypatch.setattr(socket, "create_connection", refuse)


def parse(text):
    return parse_utterance(text, TODAY, None, [])


def test_mode_follows_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert llm.mode() == ("offline_deterministic",
                          "Running in Offline Deterministic Mode (Optional LLM key not set)")
    monkeypatch.setenv("GEMINI_API_KEY", "   ")
    assert not llm.is_enabled()
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert llm.mode() == ("llm_assisted", LLM_LABEL)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert llm.model_name() == "gemini-2.5-flash"


def test_disabled_never_calls(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(llm, "_post", lambda t: pytest.fail("called without key"))
    r = parse("chhat ka kaam, total 9000")
    assert llm.enhance("chhat ka kaam, total 9000", r) is r


def test_fills_empty_slots_when_guard_passes(keyed):
    text = "chhat ka waterproof kaam, total 9000"
    keyed(candidate(client_name="Gupta ji",
                    work_items=[{"item": "chhat waterproofing", "status": "added", "delta_amount": 0}],
                    current_total=9000))
    r = parse(text)
    assert r.slots["client_name"] is None and not r.item_ops
    out = llm.enhance(text, r)
    assert out.slots["client_name"] == "Gupta ji"
    assert out.slots["client_source"] == "llm"
    assert out.item_ops[0]["item"] == "Chhat waterproofing"
    assert out.slots["current_total"] == 9000
    assert any(t.startswith("llm: filled client_name, work_items") for t in out.trace)


def test_rejects_untraceable_amount(keyed):
    text = "Gupta ji ka chhat ka waterproof kaam, total 9000"
    keyed(candidate(client_name="Gupta ji", current_total=9500))
    out = llm.enhance(text, parse(text))
    assert "llm: candidate rejected (untraceable amount 9500)" in out.trace
    assert out.slots["current_total"] == 9000


def test_sum_or_difference_is_traceable():
    allowed = llm.traceable_numbers("pehle 15,000 tha ab 18,500")
    assert {15000, 18500, 3500, 33500, 0} <= allowed
    assert 3000 not in allowed
    assert llm.traceable_numbers("phone 9876543210") == {0}         # too large for an amount


def test_rejects_contradiction_with_keyword_amount(keyed):
    text = "chhat ka kaam, total 9000, advance 2000"
    keyed(candidate(client_name="Gupta", current_total=2000, advance_due=9000))
    out = llm.enhance(text, parse(text))
    assert "llm: candidate rejected (contradicts current_total)" in out.trace
    assert out.slots["current_total"] == 9000 and out.slots["client_name"] is None


@pytest.mark.parametrize("bad", [
    {"client_name": "X"},                                          # missing fields
    candidate(client_name="X", extra_field=1),                     # extra="forbid"
    candidate(work_items=[{"item": "a", "status": "maybe", "delta_amount": 0}]),
    "not json object",
])
def test_rejects_schema_violations(keyed, bad):
    text = "chhat ka kaam, total 9000"
    keyed(bad)
    out = llm.enhance(text, parse(text))
    assert "llm: candidate rejected (schema)" in out.trace


def test_rejects_too_many_items(keyed):
    text = "chhat ka waterproof kaam, total 9000"
    keyed(candidate(work_items=[{"item": f"kaam {n}", "status": "added", "delta_amount": 0}
                                for n in range(51)]))
    out = llm.enhance(text, parse(text))
    assert "llm: candidate rejected (too many items)" in out.trace
    assert not out.item_ops


@pytest.mark.parametrize("exc", [
    urllib.error.URLError("down"), TimeoutError(), socket.timeout(), KeyError("candidates"),
    ValueError("bad json"),
])
def test_errors_fall_back_silently(keyed, exc):
    text = "chhat ka kaam, total 9000"
    keyed(exc)
    before = parse(text)
    out = llm.enhance(text, before)
    assert out.slots["current_total"] == 9000
    assert "llm: unavailable, deterministic result kept" in out.trace


def test_complete_deterministic_result_skips_llm(keyed):
    keyed(candidate())
    text = "Ramesh ji ke ghar ka kaam, wiring, total 15000"
    llm.enhance(text, parse(text))
    assert keyed.calls == []


def test_active_deal_skips_llm(keyed):
    keyed(candidate(client_name="Someone"))
    r = parse_utterance("kuch bhi", TODAY, {"client_name": "Ramesh ji", "work_items": [],
                                            "previous_total": None, "current_total": 1,
                                            "advance_due": None, "deadline": "",
                                            "missing_fields": []}, ["Ramesh ji"])
    llm.enhance("kuch bhi", r, {"client_name": "Ramesh ji"})
    assert keyed.calls == []


def test_no_change_becomes_new_deal_after_fill(keyed):
    text = "chhat ki marammat karni hai"
    keyed(candidate(client_name="Verma madam",
                    work_items=[{"item": "chhat ki marammat", "status": "added", "delta_amount": 0}]))
    r = parse(text)
    assert r.intent == "no_change"
    out = llm.enhance(text, r)
    assert out.intent == "new_deal" and "NOTHING_UNDERSTOOD" not in out.warnings


def test_api_with_invalid_key_falls_back(keyed, tmp_path):
    keyed(urllib.error.HTTPError("u", 400, "API key not valid", {}, None))
    with TestClient(create_app(str(tmp_path / "t.db"))) as c:
        h = c.get("/api/health").json()
        assert h["mode"] == "llm_assisted" and h["mode_label"] == LLM_LABEL
        r = c.post("/api/parse-commitment", json={
            "transcript": "Ramesh ji ke ghar ka kaam, poore ghar ki wiring, total pandra hazar",
            "today": TODAY.isoformat()})
        assert r.status_code == 200
        body = r.json()
        assert body["parser_mode"] == "llm_assisted"
        assert body["state"]["current_total"] == 15000
        r = c.post("/api/parse-commitment", json={"transcript": "chhat ka kaam total 9000",
                                                  "today": TODAY.isoformat()})
        assert r.status_code == 200
        assert "llm: unavailable, deterministic result kept" in r.json()["trace"]
