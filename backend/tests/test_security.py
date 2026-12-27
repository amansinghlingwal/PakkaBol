"""Security and cost-protection tests: headers, device scoping, rate limits, size and budget caps."""

import pytest
from fastapi.testclient import TestClient

from backend import llm
from backend.main import create_app
from backend.security import RateLimiter, clean_device_id

TODAY = "2026-11-27T10:00:00+05:30"
QUOTE = ("Ramesh ji ke ghar ka kaam — poore ghar ki wiring aur teen fan fitting, "
         "total pandra hazar, advance paanch hazar parso tak.")
DEVICE_A = {"X-Device-Id": "a" * 32}
DEVICE_B = {"X-Device-Id": "b" * 32}


@pytest.fixture()
def make_client(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    clients = []

    def make(**env):
        for k, v in env.items():
            monkeypatch.setenv(k, str(v))
        c = TestClient(create_app(str(tmp_path / f"s{len(clients)}.db")))
        clients.append(c)
        return c
    yield make
    for c in clients:
        c.close()


def post(c, text, deal_id=None, headers=None):
    return c.post("/api/parse-commitment", headers=headers or {},
                  json={"transcript": text, "deal_id": deal_id, "today": TODAY})


def test_security_headers_on_page_and_api(make_client):
    c = make_client()
    for path in ("/", "/api/health"):
        h = c.get(path).headers
        assert "default-src 'self'" in h["content-security-policy"]
        assert "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["x-content-type-options"] == "nosniff"
        assert h["x-frame-options"] == "DENY"
        assert h["referrer-policy"] == "no-referrer"


def test_api_docs_are_not_exposed(make_client):
    c = make_client()
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404


def test_deals_are_private_to_each_device(make_client):
    c = make_client()
    deal = post(c, QUOTE, headers=DEVICE_A).json()["deal_id"]
    assert [d["deal_id"] for d in c.get("/api/deals", headers=DEVICE_A).json()] == [deal]
    assert c.get("/api/deals", headers=DEVICE_B).json() == []
    assert c.get("/api/deals").json() == []                     # anonymous sees nothing either
    for method, path in (("get", f"/api/deals/{deal}"), ("get", f"/api/deals/{deal}/export"),
                         ("get", f"/api/deals/{deal}/readback"), ("post", f"/api/deals/{deal}/undo"),
                         ("post", f"/api/deals/{deal}/redo")):
        r = getattr(c, method)(path, headers=DEVICE_B)
        assert r.status_code == 404 and r.json()["error"]["code"] == "DEAL_NOT_FOUND"
    r = c.post(f"/api/deals/{deal}/export", headers=DEVICE_B, json={"client_phone": "9876543210"})
    assert r.status_code == 404
    r = post(c, "total 1 kar do", deal, headers=DEVICE_B)
    assert r.status_code == 404
    assert c.get(f"/api/deals/{deal}", headers=DEVICE_A).json()["state"]["current_total"] == 15000


def test_client_phone_is_never_part_of_a_url(make_client):
    """Servers and proxies write every URL to their logs, so the number goes in the body."""
    c = make_client()
    deal = post(c, QUOTE, headers=DEVICE_A).json()["deal_id"]
    post(c, "total bees hazar kar do", deal, headers=DEVICE_A)     # so there is a step to undo
    used = []
    for method, path in (("get", ""), ("post", "/undo"), ("post", "/redo"), ("get", "/export")):
        r = getattr(c, method)(f"/api/deals/{deal}{path}?phone=9876543210", headers=DEVICE_A)
        assert r.status_code == 200 and "https://wa.me/" in r.text
        if "9876543210" in r.text:
            used.append(path or "/")
    assert used == []
    assert "phone=" not in c.get("/app.js").text


def test_same_client_name_on_other_device_is_a_new_deal(make_client):
    c = make_client()
    a = post(c, QUOTE, headers=DEVICE_A).json()["deal_id"]
    b = post(c, QUOTE, headers=DEVICE_B).json()["deal_id"]
    assert a != b


def test_malformed_ids_are_rejected(make_client):
    c = make_client()
    assert clean_device_id("short") == "" and clean_device_id("x' OR 1=1 --" * 3) == ""
    for bad in ("d_1", "../../etc/passwd", "d_ABCDEF", "d_abc123'--"):
        assert c.get(f"/api/deals/{bad}").status_code == 404


def test_write_rate_limit(make_client):
    c = make_client(RATE_WRITES_PER_MIN=3)
    codes = [post(c, "total 500").status_code for _ in range(4)]
    assert codes[:3] == [200, 200, 200]
    assert codes[3] == 429
    r = post(c, "total 500")
    assert r.json()["error"]["code"] == "RATE_LIMITED" and int(r.headers["retry-after"]) >= 1
    assert c.get("/api/health").status_code == 200              # reads have their own budget


def test_read_rate_limit(make_client):
    c = make_client(RATE_READS_PER_MIN=5)
    codes = [c.get("/api/health").status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]


def test_request_body_size_limit(make_client):
    c = make_client(MAX_BODY_BYTES=1000)
    r = c.post("/api/parse-commitment", content=b'{"transcript":"' + b"a" * 5000 + b'"}',
               headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "REQUEST_TOO_LARGE"

    def chunks():                                              # no Content-Length: chunked
        yield b'{"transcript":"'
        for _ in range(20):
            yield b"b" * 100
        yield b'"}'
    r = c.post("/api/parse-commitment", content=chunks(),
               headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_storage_cap(make_client):
    c = make_client(MAX_EVENTS=2)
    assert post(c, QUOTE, headers=DEVICE_A).status_code == 200
    assert post(c, QUOTE, headers=DEVICE_B).status_code == 200
    r = post(c, QUOTE, headers=DEVICE_A)
    assert r.status_code == 507 and r.json()["error"]["code"] == "STORAGE_FULL"


def test_llm_call_budget_caps_spending(make_client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    calls = []
    monkeypatch.setattr(llm, "_post", lambda t: calls.append(t) or {"client_name": "x"})
    monkeypatch.setattr(llm, "CALLER_BUDGET", RateLimiter(2, 3600))
    monkeypatch.setattr(llm, "DAILY_BUDGET", RateLimiter(3, 86_400))
    c = make_client()
    traces = []
    for _ in range(3):                                         # same caller: 2 calls, then capped
        traces.append(post(c, "chhat ka kaam total 9000").json()["trace"])
    assert len(calls) == 2
    assert "llm: call budget used up, deterministic result kept" in traces[2]
    # the server-wide daily cap holds across callers too
    assert llm.spend_budget("another-ip") is True              # 3rd call of the day
    assert llm.spend_budget("third-ip") is False               # day used up


def test_rate_limiter_window():
    rl = RateLimiter(2, 10)
    assert rl.hit("k", now=0) is None and rl.hit("k", now=1) is None
    assert rl.hit("k", now=2) == pytest.approx(8)
    assert rl.hit("k", now=10.5) is None                       # first hit expired
