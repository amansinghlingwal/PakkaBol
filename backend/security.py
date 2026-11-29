"""Abuse and cost protection: rate limits, request-size limit, security headers.

Everything here is in-memory and dependency-free, which suits a single-container
deployment. Limits are read from the environment so a host can tighten them.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from typing import Awaitable, Callable, Optional

DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
DEAL_ID_RE = re.compile(r"^d_[a-z0-9]{6}$")

SECURITY_HEADERS: list[tuple[bytes, bytes]] = [
    (b"content-security-policy",
     b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
     b"connect-src 'self'; manifest-src 'self'; worker-src 'self'; font-src 'self'; "
     b"object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"permissions-policy", b"microphone=(self), camera=(), geolocation=(), payment=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
]


def env_int(name: str, default: int) -> int:
    """Read a positive integer setting from the environment, falling back to `default`."""
    try:
        value = int(os.environ.get(name, "").strip() or default)
        return value if value > 0 else default
    except ValueError:
        return default


def clean_device_id(value: Optional[str]) -> str:
    """Return the caller's device id if well-formed, else "" (the shared anonymous scope)."""
    value = (value or "").strip()
    return value if DEVICE_ID_RE.match(value) else ""


def valid_deal_id(value: str) -> bool:
    """True for ids shaped like the ones the store issues (d_ + 6 lowercase alphanumerics)."""
    return bool(DEAL_ID_RE.match(value or ""))


class RateLimiter:
    """Sliding-window counter per key: at most `limit` events per `window` seconds."""

    def __init__(self, limit: int, window: float, max_keys: int = 50_000):
        self.limit = limit
        self.window = window
        self.max_keys = max_keys
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, now: Optional[float] = None) -> Optional[float]:
        """Record one event. Returns None if allowed, else seconds until the next slot frees."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) > self.max_keys:          # bound memory under a key flood
                self._hits.clear()
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) >= self.limit:
                return max(1.0, self.window - (now - q[0]))
            q.append(now)
            return None

    def reset(self) -> None:
        """Forget all counts (used by tests)."""
        with self._lock:
            self._hits.clear()


def _error_body(code: str, hi: str, en: str) -> bytes:
    return json.dumps({"error": {"code": code, "message_hi": hi, "message_en": en}},
                      ensure_ascii=False).encode("utf-8")


class ProtectionMiddleware:
    """Pure ASGI middleware: request-size cap, per-IP rate limits, security headers.

    - POST bodies over `max_body` bytes get 413, even when sent chunked.
    - /api writes: `write_per_min` per minute and `write_per_day` per day per client IP.
    - /api reads: `read_per_min` per minute per client IP.
    """

    def __init__(self, app, max_body: int, write_per_min: int, write_per_day: int,
                 read_per_min: int):
        self.app = app
        self.max_body = max_body
        self.writes_min = RateLimiter(write_per_min, 60)
        self.writes_day = RateLimiter(write_per_day, 86_400)
        self.reads_min = RateLimiter(read_per_min, 60)

    def reset(self) -> None:
        """Clear all rate-limit counters."""
        for limiter in (self.writes_min, self.writes_day, self.reads_min):
            limiter.reset()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                headers += [(k, v) for k, v in SECURITY_HEADERS if k not in present]
                message = {**message, "headers": headers}
            await send(message)

        path = scope.get("path", "")
        method = scope.get("method", "GET")
        if path.startswith("/api/"):
            ip = (scope.get("client") or ("unknown", 0))[0]
            if method in ("POST", "PUT", "PATCH", "DELETE"):
                wait = self.writes_min.hit(ip) or self.writes_day.hit(ip)
            else:
                wait = self.reads_min.hit(ip)
            if wait:
                return await self._reply(send_with_headers, 429, _error_body(
                    "RATE_LIMITED", "बहुत ज़्यादा अनुरोध, थोड़ी देर बाद कोशिश करें।",
                    "Too many requests. Please wait a moment and try again."),
                    [(b"retry-after", str(int(wait)).encode())])
            if method in ("POST", "PUT", "PATCH"):
                body, too_big = await self._read_body(receive)
                if too_big:
                    return await self._reply(send_with_headers, 413, _error_body(
                        "REQUEST_TOO_LARGE", "अनुरोध बहुत बड़ा है।", "Request is too large."))
                receive = self._replay(body)
        return await self.app(scope, receive, send_with_headers)

    async def _read_body(self, receive) -> tuple[bytes, bool]:
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                break
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_body:
                return b"", True
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        return b"".join(chunks), False

    @staticmethod
    def _replay(body: bytes) -> Callable[[], Awaitable[dict]]:
        sent = False

        async def receive():
            nonlocal sent
            if sent:
                return {"type": "http.disconnect"}
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return receive

    @staticmethod
    async def _reply(send, status: int, body: bytes, extra=None):
        headers = [(b"content-type", b"application/json; charset=utf-8"),
                   (b"content-length", str(len(body)).encode())] + (extra or [])
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
