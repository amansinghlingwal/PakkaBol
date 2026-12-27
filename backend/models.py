"""Pydantic models (state, request, response).

`CommitmentState` is the strict seven-field schema from SPEC 3.1; `Aux` holds
sibling data that must never live inside the state (SPEC 3.2).
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Strict = ConfigDict(extra="forbid")


class WorkItem(BaseModel):
    """One line of work with its status relative to the baseline version."""

    model_config = Strict
    item: str
    status: Literal["added", "removed", "unchanged"]
    delta_amount: int = 0


class CommitmentState(BaseModel):
    """The commitment card: exactly seven fields."""

    model_config = Strict
    client_name: str = ""
    work_items: list[WorkItem] = Field(default_factory=list)
    previous_total: Optional[int] = None
    current_total: Optional[int] = None
    advance_due: Optional[int] = None
    deadline: str = ""
    missing_fields: list[str] = Field(default_factory=list)


class DateInfo(BaseModel):
    """A resolved date: ISO timestamp, display string and the phrase as spoken."""

    model_config = Strict
    iso: str
    display: str
    phrase: str


class Aux(BaseModel):
    """Auxiliary data stored next to the state.

    `item_amounts` remembers each item's last known amount so a later removal
    can show `-amount` even after the item was carried over as `unchanged`.
    """

    model_config = Strict
    advance_due_by: Optional[DateInfo] = None
    deadline_iso: Optional[str] = None
    item_amount_derived: dict[str, bool] = Field(default_factory=dict)
    item_amounts: dict[str, int] = Field(default_factory=dict)


class ParseRequest(BaseModel):
    """Body of POST /api/parse-commitment."""

    model_config = Strict
    transcript: str = Field(..., min_length=1, max_length=2000)
    deal_id: Optional[str] = None
    today: Optional[str] = None
    client_phone: Optional[str] = None


class ExportRequest(BaseModel):
    """Body of POST /api/deals/{deal_id}/export."""

    model_config = Strict
    client_phone: Optional[str] = None


class WarningItem(BaseModel):
    """A bilingual warning shown as an amber banner."""

    model_config = Strict
    code: str
    message_hi: str
    message_en: str


class Change(BaseModel):
    """A scalar field that differs from the baseline."""

    model_config = Strict
    field: str
    old: Any = None
    new: Any = None


class Readback(BaseModel):
    """Text for speech synthesis (Devanagari) and on-screen display (Roman)."""

    model_config = Strict
    lang: str = "hi-IN"
    tts_text: str
    display_text: str


class Export(BaseModel):
    """WhatsApp receipt text, click-to-chat URL and receipt reference."""

    model_config = Strict
    receipt_text: str
    wa_url: str
    ref: str


class HistoryEntry(BaseModel):
    """One event in a deal's history."""

    model_config = Strict
    version: int
    revision: int
    intent: str
    transcript: str
    ref: str
    undone: bool
    created_at: str
    state: Optional[CommitmentState] = None
    aux: Optional[Aux] = None


class Envelope(BaseModel):
    """Response shape shared by parse, deal, undo and redo routes."""

    model_config = Strict
    deal_id: Optional[str]
    version: int
    revision: int
    intent: str
    parser_mode: str
    state: Optional[CommitmentState]
    aux: Aux
    baseline: Optional[CommitmentState]
    changes: list[Change]
    warnings: list[WarningItem]
    trace: list[str]
    readback: Optional[Readback]
    export: Optional[Export]
    history: list[HistoryEntry]
    can_undo: bool
    can_redo: bool


class DealSummary(BaseModel):
    """Row of GET /api/deals."""

    model_config = Strict
    deal_id: str
    client_name: str
    version: int
    updated_at: str
    current_total: Optional[int]


class DemoPreset(BaseModel):
    """One of the three demo chips."""

    model_config = Strict
    id: str
    label_hi: str
    label_en: str
    transcript: str
