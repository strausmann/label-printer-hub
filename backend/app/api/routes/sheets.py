# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Sheet API (spec 15): physical sheets, cell marking and the reprint lookup.

Reads need ``read`` scope; every write needs ``print`` (OC-11), except discard, which needs
``admin`` (#264: a discard retires the code for good). Sheets carry no printer restriction
(OC-37). The routes stay thin: parse, call the sheet service, map ``SheetApiError``
to the existing error shape. ``GET /sheets/next-code`` is declared before ``/{code}``.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.identity_hold import ensure_sheet_not_held
from app.api.pagination import next_link
from app.api.routes.sheet_common import actor, mapped, usable_printer
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin, require_print, require_read
from app.db import engine as db_engine
from app.db.session import get_session
from app.integrations.links import cell_link_for, preview_label_data, redact_label_data
from app.models.printer import is_page_printer
from app.models.sheet import SheetCell, SheetType
from app.printer_backends.exceptions import ContentTypeDataMismatchError
from app.schemas.sheets import (
    CellHitRead,
    CellLabel,
    CellLabelRead,
    CellNumbers,
    CellRead,
    CellSummary,
    MarginBandsMm,
    MarginCheckRead,
    MarkRequest,
    NextCode,
    PageJobQueued,
    PurgeRequest,
    PurgeResult,
    PurgeSkip,
    ResolveAllRequest,
    ResolveRequest,
    SheetBackPrint,
    SheetCreate,
    SheetCreated,
    SheetRead,
    SheetSummary,
)
from app.services import render_slots
from app.services.event_bus import EventBus
from app.sheets import cell_label, exchange, print_service
from app.sheets import sheet_service as ss
from app.sheets import type_service as ts
from app.sheets.cell_render import content_box
from app.sheets.errors import (
    CellLabelNotRecordedError,
    CellPreviewUnavailableError,
    MediaKindMismatchError,
)
from app.sheets.geometry import hmm_to_mm
from app.sheets.limits import LIST_PAGE_MAX
from app.sheets.print_service import RenderTimeoutApiError, RenderUnavailableApiError
from app.sheets.reservation import NewSheetIn
from app.sheets.sheet_service import MarkedCell

router = APIRouter(tags=["sheets"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
ReadDep = Annotated[AuthContext, Depends(require_read)]
PrintDep = Annotated[AuthContext, Depends(require_print)]
AdminDep = Annotated[AuthContext, Depends(require_admin)]
CodePath = Annotated[
    str,
    Path(
        max_length=24,
        pattern=r"^[A-Z][A-Z0-9]{1,9}-[0-9]{4,}$",
        description="Sheet code, e.g. `L4736-0002`.",
    ),
]
_NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"description": "Sheet not found."}}
_WRITE_ERRORS: dict[int | str, dict[str, Any]] = {
    **_NOT_FOUND,
    409: {"description": "Sheet is discarded, or the cells are in the wrong state."},
    422: {"description": "A cell number is outside the sheet."},
}


def _bus(request: Request) -> EventBus | None:
    bus: EventBus | None = getattr(request.app.state, "event_bus", None)
    return bus


def _type_label(t: SheetType) -> str:
    codes = list(t.product_codes)
    if t.vendor and codes:
        return f"{t.vendor} {codes[0]}"
    return codes[0] if codes else t.key


_CellState = Literal["reserved", "used", "unconfirmed"]
_CELL_STATES: dict[str, _CellState] = {
    "reserved": "reserved",
    "used": "used",
    "unconfirmed": "unconfirmed",
}
_SHEET_STATES: dict[str, Literal["active", "discarded"]] = {
    "active": "active",
    "discarded": "discarded",
}
_PLACEMENTS: dict[str, Literal["cell", "margin", "manual", "back_side"]] = {
    "cell": "cell",
    "margin": "margin",
    "manual": "manual",
    "back_side": "back_side",
}

_BACK_SIDE_STATES: dict[str, Literal["pending", "confirmed"]] = {
    "pending": "pending",
    "confirmed": "confirmed",
}


def _cell_state(value: str) -> _CellState:
    """A stored cell state as the API type; an unknown value is a bug, not a 200."""
    return _CELL_STATES[value]


def _summary(row: ss.SheetListRow | ss.SheetDetail) -> SheetSummary:
    return SheetSummary(
        code=row.sheet.code,
        type_key=row.type.key,
        type_label=_type_label(row.type),
        version=row.version.version,
        label_w=hmm_to_mm(row.version.label_w),
        label_h=hmm_to_mm(row.version.label_h),
        total=row.total,
        used=row.used,
        reserved=row.reserved,
        unconfirmed=row.unconfirmed,
        free=row.free,
        state=_SHEET_STATES[row.sheet.state],
        last_used_at=row.sheet.last_used_at,
        back_side_missing=ss.back_side_missing(row.sheet),
    )


def _cell_read(c: SheetCell) -> CellRead:
    summary = cell_label.summary_of(cell_label.readable(c.label))
    return CellRead(
        cell=c.cell_no,
        state=_cell_state(c.state),
        source=c.source,
        purpose=c.purpose,
        ref=c.ref,
        marked_by_hand=c.marked_by_hand,
        is_id_cell=ss.is_id_cell(c),
        job_id=c.job_id,
        updated_at=c.updated_at,
        printed_at=c.printed_at,
        # #248: the grid's text only; the full label is its own read
        summary=None
        if summary is None
        else CellSummary(first_line=summary[0], content_type=summary[1]),
    )


def _read(detail: ss.SheetDetail) -> SheetRead:
    return SheetRead(
        **dict(_summary(detail)),  # the raw field values, not a serialised dump
        id_placement=_PLACEMENTS[detail.sheet.id_placement],
        id_printed=detail.sheet.id_printed,
        back_side_state=_BACK_SIDE_STATES.get(detail.sheet.back_side_state or ""),
        feed_mark_printed=detail.sheet.feed_mark_printed,
        note=detail.sheet.note,
        geometry=exchange.geometry_to_doc(ts.version_geometry(detail.version)),
        cells=[_cell_read(c) for c in detail.cells],
        discarded_at=detail.sheet.discarded_at,
    )


def _created(detail: ss.SheetDetail, job_id: UUID | None) -> SheetCreated:
    return SheetCreated(**dict(_read(detail)), job_id=job_id)


_LIST_HEADERS: dict[str, Any] = {
    "Link": {
        "description": (
            'The next page, `<…?limit=…&offset=…>; rel="next"` (a relative reference with the '
            "other query parameters kept); absent on the last page."
        ),
        "schema": {"type": "string"},
    },
    "X-Used-Up-Hidden": {
        "description": (
            "Only with `hide_used_up=true`: how many sheets matching the other filters it left "
            "out, over all pages."
        ),
        "schema": {"type": "integer"},
    },
}


@router.get(
    "/api/v1/sheets",
    response_model=list[SheetSummary],
    summary="List sheets",
    description=(
        "At most `limit` sheets (default and largest 500) in the order: sheets with at least "
        "`free_at_least` free cells first, then the most free, then by code. When more match, "
        'the `Link` header names the next page (`rel="next"`); the body stays a list. Every '
        "filter is applied before the page is cut, so a page is never thinned out. `state=full` "
        "and `hide_used_up` look at active sheets without a free cell; `back_missing` keeps "
        "active sheets whose code on the back is not confirmed yet. Each page is a snapshot at its "
        "own request: a sheet that changes between two requests can move to another page, so a "
        "client that reads every page de-duplicates by `code`. Sheets carry no printer "
        "restriction (OC-37)."
    ),
    responses={200: {"headers": _LIST_HEADERS}},
)
async def list_sheets(
    request: Request,
    response: Response,
    session: SessionDep,
    _auth: ReadDep,
    type_key: Annotated[
        str | None, Query(alias="type", max_length=64, description="Sheet type key.")
    ] = None,
    free_at_least: Annotated[int | None, Query(ge=0, le=400)] = None,
    state: Annotated[Literal["active", "full", "discarded", "all"], Query()] = "active",
    q: Annotated[str | None, Query(max_length=24, description="Part of the code.")] = None,
    back_missing: Annotated[
        bool, Query(description="Only sheets whose code on the back is not confirmed yet.")
    ] = False,
    hide_used_up: Annotated[
        bool, Query(description="Leave out active sheets without a free cell.")
    ] = False,
    limit: Annotated[int, Query(ge=1, le=LIST_PAGE_MAX)] = LIST_PAGE_MAX,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[SheetSummary]:
    with mapped():
        page = await ss.list_sheets(
            session,
            type_key=type_key,
            free_at_least=free_at_least,
            state=state,
            q=q,
            back_missing=back_missing,
            hide_used_up=hide_used_up,
            limit=limit,
            offset=offset,
        )
    response.headers.update(next_link(request, limit=limit, offset=offset, has_more=page.has_more))
    if page.used_up_hidden is not None:
        response.headers["X-Used-Up-Hidden"] = str(page.used_up_hidden)
    return [_summary(r) for r in page.rows]


@router.post(
    "/api/v1/sheets/purge",
    response_model=PurgeResult,
    summary="Purge sheets discarded long ago",
    description=(
        "Deletes discarded sheets that were discarded more than `older_than_days` days ago, with "
        "their cells, oldest discard first, at most `limit` (default and largest 1000) per call; "
        "`more` says further sheets match. `dry_run` defaults to true: the answer lists the codes "
        "and nothing is deleted. Active sheets are never touched. A purged code is never issued "
        "again, and jobs that name a purged sheet keep their payload (a retry answers 409 "
        "`sheet_purged`). With `codes` (the codes a dry run showed) only those sheets are "
        "purged, each only while it still matches; the others are listed in `skipped` with the "
        "reason. Needs admin scope."
    ),
    responses={403: {"description": "Not an admin key."}},
)
async def purge_sheets(body: PurgeRequest, session: SessionDep, _auth: AdminDep) -> PurgeResult:
    with mapped():
        out = await ss.purge_discarded(
            session,
            older_than_days=body.older_than_days,
            limit=body.limit,
            dry_run=body.dry_run,
            codes=body.codes,
        )
    return PurgeResult(
        codes=out.codes,
        dry_run=body.dry_run,
        more=out.more,
        skipped=[PurgeSkip(code=c, reason=r) for c, r in out.skipped],  # type: ignore[arg-type]
    )


@router.get(
    "/api/v1/sheets/next-code",
    response_model=NextCode,
    summary="The code a new sheet of a type would probably get",
    responses={404: {"description": "Sheet type not found."}},
)
async def next_code(
    session: SessionDep,
    _auth: ReadDep,
    type_key: Annotated[str, Query(alias="type", max_length=64, description="Sheet type key.")],
) -> NextCode:
    with mapped():
        return NextCode(code=await ss.peek_next_code(session, type_key), hint="probable")


def _language(request: Request) -> str | None:
    language = request.app.state.settings_store.get("general.language")
    return None if language is None else str(language)


@router.get(
    "/api/v1/sheets/margin-check",
    response_model=MarginCheckRead,
    summary="Where the margin ID and the feed mark of a new sheet would go on a printer",
    description=(
        "What the first job of a new sheet of the type would do on this printer and tray: the "
        "band and corner of the margin ID, whether a QR is drawn next to it, and whether the "
        "feed-direction mark prints (in the hub's current language). `printable=false` means no "
        "margin band is deep enough: the sheet can still be created and the ID added by hand. "
        "Read-only."
    ),
    responses={
        403: {"description": "These credentials may not use this printer."},
        404: {"description": "Unknown printer (`printer_not_found`) or sheet type."},
        409: {"description": "Not a page printer (`media_kind_mismatch`) or it is disabled."},
        422: {"description": "Invalid request (`invalid_request`) or an unknown tray."},
    },
)
async def margin_check(
    request: Request,
    session: SessionDep,
    auth: ReadDep,
    type_key: Annotated[str, Query(alias="type", max_length=64, description="Sheet type key.")],
    printer: Annotated[str, Query(min_length=1, max_length=100, description="Slug or UUID.")],
    tray: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> MarginCheckRead:
    with mapped():
        found = await usable_printer(session, auth, printer)
        check = await print_service.margin_check(
            session, printer=found, type_key=type_key, tray=tray, language=_language(request)
        )
    return MarginCheckRead(
        bands_mm=MarginBandsMm(**check.bands_mm),
        band=check.band,
        corner=check.corner,
        usable_mm=check.usable_mm,
        qr=check.qr,
        printable=check.printable,
        reason=check.reason,
        feed_mark=check.feed_mark,
        default_placement=check.default_placement,
        rect=None if check.placement is None else print_service.margin_rect_mm(check.placement),
        feed_mark_end=check.feed_mark_end,
        feed_mark_reason=check.feed_mark_reason,
    )


@router.get(
    "/api/v1/sheets/{code}",
    response_model=SheetRead,
    summary="One sheet with all cells that are not free (discarded sheets too)",
    responses=_NOT_FOUND,
)
async def get_sheet(code: CodePath, session: SessionDep, _auth: ReadDep) -> SheetRead:
    with mapped():
        return _read(await ss.get_sheet(session, code))


CellPath = Annotated[int, Path(ge=1, le=10_000, description="Cell number, 1-based.")]


def _settings(request: Request) -> Any:
    return getattr(request.app.state, "settings_store", None)


def _stored_label(cell: SheetCell | None) -> dict[str, Any] | None:
    """The cell's stored label, or ``None`` when there is none or it cannot be read (a
    malformed row answers "not recorded", never a 500)."""
    return None if cell is None else cell_label.readable(cell.label)


@router.get(
    "/api/v1/sheets/{code}/cells/{n}",
    response_model=CellLabelRead,
    summary="What was printed on one cell",
    description=(
        "The label the hub stored when it reserved the cell (#248): source, ref, purpose, the "
        "content type the cell draws, the whole label data and the layout. `recorded` is false "
        "for a free cell, a cell marked by hand, the sheet ID label and every cell printed "
        "before 1.8.0. For a caller that is not an admin every `qr_payload` is in its public "
        "form or `null` (ADR 0033); `url` opens the item in its integration when its web "
        "address is set. Needs `read` scope; sheets carry no printer restriction (OC-37)."
    ),
    responses={
        **_NOT_FOUND,
        422: {"description": "The cell number is outside the sheet (`cell_out_of_range`)."},
    },
)
async def get_cell_label(
    request: Request, code: CodePath, n: CellPath, session: SessionDep, auth: ReadDep
) -> CellLabelRead:
    with mapped():
        _detail, cell = await ss.get_cell(session, code, n)
    label = _stored_label(cell)
    settings = _settings(request)
    shown: CellLabel | None = None
    url: str | None = None
    if label is not None:
        data: dict[str, Any] = label["label_data"]
        raw_qr = data.get("qr_payload")
        source = str(label.get("source") or "")
        # ADR 0033: the link passes the internal-address check of ``qr_payload`` (I2), and a
        # code printed in web form is its own link (I1).
        url = cell_link_for(source, raw_qr if isinstance(raw_qr, str) else None, settings)
        shown = CellLabel(
            source=source,
            ref=label.get("ref"),
            purpose=label.get("purpose"),
            content_type=str(label.get("content_type") or ""),
            # ADR 0033 (S9, S16): no internal base address reaches a caller that is no admin.
            label_data=redact_label_data(auth, data, settings),
            layout=dict(label.get("layout") or {}),
        )
    return CellLabelRead(
        cell=n,
        state="free" if cell is None else _cell_state(cell.state),
        recorded=shown is not None,
        label=shown,
        marked_by_hand=False if cell is None else cell.marked_by_hand,
        is_id_cell=False if cell is None else ss.is_id_cell(cell),
        printed_at=None if cell is None else cell.printed_at,
        url=url,
    )


_PREVIEW_RETRY_AFTER_S = 1


@router.get(
    "/api/v1/sheets/{code}/cells/{n}/preview.png",
    summary="The label printed on one cell, drawn as a PNG",
    description=(
        "Draws the stored label of the cell at cell size (its content box at 300 dpi) on "
        "demand, under the render slots. Nothing is printed and nothing is stored. The QR is "
        "drawn as the caller may see it: a caller that cannot print gets the public form, or a "
        "placeholder of the same size while the integration has no web address (ADR 0033). "
        "Needs `read` scope."
    ),
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}, "description": "The cell's label."},
        404: {
            "description": (
                "Sheet not found, or no label is recorded for the cell (`cell_label_not_recorded`)."
            )
        },
        422: {
            "description": (
                "The cell number is outside the sheet (`cell_out_of_range`), or the stored label "
                "cannot be drawn (`cell_preview_unavailable`)."
            )
        },
        429: {"description": "A render of this key is in progress (`too-many-previews`)."},
        503: {"description": "No render slot is free (`render-unavailable`)."},
        504: {"description": "The render took too long (`render-timeout`)."},
    },
)
async def get_cell_preview(
    request: Request, code: CodePath, n: CellPath, session: SessionDep, auth: ReadDep
) -> Response:
    with mapped():
        detail, cell = await ss.get_cell(session, code, n)
        label = _stored_label(cell)
        if label is None:
            raise CellLabelNotRecordedError()
    box = content_box(ts.version_geometry(detail.version), n)
    settings = _settings(request)
    drawn = preview_label_data(auth, label["label_data"], settings)  # ADR 0033
    # No read transaction stays open while the label draws (#405).
    await session.commit()
    try:
        png: bytes = await render_slots.render_bounded(
            cell_label.render_cell_preview,
            drawn,
            str(label.get("content_type") or ""),
            box.w / 100,
            box.h / 100,
            label=f"cell preview:{code}:{n}",
            owner=render_slots.owner_of(auth.api_key_id, auth.session_id),
        )
    except ContentTypeDataMismatchError:
        # The code (or its public form) does not fit even at the print resolution, or the
        # drawn type lacks a field: a clean refusal, never a 500 (N2 of the #461 re-review).
        raise CellPreviewUnavailableError().to_http() from None
    except render_slots.RenderTimeoutError:
        raise RenderTimeoutApiError().to_http() from None
    except render_slots.RenderUnavailableError:
        raise RenderUnavailableApiError().to_http() from None
    except render_slots.OwnerRenderStuckError:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error_code": "too-many-previews",
                "error_message": (
                    "A render of this key is in progress. Retry after "
                    f"{_PREVIEW_RETRY_AFTER_S} seconds."
                ),
                "retry_after_seconds": _PREVIEW_RETRY_AFTER_S,
            },
            headers={"Retry-After": str(_PREVIEW_RETRY_AFTER_S)},
        ) from None
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post(
    "/api/v1/sheets",
    response_model=SheetCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create a sheet, with the cells already used marked by hand",
    description=(
        "`id_placement` `margin` (the default) and `manual` only store the sheet. `cell` also "
        "reserves a cell for the sheet ID label (`id_cell` or the type's while it is free, "
        "else the first free one) and queues an ID-only job on the named page printer; "
        "`job_id` names it. If the job cannot be queued, the sheet stays without a reservation "
        "and the ID goes onto the next job; the error names the sheet in "
        "`error_detail.sheet_code`. `back_side` creates the sheet and queues the job that "
        "prints its code on the back of the liner (`job_id`); the code counts as printed only "
        "after `POST /api/v1/sheets/{code}/back-side/confirm`. If that job cannot be queued, "
        "the sheet stays and the error names it the same way."
    ),
    responses={
        403: {
            "description": (
                "These credentials may not use the printer, or they are restricted to printers "
                "and the request names none (`printer_not_allowed`)."
            )
        },
        404: {"description": "Sheet type or printer not found."},
        409: {
            "description": (
                "Sheet type is archived, no cell is free for the ID (`insufficient_cells`), the "
                "printer is disabled (`printer_disabled`), a tape printer "
                "(`media_kind_mismatch`), unknown to the queue (`printer-unavailable`) or its "
                "device changed (`printer-identity-mismatch`)."
            )
        },
        422: {
            "description": (
                "A cell number is outside the sheet, `cell` or `back_side` without a printer, "
                "or the code does not fit a free strip on the back (`back_strip_does_not_fit`)."
            )
        },
        502: {"description": "The ID-only job was queued only partly (`print_interrupted`)."},
    },
)
async def create_sheet(
    body: SheetCreate, request: Request, session: SessionDep, auth: PrintDep
) -> SheetCreated:
    if body.id_placement == "cell":
        return await _create_with_id_cell(body, request, session, auth)
    if body.id_placement == "back_side":
        return await _create_with_back_side(body, request, session, auth)
    with mapped():
        await _check_paperless_printer(body, session, auth)
        sheet = await ss.create_sheet(
            session,
            type_key=body.type,
            version=body.version,
            id_placement=body.id_placement,
            used_cells=[MarkedCell(m.cell, m.purpose) for m in body.used_cells],
            note=body.note,
            actor=actor(auth),
            bus=_bus(request),
        )
        return _created(await ss.get_sheet(session, sheet.code), None)


async def _check_paperless_printer(
    body: SheetCreate, session: AsyncSession, auth: AuthContext
) -> None:
    """``margin`` and ``manual`` print nothing, but a printer-restricted key acts only through
    its printers (audit run 31, R31-3): it names one it may use, an enabled page printer, so a key
    for other printers (a tape printer, say) cannot fill the active-sheet caps. A printer named
    by any caller is checked the same way."""
    if body.printer is None:
        if auth.allowed_printer_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error_code": "printer_not_allowed",
                    "error_message": (
                        "These credentials are restricted to printers: name one of them "
                        "(`printer`) to create a sheet."
                    ),
                },
            )
        return
    printer = await usable_printer(session, auth, body.printer)
    if not is_page_printer(printer):
        raise MediaKindMismatchError()


def _printer_required(body: SheetCreate) -> str:
    if body.printer is None:  # field paths only, like every other validation error
        raise RequestValidationError(
            [
                {
                    "type": "missing",
                    "loc": ("body", "printer"),
                    "msg": "Field required",
                    "input": None,
                }
            ]
        )
    return body.printer


async def _create_with_back_side(
    body: SheetCreate, request: Request, session: AsyncSession, auth: AuthContext
) -> SheetCreated:
    """``back_side``: create the sheet and queue the job that prints its code on the back."""
    printer_key = _printer_required(body)
    with mapped():
        printer = await usable_printer(session, auth, printer_key)
        ensure_sheet_not_held(getattr(request.app.state, "print_queue", None), printer.id)
        await session.commit()  # the service opens its own sessions (the R10-1 class)
        code, job_id = await print_service.create_sheet_with_back_label(
            db_engine.async_session,
            printer=printer,
            tray=body.tray,
            new=NewSheetIn(
                type_key=body.type,
                version=body.version,
                id_placement="back_side",
                used_cells=[MarkedCell(m.cell, m.purpose) for m in body.used_cells],
                note=body.note,
            ),
            queue=request.app.state.print_queue,
            actor=actor(auth),
            api_key_id=auth.api_key_id,
            source_ip=auth.ip,
            bus=_bus(request),
        )
        return _created(await ss.get_sheet(session, code), job_id)


async def _create_with_id_cell(
    body: SheetCreate, request: Request, session: AsyncSession, auth: AuthContext
) -> SheetCreated:
    """``cell``: create the sheet, reserve the ID cell and queue the ID-only job in one go."""
    body_printer = _printer_required(body)
    with mapped():
        printer = await usable_printer(session, auth, body_printer)
        ensure_sheet_not_held(getattr(request.app.state, "print_queue", None), printer.id)  # #231
        # Give the connection back: the service opens its own sessions, and a request holding
        # one while it waits for another can use up the pool (the R10-1 class). The printer row
        # stays usable (expire_on_commit=False); the session starts again for the read below.
        await session.commit()
        code, job_id = await print_service.create_sheet_with_id_label(
            db_engine.async_session,
            printer=printer,
            tray=body.tray,
            new=NewSheetIn(
                type_key=body.type,
                version=body.version,
                id_placement="cell",
                used_cells=[MarkedCell(m.cell, m.purpose) for m in body.used_cells],
                note=body.note,
                id_cell=body.id_cell,
            ),
            queue=request.app.state.print_queue,
            actor=actor(auth),
            api_key_id=auth.api_key_id,
            source_ip=auth.ip,
            language=_language(request),
            bus=_bus(request),
        )
        return _created(await ss.get_sheet(session, code), job_id)


@router.post(
    "/api/v1/sheets/{code}/back-side",
    response_model=PageJobQueued,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Print the sheet code on the back of the liner",
    description=(
        'Queues the job that prints the code strip on the back of the sheet: "Print again" '
        "on the same sheet, or the activation of a sheet whose code goes on the back. An "
        "unprinted `margin` sheet switches to `back_side` in the same call. A `manual` sheet and "
        "a sheet whose code is printed (`margin`, `cell`) keep their placement and get an "
        "extra code on the back: `back_side_state` becomes `pending`. The job never "
        "sets `id_printed` or confirms the extra code; "
        "`POST /api/v1/sheets/{code}/back-side/confirm` does."
    ),
    responses={
        **_NOT_FOUND,
        403: {"description": "These credentials may not use the printer."},
        409: {
            "description": (
                "The sheet is discarded (`sheet_discarded`), its code cannot go on the back "
                "(`id_placement_mismatch`: an unprinted `cell` sheet, or an unprinted margin "
                "sheet whose margin ID is in flight), the printer is a tape printer "
                "(`media_kind_mismatch`), disabled (`printer_disabled`), unknown to the queue "
                "(`printer-unavailable`) or its device changed (`printer-identity-mismatch`)."
            )
        },
        422: {
            "description": (
                "Invalid request, an unknown tray (`tray_unknown`), or the code does not fit a "
                "free strip on the back (`back_strip_does_not_fit`)."
            )
        },
    },
)
async def print_back_side(
    code: CodePath, body: SheetBackPrint, request: Request, session: SessionDep, auth: PrintDep
) -> PageJobQueued:
    with mapped():
        printer = await usable_printer(session, auth, body.printer)
        ensure_sheet_not_held(getattr(request.app.state, "print_queue", None), printer.id)
        await session.commit()  # the service opens its own sessions (the R10-1 class)
        job_id = await print_service.print_sheet_back(
            db_engine.async_session,
            code=code,
            printer=printer,
            tray=body.tray,
            queue=request.app.state.print_queue,
            actor=actor(auth),
            api_key_id=auth.api_key_id,
            source_ip=auth.ip,
            bus=_bus(request),
        )
    return PageJobQueued(job_id=job_id)


@router.post(
    "/api/v1/sheets/{code}/back-side/confirm",
    response_model=SheetRead,
    summary="Confirm that the sheet code on the back is printed",
    description=(
        "The person checked the code on the back (toner dry, QR not smeared). Only this marks "
        "the code of a `back_side` sheet as printed, and an extra code on the back of another "
        "sheet as `confirmed` (`back_side_state`); a second confirmation changes nothing."
    ),
    responses={
        **_NOT_FOUND,
        409: {
            "description": (
                "The sheet is discarded (`sheet_discarded`), or its code does not go on the back "
                "and no extra code on the back was printed (`id_placement_mismatch`)."
            )
        },
    },
)
async def confirm_back_side(
    code: CodePath, request: Request, session: SessionDep, auth: PrintDep
) -> SheetRead:
    with mapped():
        detail = await ss.confirm_back_side(session, code, actor=actor(auth), bus=_bus(request))
    return _read(detail)


@router.post(
    "/api/v1/sheets/{code}/margin-id",
    response_model=PageJobQueued,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Print the margin code of a sheet again",
    description=(
        "Queues a page that prints only the sheet code in the margin of a `margin` sheet whose "
        "code is printed: no cell is reserved and no label is printed. The band is chosen again "
        "for this printer and tray. `id_printed` stays as it is."
    ),
    responses={
        **_NOT_FOUND,
        403: {"description": "These credentials may not use the printer."},
        409: {
            "description": (
                "The sheet is discarded (`sheet_discarded`), it is not a printed `margin` sheet "
                "or its margin code is in flight (`id_placement_mismatch`), the printer is a tape "
                "printer (`media_kind_mismatch`), disabled (`printer_disabled`), unknown to the "
                "queue (`printer-unavailable`) or its device changed "
                "(`printer-identity-mismatch`)."
            )
        },
        422: {
            "description": (
                "Invalid request, an unknown tray (`tray_unknown`), or no margin band is deep "
                "enough on this printer (`margin_id_does_not_fit`)."
            )
        },
    },
)
async def print_margin_id(
    code: CodePath, body: SheetBackPrint, request: Request, session: SessionDep, auth: PrintDep
) -> PageJobQueued:
    with mapped():
        printer = await usable_printer(session, auth, body.printer)
        ensure_sheet_not_held(getattr(request.app.state, "print_queue", None), printer.id)
        await session.commit()  # the service opens its own sessions (the R10-1 class)
        job_id = await print_service.print_margin_id(
            db_engine.async_session,
            code=code,
            printer=printer,
            tray=body.tray,
            queue=request.app.state.print_queue,
            api_key_id=auth.api_key_id,
            source_ip=auth.ip,
            language=_language(request),
        )
    return PageJobQueued(job_id=job_id)


@router.post(
    "/api/v1/sheets/{code}/discard",
    response_model=SheetRead,
    summary="Discard a sheet; its code is never issued again",
    description=(
        "Needs the `admin` scope (a `print` key gets 403 `insufficient_scope`): a discard "
        "cannot be undone and the code is never issued again. Marking and resolving cells stay "
        "with `print`."
    ),
    responses={
        **_NOT_FOUND,
        403: {"description": "The key lacks the `admin` scope (`insufficient_scope`)."},
        409: {"description": "A running job holds cells of the sheet."},
    },
)
async def discard_sheet(
    code: CodePath, request: Request, session: SessionDep, auth: AdminDep
) -> SheetRead:
    with mapped():
        await ss.discard_sheet(session, code, actor=actor(auth), bus=_bus(request))
        return _read(await ss.get_sheet(session, code))


@router.post(
    "/api/v1/sheets/{code}/cells/mark",
    response_model=SheetRead,
    summary="Mark free cells as used by hand",
    responses=_WRITE_ERRORS,
)
async def mark_cells(
    code: CodePath, body: MarkRequest, request: Request, session: SessionDep, auth: PrintDep
) -> SheetRead:
    with mapped():
        detail = await ss.mark_cells(
            session,
            code,
            [MarkedCell(m.cell, m.purpose) for m in body.cells],
            actor=actor(auth),
            bus=_bus(request),
        )
    return _read(detail)


@router.post(
    "/api/v1/sheets/{code}/cells/unmark",
    response_model=SheetRead,
    summary="Free cells that were marked by hand",
    responses=_WRITE_ERRORS,
)
async def unmark_cells(
    code: CodePath, body: CellNumbers, request: Request, session: SessionDep, auth: PrintDep
) -> SheetRead:
    with mapped():
        detail = await ss.unmark_cells(
            session, code, body.cells, actor=actor(auth), bus=_bus(request)
        )
    return _read(detail)


@router.post(
    "/api/v1/sheets/{code}/cells/resolve",
    response_model=SheetRead,
    summary="Settle cells waiting for confirmation as printed or not printed",
    responses=_WRITE_ERRORS,
)
async def resolve_cells(
    code: CodePath, body: ResolveRequest, request: Request, session: SessionDep, auth: PrintDep
) -> SheetRead:
    with mapped():
        detail = await ss.resolve_cells(
            session, code, body.cells, body.outcome, actor=actor(auth), bus=_bus(request)
        )
    return _read(detail)


@router.post(
    "/api/v1/sheets/{code}/cells/resolve-all",
    response_model=SheetRead,
    summary="Settle every cell waiting for confirmation as printed or not printed",
    responses={
        **_WRITE_ERRORS,
        422: {"description": "The request body is invalid."},
        409: {
            "description": (
                "Sheet is discarded, nothing is waiting for confirmation "
                "(no_unconfirmed_cells), or the count differs from expected_count or the cells "
                "from expected_cells "
                "(unconfirmed_count_changed, error_detail.unconfirmed holds the current number)."
            )
        },
    },
)
async def resolve_all_cells(
    code: CodePath, body: ResolveAllRequest, request: Request, session: SessionDep, auth: PrintDep
) -> SheetRead:
    with mapped():
        detail = await ss.resolve_all_cells(
            session,
            code,
            body.outcome,
            expected_count=body.expected_count,
            expected_cells=body.expected_cells,
            actor=actor(auth),
            bus=_bus(request),
        )
    return _read(detail)


@router.get(
    "/api/v1/sheet-cells",
    response_model=list[CellHitRead],
    summary="Where an integration item was printed before, newest first",
)
async def find_cells(
    session: SessionDep,
    _auth: ReadDep,
    source: Annotated[str, Query(pattern=r"^[a-z][a-z0-9_-]{0,31}$")],
    ref: Annotated[str, Query(min_length=1, max_length=200)],
) -> list[CellHitRead]:
    with mapped():
        hits = await ss.find_cells(session, source=source, ref=ref)
    return [
        CellHitRead(
            code=h.code,
            cell=h.cell,
            state=_cell_state(h.state),
            purpose=h.purpose,
            updated_at=h.updated_at,
        )
        for h in hits
    ]
