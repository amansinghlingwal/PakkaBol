"""V1->V2 diff, patch application, undo/redo, invariants.

Pure functions over plain dicts (state per SPEC 3.1, aux per 3.2). Undo/redo
(T4) only flip flags in the store, so they live in `store.py`; this module
covers T1 new_deal (with implied baseline), T2 scope_change, T3 patch, T5
no_change and the invariants I1-I5.
"""

from __future__ import annotations

import copy
from typing import Any, Optional

from .models import Aux, CommitmentState
from .parser import ParseResult

IMPLIED_ITEM = "Pehle ka kaam"
MONEY_FIELDS = ("previous_total", "current_total", "advance_due")
CHANGE_FIELDS = ("client_name", "current_total", "advance_due", "advance_due_by", "deadline")


def empty_aux() -> dict[str, Any]:
    """Fresh aux dict."""
    return Aux().model_dump()


def compute_missing(state: dict) -> list[str]:
    """I3: missing_fields derived from state, never stored independently."""
    missing = []
    if not state.get("client_name"):
        missing.append("client_name")
    if not state.get("work_items"):
        missing.append("work_items")
    if state.get("current_total") is None:
        missing.append("current_total")
    if state.get("advance_due") is None:
        missing.append("advance_due")
    if not state.get("deadline"):
        missing.append("deadline")
    return missing


def _add_warning(warnings: list[str], code: str) -> None:
    if code not in warnings:
        warnings.append(code)


def _sum_deltas(state: dict) -> int:
    return sum(it["delta_amount"] for it in state["work_items"])


def validate(state: dict, aux: dict, warnings: list[str], mismatch_code: str = "TOTAL_MISMATCH",
             trace: Optional[list[str]] = None) -> dict:
    """Enforce I1-I5 in place and return the state validated by Pydantic.

    I1: previous + Σ deltas == current when all deltas are attributed (else
    `mismatch_code`; the spoken total is trusted). I2: whole, non-negative
    rupees. I3: missing_fields recomputed. I5: advance must not exceed total.
    """
    trace = trace if trace is not None else []
    for key in MONEY_FIELDS:                                         # I2
        if state.get(key) is not None:
            state[key] = max(0, int(round(state[key])))
    for it in state["work_items"]:
        it["delta_amount"] = int(it["delta_amount"])
    prev, cur = state.get("previous_total"), state.get("current_total")
    if prev is not None and cur is not None and "DELTA_UNATTRIBUTED" not in warnings:
        if prev + _sum_deltas(state) != cur:                          # I1
            _add_warning(warnings, mismatch_code)
            trace.append(f"I1: {prev} + {_sum_deltas(state)} != {cur} -> {mismatch_code}")
    adv = state.get("advance_due")
    if adv is not None and cur is not None and adv > cur:            # I5
        _add_warning(warnings, "ADVANCE_EXCEEDS_TOTAL")
        trace.append(f"I5: advance {adv} > total {cur}")
    state["missing_fields"] = compute_missing(state)                 # I3
    CommitmentState.model_validate(state)
    Aux.model_validate(aux)
    return state


def _date_fields(slot: Optional[dict]) -> tuple[str, Optional[str]]:
    return (slot["display"], slot["iso"]) if slot else ("", None)


# ---------------------------------------------------------------------------
# T1 new_deal
# ---------------------------------------------------------------------------

def new_deal(p: ParseResult, warnings: list[str], trace: list[str]) -> tuple[dict, dict]:
    """T1: V1 from a parse. Items are `added` with their own amount (or 0)."""
    s = p.slots
    aux = empty_aux()
    items = []
    for op in p.item_ops:
        if op["op"] != "add":
            continue
        amount = op.get("amount") or 0
        items.append({"item": op["item"], "status": "added", "delta_amount": amount})
        if op.get("amount"):
            aux["item_amounts"][op["item"]] = op["amount"]
    total = s["current_total"]
    if total is None and items and all(it["delta_amount"] > 0 for it in items):
        total = sum(it["delta_amount"] for it in items)
        trace.append(f"T1: total = sum of item amounts = {total}")
    if total is not None and s["total_adjust"]:
        total += s["total_adjust"]
    deadline, deadline_iso = _date_fields(s["deadline"])
    state = {
        "client_name": s["client_name"] or "", "work_items": items, "previous_total": None,
        "current_total": total, "advance_due": s["advance_due"], "deadline": deadline,
        "missing_fields": [],
    }
    aux["advance_due_by"] = s["advance_due_by"]
    aux["deadline_iso"] = deadline_iso
    trace.append(f"T1: new deal V1 with {len(items)} item(s)")
    return validate(state, aux, warnings, trace=trace), aux


def implied_baseline(p: ParseResult, trace: list[str]) -> tuple[dict, dict]:
    """V1 written before T2 when 'pehle N bola tha' is spoken and no deal exists."""
    state = {
        "client_name": p.slots["client_name"] or "",
        "work_items": [{"item": IMPLIED_ITEM, "status": "unchanged", "delta_amount": 0}],
        "previous_total": None, "current_total": p.slots["previous_total"],
        "advance_due": None, "deadline": "", "missing_fields": [],
    }
    trace.append(f"T1: implied baseline V1 '{IMPLIED_ITEM}' = {p.slots['previous_total']}")
    aux = empty_aux()
    return validate(state, aux, []), aux


# ---------------------------------------------------------------------------
# T2 scope_change
# ---------------------------------------------------------------------------

def scope_change(base_state: dict, base_aux: dict, p: ParseResult, warnings: list[str],
                 trace: list[str]) -> tuple[dict, dict]:
    """T2: next version relative to `base_state` (the deal's current state)."""
    s = p.slots
    aux = copy.deepcopy(base_aux)
    aux["item_amount_derived"] = {}
    items = [{"item": it["item"], "status": "unchanged", "delta_amount": 0}
             for it in base_state["work_items"] if it["status"] != "removed"]
    trace.append(f"T2: carried {len(items)} item(s) as unchanged")
    unknown: list[dict] = []
    for op in p.item_ops:
        if op["op"] == "remove":
            target = next((it for it in items if it["item"] == op["item"]), None)
            if target is None:
                _add_warning(warnings, "ITEM_NOT_FOUND")
                continue
            target["status"] = "removed"
            target["delta_amount"] = -aux["item_amounts"].get(op["item"], 0)
            trace.append(f"T2: removed '{op['item']}' delta {target['delta_amount']}")
        elif op["op"] == "add":
            if any(it["item"].lower() == op["item"].lower() for it in items):
                continue
            entry = {"item": op["item"], "status": "added", "delta_amount": op.get("amount") or 0}
            items.append(entry)
            if op.get("amount"):
                aux["item_amounts"][op["item"]] = op["amount"]
            else:
                unknown.append(entry)

    prev = base_state.get("current_total")
    spoken_prev = s["previous_total"]
    if spoken_prev is not None and prev is not None and spoken_prev != prev:
        _add_warning(warnings, "BASELINE_MISMATCH")                  # I4
        trace.append(f"I4: spoken baseline {spoken_prev} != stored {prev}; trusting stored")
    if prev is None:
        prev = spoken_prev

    state = {
        "client_name": base_state.get("client_name") or s["client_name"] or "",
        "work_items": items, "previous_total": prev, "current_total": None,
        "advance_due": s["advance_due"] if s["advance_due"] is not None else base_state.get("advance_due"),
        "deadline": base_state.get("deadline", ""), "missing_fields": [],
    }
    if s["advance_due_by"] is not None:
        aux["advance_due_by"] = s["advance_due_by"]
    if s["deadline"] is not None:
        state["deadline"], aux["deadline_iso"] = _date_fields(s["deadline"])

    explicit = s["current_total"]
    known = sum(it["delta_amount"] for it in items if it not in unknown)
    if explicit is not None:
        state["current_total"] = explicit
    if len(unknown) == 1 and prev is not None and explicit is not None:   # derived delta rule
        derived = explicit - prev - known
        if derived > 0:
            unknown[0]["delta_amount"] = derived
            aux["item_amount_derived"][unknown[0]["item"]] = True
            aux["item_amounts"][unknown[0]["item"]] = derived
            trace.append(f"T2: derived delta '{unknown[0]['item']}' = {explicit} - {prev} - {known}"
                         f" = {derived}")
        else:
            _add_warning(warnings, "DELTA_UNATTRIBUTED")
    elif len(unknown) >= 2 and explicit is not None:
        _add_warning(warnings, "DELTA_UNATTRIBUTED")
        trace.append(f"T2: {len(unknown)} added items without amounts -> DELTA_UNATTRIBUTED")
    if explicit is None and prev is not None:
        # Never drop a known total because a new item came without a price: keep the
        # total, and let the next spoken total price that item (derived delta rule).
        state["current_total"] = prev + known + s["total_adjust"]
        trace.append(f"T2: total = {prev} + known deltas = {state['current_total']}")
        for entry in unknown:
            aux["item_amount_derived"][entry["item"]] = True
            trace.append(f"T2: '{entry['item']}' has no price yet; next total will set it")
    trace.append(f"T2: previous_total {prev} -> current_total {state['current_total']}")
    return validate(state, aux, warnings, "TOTAL_MISMATCH", trace), aux


# ---------------------------------------------------------------------------
# T3 patch
# ---------------------------------------------------------------------------

def patch(cur_state: dict, cur_aux: dict, p: ParseResult, warnings: list[str],
          trace: list[str]) -> tuple[dict, dict]:
    """T3: same version, apply only the fields the patch touches."""
    state = copy.deepcopy(cur_state)
    aux = copy.deepcopy(cur_aux)
    total_patched = False
    for op in p.patch_ops:
        kind = op["op"]
        if kind == "set_total":
            state["current_total"] = op["value"]
            total_patched = True
        elif kind == "adjust_total":
            if state["current_total"] is None:
                trace.append("T3: adjust_total ignored (no total yet)")
                continue
            state["current_total"] += op["value"]
            total_patched = True
        elif kind == "set_advance":
            state["advance_due"] = op["value"]
        elif kind == "set_advance_by":
            aux["advance_due_by"] = op["value"]
        elif kind == "set_deadline":
            state["deadline"], aux["deadline_iso"] = _date_fields(op["value"])
        elif kind == "set_client":
            state["client_name"] = op["value"]
        elif kind == "set_item_amount":
            _set_item_amount(state, aux, op["item"], op["value"], trace)
        else:
            continue
        trace.append(f"T3: {kind} {op.get('item', '')} {op['value'] if 'value' in op else ''}".rstrip())

    prev = state.get("previous_total")
    if total_patched and prev is not None and state["current_total"] is not None:
        derived = [it for it in state["work_items"]
                   if it["status"] == "added" and aux["item_amount_derived"].get(it["item"])]
        if len(derived) == 1:
            others = sum(it["delta_amount"] for it in state["work_items"] if it is not derived[0])
            new_delta = state["current_total"] - prev - others
            if new_delta > 0:
                derived[0]["delta_amount"] = new_delta
                aux["item_amounts"][derived[0]["item"]] = new_delta
                trace.append(f"T3: recomputed derived delta '{derived[0]['item']}' = {new_delta}")
    return validate(state, aux, warnings, "DELTA_UNATTRIBUTED", trace), aux


def _set_item_amount(state: dict, aux: dict, item: str, value: int, trace: list[str]) -> None:
    target = next((it for it in state["work_items"] if it["item"] == item), None)
    if target is None:
        return
    aux["item_amounts"][item] = value
    aux["item_amount_derived"].pop(item, None)
    if target["status"] == "added":
        target["delta_amount"] = value
    prev = state.get("previous_total")
    if prev is not None:
        state["current_total"] = prev + _sum_deltas(state)
        trace.append(f"T3: total recomputed by I1 = {state['current_total']}")
    elif state["work_items"] and all(it["delta_amount"] > 0 for it in state["work_items"]):
        state["current_total"] = _sum_deltas(state)
        trace.append(f"T3: total = sum of item amounts = {state['current_total']}")


# ---------------------------------------------------------------------------
# Diff
# ---------------------------------------------------------------------------

def _field_value(state: dict, aux: dict, field: str) -> Any:
    if field == "advance_due_by":
        return (aux.get("advance_due_by") or {}).get("display")
    value = state.get(field)
    return None if value == "" else value


def diff(baseline: Optional[dict], baseline_aux: Optional[dict], state: Optional[dict],
         aux: Optional[dict]) -> list[dict]:
    """Scalar fields that differ from the baseline (empty when there is no baseline)."""
    if baseline is None or state is None:
        return []
    changes = []
    for f in CHANGE_FIELDS:
        old = _field_value(baseline, baseline_aux or {}, f)
        new = _field_value(state, aux or {}, f)
        if old != new:
            changes.append({"field": f, "old": old, "new": new})
    return changes
