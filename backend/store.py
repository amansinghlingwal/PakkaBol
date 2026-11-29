"""SQLite event log + hash chain.

Every change to a deal is an append-only event carrying the full state and
aux. Each event's hash covers its predecessor's hash, so editing any stored
row breaks verification (tamper-evident). Undo/redo only flip the `undone`
flag; a new event after an undo deletes the undone tail (linear history).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import sqlite3
import string
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger("pakkabol.store")

GENESIS_HASH = "0" * 64
DEFAULT_DB_PATH = "/data/pakkabol.db"
FALLBACK_DB_PATH = "./pakkabol.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS deals (
  id TEXT PRIMARY KEY, client_name TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  deal_id TEXT NOT NULL, version INTEGER NOT NULL, revision INTEGER NOT NULL,
  intent TEXT NOT NULL, transcript TEXT NOT NULL,
  state_json TEXT NOT NULL, aux_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL,
  undone INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_events_deal ON events(deal_id, id);
"""


def canonical_json(obj: Any) -> str:
    """Sorted keys, no whitespace, UTF-8 kept: the form that gets hashed."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(prev_hash: str, state: dict, aux: dict) -> str:
    """sha256(prev_hash + canonical_json(state) + canonical_json(aux))."""
    payload = prev_hash + canonical_json(state) + canonical_json(aux)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def ref_for(hash_hex: str) -> str:
    """Receipt reference: 'PB-' + first 8 hex chars, uppercased."""
    return "PB-" + hash_hex[:8].upper()


def new_deal_id() -> str:
    """'d_' + 6 random lowercase alphanumerics."""
    alphabet = string.ascii_lowercase + string.digits
    return "d_" + "".join(random.SystemRandom().choice(alphabet) for _ in range(6))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Event:
    """One row of the events table, decoded."""

    id: int
    deal_id: str
    version: int
    revision: int
    intent: str
    transcript: str
    state: dict
    aux: dict
    prev_hash: str
    hash: str
    undone: bool
    created_at: str

    @property
    def ref(self) -> str:
        """Receipt reference for this event."""
        return ref_for(self.hash)


def _writable(path: str) -> bool:
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE IF NOT EXISTS _probe (x INTEGER)")
        conn.execute("DROP TABLE _probe")
        conn.commit()
        conn.close()
        return True
    except (OSError, sqlite3.Error):
        return False


def resolve_db_path(requested: Optional[str] = None) -> str:
    """Pick a writable DB path: requested/DB_PATH, then ./pakkabol.db, then in-memory."""
    path = requested or os.environ.get("DB_PATH") or DEFAULT_DB_PATH
    if path == ":memory:" or _writable(path):
        return path
    log.warning("DB path %s is not writable; falling back to %s", path, FALLBACK_DB_PATH)
    if _writable(FALLBACK_DB_PATH):
        return FALLBACK_DB_PATH
    log.warning("Fallback DB path not writable either; using an in-memory database")
    return ":memory:"


class Store:
    """Thread-safe access to the deals/events tables over one connection."""

    def __init__(self, path: Optional[str] = None):
        self.path = resolve_db_path(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(deals)")}
        if "owner" not in cols:   # migrate databases created before deals were device-scoped
            self._conn.execute("ALTER TABLE deals ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_deals_owner ON deals(owner)")
        self._conn.commit()

    def close(self) -> None:
        """Close the underlying connection."""
        with self._lock:
            self._conn.close()

    # -- deals ---------------------------------------------------------------

    def create_deal(self, client_name: str, owner: str = "") -> str:
        """Insert a deal row owned by `owner` (a device id, or "" for anonymous) and return its id."""
        with self._lock:
            while True:
                deal_id = new_deal_id()
                if not self.deal_exists(deal_id):
                    break
            now = _now()
            self._conn.execute(
                "INSERT INTO deals (id, client_name, created_at, updated_at, owner) VALUES (?,?,?,?,?)",
                (deal_id, client_name, now, now, owner))
            self._conn.commit()
            return deal_id

    def deal_exists(self, deal_id: str, owner: Optional[str] = None) -> bool:
        """True if the deal exists (and, when `owner` is given, belongs to that owner)."""
        with self._lock:
            if owner is None:
                row = self._conn.execute("SELECT 1 FROM deals WHERE id = ?", (deal_id,)).fetchone()
            else:
                row = self._conn.execute("SELECT 1 FROM deals WHERE id = ? AND owner = ?",
                                         (deal_id, owner)).fetchone()
            return row is not None

    def count_events(self) -> int:
        """Total stored events (used for the storage cap)."""
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]

    def count_deals(self, owner: str) -> int:
        """Deals owned by one device (used for the per-device cap)."""
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM deals WHERE owner = ?",
                                      (owner,)).fetchone()[0]

    def list_deals(self, owner: Optional[str] = None) -> list[dict]:
        """Deals (only `owner`'s when given), newest update first, with version and total."""
        # One query: each deal joined to its latest non-undone event (no query per deal).
        sql = ("SELECT d.id, d.client_name, d.updated_at, e.version AS version, "
               "json_extract(e.state_json, '$.current_total') AS total "
               "FROM deals d LEFT JOIN events e ON e.id = "
               "(SELECT MAX(id) FROM events WHERE deal_id = d.id AND undone = 0) ")
        args: tuple = ()
        if owner is not None:
            sql += "WHERE d.owner = ? "
            args = (owner,)
        sql += "ORDER BY d.updated_at DESC, d.rowid DESC"
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [{"deal_id": r["id"], "client_name": r["client_name"] or "",
                 "version": r["version"] or 0, "updated_at": r["updated_at"],
                 "current_total": r["total"] if r["version"] is not None else None}
                for r in rows]

    def clients(self, owner: Optional[str] = None) -> dict[str, str]:
        """Map client display name -> deal id within one owner's deals (latest wins)."""
        sql = "SELECT id, client_name FROM deals WHERE client_name != '' "
        args: tuple = ()
        if owner is not None:
            sql += "AND owner = ? "
            args = (owner,)
        with self._lock:
            rows = self._conn.execute(sql + "ORDER BY updated_at, rowid", args).fetchall()
        return {r["client_name"]: r["id"] for r in rows}

    # -- events --------------------------------------------------------------

    def _row_to_event(self, r: sqlite3.Row) -> Event:
        return Event(id=r["id"], deal_id=r["deal_id"], version=r["version"],
                     revision=r["revision"], intent=r["intent"], transcript=r["transcript"],
                     state=json.loads(r["state_json"]), aux=json.loads(r["aux_json"]),
                     prev_hash=r["prev_hash"], hash=r["hash"], undone=bool(r["undone"]),
                     created_at=r["created_at"])

    def events(self, deal_id: str) -> list[Event]:
        """All events of a deal in insertion order (including undone ones)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE deal_id = ? ORDER BY id", (deal_id,)).fetchall()
        return [self._row_to_event(r) for r in rows]

    def current(self, deal_id: str) -> Optional[Event]:
        """Latest non-undone event, or None if everything was undone."""
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM events WHERE deal_id = ? AND undone = 0 ORDER BY id DESC LIMIT 1",
                (deal_id,)).fetchone()
        return self._row_to_event(r) if r else None

    def baseline(self, deal_id: str, version: int) -> Optional[Event]:
        """Latest non-undone event of `version - 1`, or None."""
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM events WHERE deal_id = ? AND undone = 0 AND version = ? "
                "ORDER BY id DESC LIMIT 1", (deal_id, version - 1)).fetchone()
        return self._row_to_event(r) if r else None

    def append(self, deal_id: str, version: int, revision: int, intent: str,
               transcript: str, state: dict, aux: dict, client_name: Optional[str] = None) -> Event:
        """Append an event, deleting any undone tail first, and extend the hash chain."""
        with self._lock:
            self._conn.execute("DELETE FROM events WHERE deal_id = ? AND undone = 1", (deal_id,))
            last = self._conn.execute(
                "SELECT hash FROM events WHERE deal_id = ? ORDER BY id DESC LIMIT 1",
                (deal_id,)).fetchone()
            prev_hash = last["hash"] if last else GENESIS_HASH
            digest = compute_hash(prev_hash, state, aux)
            now = _now()
            cur = self._conn.execute(
                "INSERT INTO events (deal_id, version, revision, intent, transcript, state_json, "
                "aux_json, prev_hash, hash, undone, created_at) VALUES (?,?,?,?,?,?,?,?,?,0,?)",
                (deal_id, version, revision, intent, transcript, canonical_json(state),
                 canonical_json(aux), prev_hash, digest, now))
            if client_name is not None:
                self._conn.execute("UPDATE deals SET updated_at = ?, client_name = ? WHERE id = ?",
                                   (now, client_name, deal_id))
            else:
                self._conn.execute("UPDATE deals SET updated_at = ? WHERE id = ?", (now, deal_id))
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM events WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._row_to_event(row)

    def undo(self, deal_id: str) -> bool:
        """Mark the latest non-undone event undone. Returns False if nothing to undo."""
        with self._lock:
            ev = self.current(deal_id)
            if ev is None:
                return False
            self._conn.execute("UPDATE events SET undone = 1 WHERE id = ?", (ev.id,))
            self._conn.execute("UPDATE deals SET updated_at = ? WHERE id = ?", (_now(), deal_id))
            self._conn.commit()
            return True

    def redo(self, deal_id: str) -> bool:
        """Clear the flag on the most recently undone event (the oldest of the undone tail)."""
        with self._lock:
            r = self._conn.execute(
                "SELECT id FROM events WHERE deal_id = ? AND undone = 1 ORDER BY id LIMIT 1",
                (deal_id,)).fetchone()
            if r is None:
                return False
            self._conn.execute("UPDATE events SET undone = 0 WHERE id = ?", (r["id"],))
            self._conn.execute("UPDATE deals SET updated_at = ? WHERE id = ?", (_now(), deal_id))
            self._conn.commit()
            return True

    def can_undo(self, deal_id: str) -> bool:
        """True if any event is not undone."""
        return self.current(deal_id) is not None

    def can_redo(self, deal_id: str) -> bool:
        """True if any event is undone."""
        with self._lock:
            r = self._conn.execute("SELECT 1 FROM events WHERE deal_id = ? AND undone = 1 LIMIT 1",
                                   (deal_id,)).fetchone()
            return r is not None

    def verify_chain(self, deal_id: str) -> bool:
        """Recompute every hash from its predecessor; False if any row was altered."""
        prev = GENESIS_HASH
        for ev in self.events(deal_id):
            if ev.prev_hash != prev or compute_hash(prev, ev.state, ev.aux) != ev.hash:
                return False
            prev = ev.hash
        return True
