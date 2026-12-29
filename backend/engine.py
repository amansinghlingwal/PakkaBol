"""Orchestrator: intent -> parse -> transition -> persist.

`Engine` ties the parser, the transitions and the store together and builds
the response envelope shared by every deal route (SPEC 6).
"""

from __future__ import annotations

from typing import Any, Optional

from . import llm, render, transitions
from .security import env_int, valid_deal_id
from .parser import MAX_ITEMS, ParseResult, TooManyItems, parse_utterance
from .parser.dates import parse_today
from .parser.numbers import MAX_AMOUNT
from .store import Event, Store, ref_for

WARNING_TEXT: dict[str, tuple[str, str]] = {
    "NOTHING_UNDERSTOOD": ("कुछ समझ नहीं आया, दोबारा बोलिए।",
                           "Nothing understood. Please say it again."),
    "TOTAL_MISMATCH": ("बदलाव का जोड़ बोले गए कुल से मेल नहीं खाता। बोला गया कुल माना गया।",
                       "Item changes do not add up to the spoken total. The spoken total was kept."),
    "BASELINE_MISMATCH": ("पहले का कुल रिकॉर्ड से अलग बोला गया। रिकॉर्ड वाला माना गया।",
                          "The earlier total you said differs from the record. The record was kept."),
    "DELTA_UNATTRIBUTED": ("कुल बदलाव किस काम का है, यह साफ़ नहीं है।",
                           "The total changed but it is unclear which item it belongs to."),
    "ADVANCE_EXCEEDS_TOTAL": ("एडवांस कुल रकम से ज़्यादा है।",
                              "The advance is larger than the total."),
    "AMOUNT_TOO_LARGE": (f"{render.format_inr(MAX_AMOUNT)} से बड़ी संख्या छोड़ दी गई।",
                         f"A number above {render.format_inr(MAX_AMOUNT)} was left out."),
    "ITEM_NOT_FOUND": ("यह काम सूची में नहीं मिला।", "That item was not found in the list."),
    "NOTHING_TO_UNDO": ("वापस करने को कुछ नहीं है।", "Nothing to undo."),
    "NOTHING_TO_REDO": ("दोबारा लगाने को कुछ नहीं है।", "Nothing to redo."),
}

ERROR_TEXT: dict[str, tuple[str, str]] = {
    "EMPTY_TRANSCRIPT": ("कुछ बोलिए या लिखिए।", "Please say or type something."),
    "TRANSCRIPT_TOO_LONG": ("बात बहुत लंबी है (2000 अक्षर तक)।",
                            "Transcript is too long (max 2000 characters)."),
    "TOO_MANY_ITEMS": (f"एक साथ बहुत सारे काम हैं, थोड़े-थोड़े बोलिए (एक डील में {MAX_ITEMS} तक)।",
                       f"Too many items at once. Please say fewer at a time (max {MAX_ITEMS} per deal)."),
    "INVALID_REQUEST": ("अनुरोध सही नहीं है।", "The request is not valid."),
    "DEAL_NOT_FOUND": ("यह डील नहीं मिली।", "Deal not found."),
    "STORAGE_FULL": ("सर्वर भर गया है, बाद में कोशिश करें।",
                     "The server has reached its storage limit. Please try later."),
}

DEMO_PRESETS: list[dict[str, str]] = [
    {"id": "pehla_quote", "label_hi": "① Pehla Quote", "label_en": "① Initial quote",
     "transcript": "Ramesh ji ke ghar ka kaam — poore ghar ki wiring aur teen fan fitting, "
                   "total pandra hazar, advance paanch hazar parso tak."},
    {"id": "kaam_badha", "label_hi": "② Kaam Badha", "label_en": "② Scope added",
     "transcript": "Ramesh ji ke ghar ka kaam — pehle 15,000 bola tha par ab balcony ki wiring "
                   "bhi add karni hai, total 18,500 hoga, aur advance 5,000 kal sham tak."},
    {"id": "rate_sudhaar", "label_hi": "③ Rate Sudhaar", "label_en": "③ Price correction",
     "transcript": "Nahi, total 18,000 kar do."},
]


class ApiError(Exception):
    """An error returned as {"error": {code, message_hi, message_en}}."""

    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code

    def body(self) -> dict[str, Any]:
        """JSON body for the error response."""
        hi, en = ERROR_TEXT.get(self.code, ERROR_TEXT["INVALID_REQUEST"])
        return {"error": {"code": self.code, "message_hi": hi, "message_en": en}}


def item_count(state: dict) -> int:
    """Items that still belong to the deal (removed ones stay listed for one version)."""
    return sum(it["status"] != "removed" for it in state["work_items"])


def warning_items(codes: list[str]) -> list[dict[str, str]]:
    """Expand warning codes into bilingual messages (deduplicated, order kept)."""
    out = []
    for code in dict.fromkeys(codes):
        hi, en = WARNING_TEXT.get(code, (code, code))
        out.append({"code": code, "message_hi": hi, "message_en": en})
    return out


class Engine:
    """Stateless orchestrator over a `Store`."""

    def __init__(self, store: Store):
        self.store = store
        # Storage caps so a public deployment cannot be filled up by scripted requests.
        self.max_events = env_int("MAX_EVENTS", 200_000)
        self.max_deals_per_device = env_int("MAX_DEALS_PER_DEVICE", 2_000)

    # -- helpers -------------------------------------------------------------

    def _require(self, deal_id: str, owner: str = "") -> None:
        """404 unless the deal exists and belongs to this device (no hint which)."""
        if not valid_deal_id(deal_id) or not self.store.deal_exists(deal_id, owner):
            raise ApiError(404, "DEAL_NOT_FOUND")

    def _check_capacity(self, new_deal: bool, owner: str) -> None:
        if self.store.count_events() >= self.max_events:
            raise ApiError(507, "STORAGE_FULL")
        if new_deal and self.store.count_deals(owner) >= self.max_deals_per_device:
            raise ApiError(507, "STORAGE_FULL")

    def _parse(self, transcript: str, today, active: Optional[dict], clients: list[str],
               caller: str = "") -> ParseResult:
        try:
            result = parse_utterance(transcript, today, active, clients)
        except TooManyItems:
            raise ApiError(422, "TOO_MANY_ITEMS") from None
        if not llm.is_enabled():
            return result
        try:
            return llm.enhance(transcript, result, active, caller)
        except Exception:  # the enhancer must never break the deterministic path
            result.trace.append("llm: error, deterministic result kept")
            return result

    # -- main flow -----------------------------------------------------------

    def parse_commitment(self, transcript: str, deal_id: Optional[str] = None,
                         today: Optional[str] = None, phone: Optional[str] = None,
                         owner: str = "", caller: str = "") -> dict:
        """Parse an utterance, apply the transition, persist it and return the envelope.

        `owner` is the device id that scopes which deals are visible; `caller` is
        the client address used for the LLM cost budget.
        """
        if not transcript or not transcript.strip():
            raise ApiError(422, "EMPTY_TRANSCRIPT")
        if deal_id:
            self._require(deal_id, owner)
        now = parse_today(today)
        clients = self.store.clients(owner)
        current = self.store.current(deal_id) if deal_id else None
        active = current.state if current else None
        p = self._parse(transcript, now, active, list(clients), caller)

        # A known client spoken while a different deal is active: switch to that deal.
        # With no active deal, T1 applies and a new deal is created.
        match = p.slots.get("client_match")
        if (deal_id and p.slots.get("client_source") == "spoken" and match in clients
                and clients[match] != deal_id and match != (active or {}).get("client_name")
                and p.intent not in ("undo", "redo")):
            deal_id = clients[match]
            current = self.store.current(deal_id)
            p.trace.append(f"engine: switched to deal {deal_id} for '{match}'")
            p = self._parse(transcript, now, current.state if current else None, list(clients),
                            caller)

        warnings: list[str] = list(p.warnings)
        trace = p.trace
        if p.intent in ("undo", "redo"):
            if deal_id:
                ok = self.store.undo(deal_id) if p.intent == "undo" else self.store.redo(deal_id)
                if not ok:
                    warnings.append("NOTHING_TO_UNDO" if p.intent == "undo" else "NOTHING_TO_REDO")
            else:
                warnings.append("NOTHING_TO_UNDO" if p.intent == "undo" else "NOTHING_TO_REDO")
            return self.envelope(deal_id, p.intent, warnings, trace, phone)
        if p.intent == "no_change":
            trace.append("T5: no change")
            return self.envelope(deal_id, "no_change", warnings, trace, phone)

        if p.intent in ("new_deal", "scope_change", "patch"):
            self._check_capacity(p.intent == "new_deal" and not (deal_id and current is None), owner)
        if p.intent == "new_deal":
            client = p.slots.get("client_name") or ""
            if not (deal_id and current is None):
                deal_id = self.store.create_deal(client, owner)
            if p.slots.get("implied_baseline"):
                base_state, base_aux = transitions.implied_baseline(p, trace)
                self.store.append(deal_id, 1, 0, "implied_baseline", transcript, base_state,
                                  base_aux, client)
                state, aux = transitions.scope_change(base_state, base_aux, p, warnings, trace)
                self.store.append(deal_id, 2, 0, "scope_change", transcript, state, aux, client)
                return self.envelope(deal_id, "scope_change", warnings, trace, phone)
            state, aux = transitions.new_deal(p, warnings, trace)
            self.store.append(deal_id, 1, 0, "new_deal", transcript, state, aux, client)
            return self.envelope(deal_id, "new_deal", warnings, trace, phone)

        assert current is not None and deal_id is not None
        if p.intent == "scope_change":
            state, aux = transitions.scope_change(current.state, current.aux, p, warnings, trace)
            if item_count(state) > max(MAX_ITEMS, item_count(current.state)):
                raise ApiError(422, "TOO_MANY_ITEMS")
            version, revision = current.version + 1, 0
        else:
            state, aux = transitions.patch(current.state, current.aux, p, warnings, trace)
            version, revision = current.version, current.revision + 1
        self.store.append(deal_id, version, revision, p.intent, transcript, state, aux,
                          state["client_name"] or None)
        return self.envelope(deal_id, p.intent, warnings, trace, phone)

    def undo(self, deal_id: str, owner: str = "") -> dict:
        """T4 undo via route."""
        self._require(deal_id, owner)
        warnings = [] if self.store.undo(deal_id) else ["NOTHING_TO_UNDO"]
        return self.envelope(deal_id, "undo", warnings, ["T4: undo"])

    def redo(self, deal_id: str, owner: str = "") -> dict:
        """T4 redo via route."""
        self._require(deal_id, owner)
        warnings = [] if self.store.redo(deal_id) else ["NOTHING_TO_REDO"]
        return self.envelope(deal_id, "redo", warnings, ["T4: redo"])

    # -- views ---------------------------------------------------------------

    def export(self, deal_id: str, phone: Optional[str] = None, owner: str = "") -> Optional[dict]:
        """Receipt text, wa.me URL and ref for the deal's current state."""
        self._require(deal_id, owner)
        return self._export(self.store.current(deal_id), phone)

    def _export(self, ev: Optional[Event], phone: Optional[str]) -> Optional[dict]:
        if ev is None:
            return None
        text = render.receipt_text(ev.state, ev.aux, ev.version, ev.ref)
        return {"receipt_text": text, "wa_url": render.wa_url(text, phone), "ref": ev.ref}

    def readback(self, deal_id: str, owner: str = "") -> Optional[dict]:
        """Readback for the deal's current state."""
        self._require(deal_id, owner)
        ev = self.store.current(deal_id)
        return render.readback(ev.state, ev.aux) if ev else None

    def list_deals(self, owner: str = "") -> list[dict]:
        """This device's deals, newest first."""
        return self.store.list_deals(owner)

    def deal(self, deal_id: str, owner: str = "") -> dict:
        """Envelope for the current state of a deal."""
        self._require(deal_id, owner)
        return self.envelope(deal_id, "view", [], [])

    def envelope(self, deal_id: Optional[str], intent: str, warnings: list[str],
                 trace: list[str], phone: Optional[str] = None) -> dict:
        """Build the response envelope from the store."""
        cur = self.store.current(deal_id) if deal_id else None
        base = self.store.baseline(deal_id, cur.version) if cur else None
        history = [{"version": e.version, "revision": e.revision, "intent": e.intent,
                    "transcript": e.transcript, "ref": ref_for(e.hash), "undone": e.undone,
                    "created_at": e.created_at, "state": e.state, "aux": e.aux}
                   for e in (self.store.events(deal_id) if deal_id else [])]
        return {
            "deal_id": deal_id,
            "version": cur.version if cur else 0,
            "revision": cur.revision if cur else 0,
            "intent": intent,
            "parser_mode": llm.mode()[0],
            "state": cur.state if cur else None,
            "aux": cur.aux if cur else transitions.empty_aux(),
            "baseline": base.state if base else None,
            "changes": transitions.diff(base.state if base else None, base.aux if base else None,
                                        cur.state if cur else None, cur.aux if cur else None),
            "warnings": warning_items(warnings),
            "trace": trace,
            "readback": render.readback(cur.state, cur.aux) if cur else None,
            "export": self._export(cur, phone),
            "history": history,
            "can_undo": bool(deal_id) and self.store.can_undo(deal_id),
            "can_redo": bool(deal_id) and self.store.can_redo(deal_id),
        }
