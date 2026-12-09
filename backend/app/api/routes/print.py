# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Print, printer resume, and the render routes (preview PNG and the cart check)."""

from __future__ import annotations

import io
import logging
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.print_errors import print_error_response, print_error_responses
from app.api.routes.lookup import answered
from app.api.tape_guard import require_tape_printer
from app.auth.dependencies import AuthContext, charge_lookup_fan_out, check_printer_access
from app.auth.scope_deps import require_print, require_read
from app.db.session import get_session
from app.integrations.links import preview_qr_for, qr_payload_for
from app.repositories import printer_state as printer_state_repo
from app.repositories import printers as printers_repo
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.schemas.print_request import LOOKUP_IDENTIFIER_MAX, PrintRequest, RawLabelData
from app.schemas.print_response import PrintJobResponse
from app.schemas.render_check import RenderCheckRequest, RenderCheckResponse
from app.services import render_slots
from app.services.layout_engine import LayoutEngine
from app.services.lookup_service import AppLookupService
from app.services.print_error_codes import KNOWN_PRINT_ERROR_TYPES
from app.services.print_queue import PrinterAlreadyActiveError
from app.services.print_service import content_type_for_data
from app.services.render_check import check_items, distinct_lookup_count, validate_layout
from app.sheets.errors import MediaKindMismatchError

_log = logging.getLogger(__name__)

router = APIRouter()
# `router` spells the full path in each decorator (/api/v1/print, /api/v1/printer/resume);
# `render_router` carries the prefix for POST /api/v1/render/preview.
render_router = APIRouter(prefix="/api/v1")

# Stateless (reads the settings at construction), like the lookup routes' instance.
_lookup_service = AppLookupService()


QR_WITHHELD_HEADER = "X-Labelyard-QR"
FALLBACK_HEADER = "X-Labelyard-Fallback"
"""Answered with ``spool_basic`` when a spool layout fell back to it (#503), as a print does."""
"""Set to ``withheld`` when the preview draws a stand-in code instead of the printed one."""


def _check_default_printer(http: Request, auth: AuthContext) -> None:
    """403 when the key may not use the default printer these routes act on."""
    printer_id = getattr(http.app.state, "printer_id", None)
    if printer_id is not None:
        check_printer_access(auth, UUID(str(printer_id)), default_printer=True)


class _PrinterResumeResponse(BaseModel):
    """200 response body for POST /api/v1/printer/resume."""

    printer_id: UUID | str
    state: str


@router.post(
    "/api/v1/print",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PrintJobResponse,
    tags=["print"],
    responses=print_error_responses(
        "envelope",
        extra={
            409: "`media_kind_mismatch`: the default printer is a page printer (IPP).",
            503: "`no_tape_printer`: no tape printer is configured.",
        },
    ),
    summary="Submit a print job",
    description=(
        "Submit a label-print job.  The job is queued and dispatched "
        "asynchronously by the queue worker.  Returns 202 with the new "
        "job's UUID and state ``queued``.  Returns 4xx/5xx on printer "
        "errors (tape mismatch, offline, cover open, etc.)."
    ),
)
async def create_print_job(
    request: PrintRequest,
    http: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    _auth: Annotated[AuthContext, Depends(require_print)],
) -> Any:
    _check_default_printer(http, _auth)
    default_id = getattr(http.app.state, "printer_id", None)
    default = (
        None if default_id is None else await printers_repo.get(session, UUID(str(default_id)))
    )
    await session.commit()  # no read transaction stays open while the label is queued
    if default is not None:
        try:
            require_tape_printer(default)  # a default that is a page printer prints no tape
        except MediaKindMismatchError as exc:
            return JSONResponse(status_code=exc.status, content=exc.to_http().detail)
    service = http.app.state.print_service
    if service is None:
        # No tape printer is wired (fresh install, or only IPP page printers): nothing can
        # take a label job. Same body shape as the other errors of this route.
        return JSONResponse(
            status_code=503,
            content={
                "error_code": "no_tape_printer",
                "error_message": "No tape printer is configured for label printing.",
            },
        )
    try:
        job_id = await service.submit_print_job(
            request, api_key_id=_auth.api_key_id, source_ip=_auth.ip
        )
    except KNOWN_PRINT_ERROR_TYPES as exc:
        return print_error_response(exc, http)
    # Phase 2: submit_print_job gibt jetzt UUID zurück; Response-Schema erwartet str.
    return PrintJobResponse(job_id=str(job_id), status="queued")


@router.post(
    "/api/v1/printer/resume",
    status_code=status.HTTP_200_OK,
    response_model=_PrinterResumeResponse,
    tags=["print"],
    summary="Resume the printer queue",
    description=(
        "Resume the printer queue after a recoverable error halted it "
        "(tape empty, cover open, tape mismatch, printer offline).  "
        "Returns 200 with the printer ID and state ``active``.  "
        "Returns 404 when no printer is configured.  "
        "Returns 409 when the printer is already active."
    ),
)
async def resume_printer(
    http: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    _auth: Annotated[AuthContext, Depends(require_print)],
) -> _PrinterResumeResponse | JSONResponse:
    """Resume the printer queue after a recoverable error halted it.

    Recoverable errors (TapeEmpty, CoverOpen, TapeMismatch, PrinterOffline)
    pause the printer worker. After the user fixes the underlying issue
    (changes tape, closes cover, reconnects), they call this endpoint to
    unblock subsequent jobs in the queue.

    Returns 200 with ``{ "printer_id": ..., "state": "active" }``.
    Returns 404 if no printer is configured.
    Returns 409 if the printer is already active.
    """
    queue = http.app.state.print_queue
    printer_id = getattr(http.app.state, "printer_id", None)
    if printer_id is None:
        raise HTTPException(status_code=404, detail="no printer configured")
    check_printer_access(_auth, UUID(str(printer_id)), default_printer=True)
    # Same effect as POST /api/v1/printers/{id}/resume: clear the persisted flag too.
    await printer_state_repo.set_paused(session, printer_id, False)
    try:
        await queue.resume_printer(printer_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail=f"unknown printer_id: {printer_id}",
        ) from exc
    except PrinterAlreadyActiveError:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"error_code": "already_active", "error_message": "Printer is already active"},
        )
    return _PrinterResumeResponse(printer_id=printer_id, state="active")


class PreviewItem(BaseModel):
    """The integration item a preview draws (#247): the server computes its QR payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    app: str = Field(max_length=32, description="The integration (``snipeit``, ``grocy``, …)")
    id: str = Field(max_length=LOOKUP_IDENTIFIER_MAX, description="The item, as for the lookup")


class _PreviewRequest(BaseModel):
    """Request body for POST /render/preview.

    Phase 1k.1a (Task 25): render-only endpoint — no printer, no queue, no DB.
    """

    content_type: ContentType
    data: RawLabelData
    tape_mm: int = 12
    orientation: LabelOrientation | None = None
    """``across``/``along`` (#258); omitted: the tape default (62 mm across, else along).
    The preview never applies a printer's stored default: send it explicitly."""
    layout_preset: QlLayoutPreset | None = None
    """QL 62 mm across-width preset; omitted: ``compact``."""
    item: PreviewItem | None = None
    """An integration item (#247, ADR 0033): the server looks it up and draws the QR payload a
    print of it carries; ``data.qr_payload`` is then ignored. Omitted: ``data`` as sent."""


def _render_refused(status_code: int, code: str, message: str) -> JSONResponse:
    """The answer when no render slot serves the preview (the envelope of this route)."""
    return JSONResponse(
        status_code=status_code, content={"error_code": code, "error_message": message}
    )


@render_router.post(
    "/render/preview",
    tags=["print"],
    summary="Render a label preview as PNG",
    description=(
        "Render a label using the LayoutEngine and return the result as a "
        "PNG image (no printer interaction, no job created).  "
        "Useful for UI preview and debugging.  "
        "Renders through the same engine call as a print job, so ``orientation`` and "
        "``layout_preset`` give the exact image the job would print (an ``along`` image is "
        "the landscape band before the printer backend rotates it).  "
        "Returns 422 when ``data`` is missing fields required by ``content_type`` or the "
        "QR payload does not fit the fixed QR code (``qr_payload_too_long``).  "
        "Returns 409 when ``tape_mm`` is not a supported tape width or the orientation is "
        "not available for it.  "
        "With ``item`` the server looks the item up (the same lookup, errors and rate limit as "
        "``GET /api/v1/lookup/{app}/{id}``: 404, 422, 502, 503) and draws the QR payload a print "
        "of the item carries; a ``data.qr_payload`` sent with it is ignored.  A caller that "
        "cannot print (read scope) gets that code only under the integration's web address; "
        "while there is none, the image carries a stand-in code of the same size and the "
        "answer the header ``X-Labelyard-QR: withheld``.  With ``item``, a spool layout for a "
        "spool the integration returns no spool data for is drawn as ``spool_basic``, as a "
        "print draws it, and the answer carries the header ``X-Labelyard-Fallback: "
        "spool_basic``.  Without ``item`` the label is drawn from ``data`` as sent."
    ),
    response_class=Response,
    responses={
        200: {
            "content": {"image/png": {}},
            "description": "PNG label bitmap",
            "headers": {
                QR_WITHHELD_HEADER: {
                    "description": "``withheld``: a stand-in QR (read scope, no web address)",
                    "schema": {"type": "string", "enum": ["withheld"]},
                },
                FALLBACK_HEADER: {
                    "description": (
                        "``spool_basic``: the spool layout asked for fell back to it, the "
                        "integration returned no spool data for the item"
                    ),
                    "schema": {"type": "string", "enum": ["spool_basic"]},
                },
            },
        },
        404: {"description": "``item`` names an item the integration does not have"},
        409: {"description": "Unsupported tape width or orientation"},
        422: {"description": "Data missing required fields, or QR payload too long"},
        429: {"description": "A render of this key is in progress (`too-many-previews`)"},
        502: {"description": "``item``: the integration failed or could not be reached"},
        503: {
            "description": (
                "``item``: the integration is not configured, or no render slot is free "
                "(`render-unavailable`)"
            )
        },
        504: {"description": "The preview took too long to draw (`render-timeout`)"},
    },
)
async def render_preview(
    body: _PreviewRequest,
    http: Request,
    _auth: Annotated[AuthContext, Depends(require_read)],
) -> Response:
    """Render a label preview without touching the printer or DB.

    Uses a fresh LayoutEngine instance so that this endpoint works even
    when no printer is configured (dev / CI mode).

    Returns 200 with Content-Type: image/png on success.
    Returns 409 (unsupported_tape) when tape_mm is not in TAPE_GEOMETRY.
    Returns 422 (content_type_data_mismatch) when data is missing fields for content_type.
    """
    engine = LayoutEngine()
    qr_payload = body.data.qr_payload
    withheld = False
    found: LabelData | None = None
    if body.item is not None:
        # ADR 0033: the code a print of this item carries, never one the client chose. One
        # lookup, paid by the request's own token like GET /api/v1/lookup/{app}/{id}.
        found = await answered(_lookup_service.lookup(body.item.app, body.item.id))
        settings = getattr(http.app.state, "settings_store", None)
        qr_payload = qr_payload_for(body.item.app, body.item.id, found, settings)
        # A caller that cannot print must not read an internal base address from the image:
        # the web form if there is one, else a stand-in code (header below).
        qr_payload, withheld = preview_qr_for(_auth, body.item.app, qr_payload, settings)
    label_data = LabelData(
        primary_id=body.data.primary_id or (found.primary_id if found else None),
        title=body.data.title or (found.title if found else None),
        qr_payload=qr_payload,
        source_app="preview",
        secondary=body.data.secondary,
        items=body.data.items,
        swatch=body.data.swatch or (found.swatch if found else None),
    )
    # #503: what the print draws. A spool layout for an item the integration returns no spool data
    # for is drawn as ``spool_basic``; data sent without ``item`` is drawn as sent.
    drawn_as, fallback = content_type_for_data(
        body.content_type, label_data, from_lookup=body.item is not None
    )

    def _render() -> bytes:
        # Same code path as a print job (#258): the job renders with the same engine call.
        image = engine.render(
            body.tape_mm,
            drawn_as,
            label_data,
            orientation=body.orientation,
            preset=body.layout_preset,
        )
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        return buf.getvalue()

    # The draw is CPU-bound (QR generation, font rendering, PNG encoding), so it runs in a thread
    # under a render slot (``render_slots``): a preview of a hostile label can no longer fill the
    # shared thread pool, and a key with a stuck render is refused (audit 1.8.0 run 2, R2-1).
    # Errors are raised from the thread and re-raised here for structured handling.
    # NOTE: We do NOT expose str(exc) directly to the client — CodeQL CWE-209:
    # raw exception strings may contain stack trace fragments or internal paths.
    try:
        png_bytes: bytes = await render_slots.render_bounded(
            _render,
            label="tape preview",
            owner=render_slots.owner_of(_auth.api_key_id, _auth.session_id),
        )
    except KNOWN_PRINT_ERROR_TYPES as exc:
        # The shared table (#378): fixed texts, structured detail in ``error_detail``.
        return print_error_response(exc, http)
    except render_slots.RenderTimeoutError:
        return _render_refused(504, "render-timeout", "The preview took too long to draw.")
    except render_slots.RenderUnavailableError:
        return _render_refused(
            503, "render-unavailable", "The hub cannot draw a preview right now. Try again later."
        )
    except render_slots.OwnerRenderStuckError:
        return _render_refused(
            429,
            "too-many-previews",
            "A render of this key is in progress. Try again later.",
        )

    headers = {QR_WITHHELD_HEADER: "withheld"} if withheld else {}
    if fallback is not None:
        headers[FALLBACK_HEADER] = str(drawn_as)
    return Response(content=png_bytes, media_type="image/png", headers=headers or None)


@render_router.post(
    "/render/check",
    tags=["print"],
    summary="Check cart items against the layout before printing",
    description=(
        "Looks up every distinct item once (at most eight lookups at a time), draws it for "
        "``tape_mm`` with the given ``orientation`` and ``layout_preset``, and answers one "
        "verdict per item in request order.  A failing item does not fail the request: "
        "its result carries ``error_code`` (``qr_payload_too_long``, "
        "``content_type_data_mismatch``, ``integration_item_not_found``, "
        "``integration_unknown_app``, ``integration_lookup_failed``, "
        "``integration_not_configured``, ``lookup-timeout``: not looked up within "
        "``integrations.lookup_batch_deadline_s``) and, where it helps, ``error_detail``.  "
        "Returns 409 (``unsupported_tape``) before any lookup when the tape width or the "
        "orientation is not available.  Rate limit: the request's own token pays for the first "
        "distinct lookup, each further one takes another token from the key's bucket (never "
        "more than a full bucket); a request the remaining budget cannot cover is refused with "
        "429 ``rate_limit_exceeded`` before any lookup.  "
        "Nothing is printed and no job is created."
    ),
    response_model=RenderCheckResponse,
    responses={
        409: {"description": "Unsupported tape width or orientation (`unsupported_tape`)"},
        429: {
            "description": "The key's rate limit cannot cover the lookups (`rate_limit_exceeded`)"
        },
        422: {"description": "Invalid body: no items, more than 50, or an identifier too long"},
    },
)
async def render_check(
    body: RenderCheckRequest,
    http: Request,
    auth: Annotated[AuthContext, Depends(require_read)],
) -> RenderCheckResponse | JSONResponse:
    """Per-item verdicts for a cart; the tape is checked before the first lookup."""
    try:
        validate_layout(body)  # a request that cannot succeed costs neither tokens nor lookups
        # The request's token pays for one lookup; the rest is charged like GET lookups.
        charge_lookup_fan_out(auth, distinct_lookup_count(body))
        return await check_items(body, _lookup_service)
    except KNOWN_PRINT_ERROR_TYPES as exc:
        # A failing item is a verdict; what escapes check_items answers from the shared table.
        return print_error_response(exc, http)
