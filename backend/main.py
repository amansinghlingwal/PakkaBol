"""FastAPI app, routes, static mount.

API routes live under /api; the frontend/ directory (resolved relative to
this file, not the working directory) is served at /.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import llm
from .engine import DEMO_PRESETS, ApiError, Engine
from .models import (DealSummary, DemoPreset, Envelope, Export, ExportRequest, ParseRequest,
                     Readback)
from .security import ProtectionMiddleware, clean_device_id, env_int
from .store import Store

logging.basicConfig(level=logging.INFO)
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def create_app(db_path: Optional[str] = None) -> FastAPI:
    """Build the app. The store opens lazily on first use (DB_PATH, with fallback)."""
    # No interactive API docs on a public server: they advertise every route to scanners.
    app = FastAPI(title="PakkaBol", version="1.0.0", docs_url=None, redoc_url=None,
                  openapi_url=None)
    holder: dict[str, Engine] = {}

    def engine() -> Engine:
        if "engine" not in holder:
            holder["engine"] = Engine(Store(db_path))
        return holder["engine"]

    app.state.engine = engine

    def owner_of(device: Optional[str]) -> str:
        return clean_device_id(device)

    def caller_of(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status, content=exc.body())

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError):
        code = "INVALID_REQUEST"
        for err in exc.errors():
            if "transcript" in err.get("loc", ()):
                code = "TRANSCRIPT_TOO_LONG" if err.get("type") == "string_too_long" \
                    else "EMPTY_TRANSCRIPT"
                break
        return JSONResponse(status_code=422, content=ApiError(422, code).body())

    api = APIRouter(prefix="/api")

    @api.get("/health")
    def health() -> dict:
        """Liveness plus the parser mode shown in the status pill."""
        mode, label = llm.mode()
        return {"status": "ok", "mode": mode, "mode_label": label}

    @api.get("/demo", response_model=list[DemoPreset])
    def demo() -> list[dict]:
        """The three demo presets."""
        return DEMO_PRESETS

    # Every deal route is scoped to the caller's device id (X-Device-Id header), so one
    # visitor cannot list or open another visitor's deals.
    @api.post("/parse-commitment", response_model=Envelope)
    def parse_commitment(req: ParseRequest, request: Request,
                         x_device_id: Optional[str] = Header(None)) -> dict:
        """Parse one utterance and apply it to the active (or a new) deal."""
        return engine().parse_commitment(req.transcript, req.deal_id, req.today, req.client_phone,
                                         owner=owner_of(x_device_id), caller=caller_of(request))

    @api.get("/deals", response_model=list[DealSummary])
    def deals(x_device_id: Optional[str] = Header(None)) -> list[dict]:
        """This device's deals, newest first."""
        return engine().list_deals(owner_of(x_device_id))

    @api.get("/deals/{deal_id}", response_model=Envelope)
    def deal(deal_id: str, x_device_id: Optional[str] = Header(None)) -> dict:
        """Current state of a deal."""
        return engine().deal(deal_id, owner_of(x_device_id))

    @api.post("/deals/{deal_id}/undo", response_model=Envelope)
    def undo(deal_id: str, x_device_id: Optional[str] = Header(None)) -> dict:
        """Undo the latest event."""
        return engine().undo(deal_id, owner_of(x_device_id))

    @api.post("/deals/{deal_id}/redo", response_model=Envelope)
    def redo(deal_id: str, x_device_id: Optional[str] = Header(None)) -> dict:
        """Redo the most recently undone event."""
        return engine().redo(deal_id, owner_of(x_device_id))

    @api.get("/deals/{deal_id}/export", response_model=Optional[Export])
    def export(deal_id: str, x_device_id: Optional[str] = Header(None)) -> Optional[dict]:
        """WhatsApp receipt for the current state."""
        return engine().export(deal_id, owner=owner_of(x_device_id))

    # The client's number comes in the body: servers and proxies write every URL to their logs.
    @api.post("/deals/{deal_id}/export", response_model=Optional[Export])
    def export_to_client(deal_id: str, req: ExportRequest,
                         x_device_id: Optional[str] = Header(None)) -> Optional[dict]:
        """The same receipt, with the client's number in the WhatsApp link."""
        return engine().export(deal_id, req.client_phone, owner_of(x_device_id))

    @api.get("/deals/{deal_id}/readback", response_model=Optional[Readback])
    def readback(deal_id: str, x_device_id: Optional[str] = Header(None)) -> Optional[dict]:
        """Readback text for the current state."""
        return engine().readback(deal_id, owner_of(x_device_id))

    app.include_router(api)
    app.add_middleware(
        ProtectionMiddleware,
        max_body=env_int("MAX_BODY_BYTES", 16_384),
        write_per_min=env_int("RATE_WRITES_PER_MIN", 30),
        write_per_day=env_int("RATE_WRITES_PER_DAY", 1_000),
        read_per_min=env_int("RATE_READS_PER_MIN", 120),
    )
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True, check_dir=False),
              name="frontend")
    return app


app = create_app()
