# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Printing onto sheets: item resolution, the read-only preview and the print (spec 12.6, 15).

``resolve_items`` turns each requested item into label data, by an integration lookup or from
the raw data of the request. It runs before anything is written and outside any lock.

``preview`` plans with the planner on views built the way a reservation builds them, but never
takes the write lock and never writes: a sheet that does not exist yet is a view with a
``code_hint``, and the counter is only read. The result is a plan plus a 150 dpi PNG of the new
content per page. Calibration is not applied to the picture; the tray's deviation only decides
the margin band, as it does for the job (OC-50).

``print_sheets`` is the print: it resolves the items, checks every one against the cell it would
get (nothing is reserved for an item the cell cannot show), takes the tray's calibration once,
reserves the cells in one transaction (``reservation.reserve``), builds one ``sheet_page``
payload per planned page and submits the page jobs to the queue. Whatever fails after the
reservation releases the reservations of the pages that were not submitted; the outcome handler
settles the rest (D15).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import threading
import traceback
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from datetime import UTC
from typing import Any, Final, Literal, Protocol
from uuid import UUID, uuid4

from PIL import Image, ImageDraw
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.dependencies import AuthContext
from app.calibration import service as calibration_service
from app.config import get_settings
from app.integrations.links import (
    bound_settings,
    preview_qr_for,
    printed_label,
    rebased_job_payload,
)
from app.models.job import Job
from app.models.print_batch import PrintBatch
from app.models.printer import Printer, is_page_printer
from app.models.printer_tray import PrinterTray
from app.models.sheet import Sheet, SheetType, SheetTypeVersion
from app.printer_backends.exceptions import ContentTypeDataMismatchError
from app.printer_backends.ipp.attributes import Margins
from app.repositories import print_batches as batches_repo
from app.repositories import sheet_types as types_repo
from app.repositories import sheets as repo
from app.repositories.write_lock import write_transaction
from app.schemas.content_type import ContentType, SpoolKind, has_qr, is_spool_label, spool_kind
from app.schemas.label_data import LabelData
from app.schemas.print_request import PrintLookupRequest
from app.schemas.sheet_print import (
    QR_PAYLOAD_MAX,
    RAW_LISTING_MAX,
    RAW_SECONDARY_MAX,
    RAW_TEXT_MAX,
    ExpectedPageModel,
    PlacementInModel,
    PreviewCell,
    PreviewPage,
    PrintedPage,
    ReprintHint,
    ReprintTotal,
    SheetItem,
    SheetPreview,
    SheetPrintRequest,
    SheetPrintResponse,
)
from app.schemas.sheets import MarginRectMm
from app.schemas.spool_swatch import SpoolSwatch
from app.services import render_slots
from app.services.errors import (
    LOOKUP_TIMEOUT_CODE,
    LOOKUP_TIMEOUT_MESSAGE,
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
)
from app.services.lookup_gate import BatchDeadline
from app.services.lookup_service import AppLookupService, LookupFailedError, UnknownAppError
from app.services.page_jobs import PagePayload, snapshot_to_deviation
from app.services.print_service import content_type_for_data
from app.services.ql_layout import INK_THRESHOLD
from app.services.spool_label.draw import symbol_fits, text_fits
from app.services.spool_label.font import to_px
from app.services.spool_swatch import SHEET_METRICS, swatch_layout, swatch_tier
from app.settings_store import SettingsStore
from app.sheets import cell_label
from app.sheets import sheet_service as ss
from app.sheets.cell_render import (
    PREVIEW_QR_MASK,
    BoxHmm,
    CellImage,
    CellRenderer,
    box_fits_a_line,
    box_px,
    build_qr_preview,
    check_required,
    content_box,
    load_cell_font,
    map_content_type,
    qr_edge_px,
    qr_version,
    sheet_min_module_px,
)
from app.sheets.errors import (
    CellsUnconfirmedError,
    IdCellContentMismatchError,
    IdPlacementMismatchError,
    InsufficientCellsError,
    ItemContentMismatchError,
    ItemLookupFailedError,
    MarginIdDoesNotFitError,
    MediaKindMismatchError,
    PageJobNotRetryableError,
    PreviewTooLargeError,
    PrinterUnavailableError,
    PrintInterruptedError,
    SheetApiError,
    SheetDiscardedError,
    SheetIdJobFailedError,
    SheetNotFoundError,
    SheetPurgedError,
    SheetTypeArchivedError,
    SheetTypeNotFoundError,
    SheetTypeVersionNotFoundError,
)
from app.sheets.exchange import geometry_to_doc
from app.sheets.free_rects import Rect
from app.sheets.geometry import Geometry, cell_count, hmm_to_mm
from app.sheets.id_placement import (
    ResolvedPlacement,
    resolve_default_placement,
    resolve_type_placement,
)
from app.sheets.naming import sheet_type_label
from app.sheets.planner import (
    MARGIN_TEXT_GAP_HMM,
    FeedMarkPlacement,
    FeedMarkReason,
    IdPlacementReason,
    MarginBand,
    MarginContext,
    MarginCorner,
    MarginPlacement,
    MarginRule,
    PagePlan,
    PlacementIn,
    Plan,
    SheetView,
    choose_feed_mark,
    feed_mark_text,
    margin_bands_hmm,
    margin_id_text,
    margin_placement_beside_mark,
    margin_placement_with_reason,
    plan,
    printed_boxes,
)
from app.sheets.preprint_service import margin_rules
from app.sheets.printer_facts import PrinterFacts, load_printer_facts
from app.sheets.reservation import (
    ExpectedPage,
    ItemMeta,
    NewSheetIn,
    PlacementRequest,
    ReservedPage,
    expected_of,
    load_sheet_view,
    margin_id_in_flight,
    release,
    reserve,
    reserve_exact,
    stored_label,
)
from app.sheets.sheet_page import (
    PREVIEW_DPI,
    FeedMarkPayload,
    MarginIdPayload,
    MarginRect,
    SheetCellPayload,
    SheetPageDetail,
    feed_mark_payload,
    margin_id_payload,
    margin_rect_of,
    merged_margin_rect,
    render_preview_png,
)
from app.sheets.sheet_service import ID_CELL_PURPOSE
from app.sheets.submissions import page_submission
from app.sheets.text import log_value, sanitise_text
from app.sheets.type_service import version_geometry

__all__ = [
    "LOOKUP_CONCURRENCY",
    "MAX_PREVIEW_PAGES",
    "NO_MARGIN_BAND_REASON",
    "SPOOL_PREVIEW_CACHE",
    "MarginCheck",
    "RenderTimeoutApiError",
    "RenderUnavailableApiError",
    "ResolvedItem",
    "TooManyPreviewsError",
    "create_sheet_with_back_label",
    "create_sheet_with_id_label",
    "downscale_to_preview",
    "id_cell_label",
    "id_cell_title",
    "margin_check",
    "margin_id_text",
    "page_margin_id_payload",
    "preview",
    "preview_slot",
    "print_margin_id",
    "print_sheet_back",
    "print_sheets",
    "reserved_margin_id_payload",
    "resolve_items",
    "retry_sheet_page",
    "scan_payload_builder",
    "sheet_type_label",
    "spool_cell_key",
]

logger = logging.getLogger(__name__)

LOOKUP_CONCURRENCY: Final = 8
MAX_QR_PAYLOAD: Final = QR_PAYLOAD_MAX  # request-level cap on a cell's QR payload
MAX_CONCURRENT_RENDERS: Final = render_slots.MAX_CONCURRENT_RENDERS  # renders at once (spec 18)
# #277: one sheet print run prints one sheet; the items that do not fit stay in the cart. Also the
# preview bound (spec 18, CPU): a plan has one page per placement.
MAX_SHEETS_PER_RUN: Final = 1
MAX_PREVIEW_PAGES: Final = MAX_SHEETS_PER_RUN
PREVIEW_QR_MAX_MODULES: Final = 65  # version 12; a denser symbol is a placeholder in the preview
MAX_HINTS_PER_ITEM: Final = 5
PURPOSE_MAX: Final = 120
_DEFAULT_PURPOSE_SCAN: Final = 480  # a default purpose is cut, never refused (OC-43)
_FALLBACK_PURPOSE: Final = "Label"  # plan decision: OC-43 names no fallback
_DEFAULT_SOURCE: Final = "api"

# The status, code and message of each lookup failure (pre-flight C10). The text is fixed: the
# lookup's own message can carry URLs and upstream detail. UnknownAppError is a LookupFailedError,
# so it comes first.
_LOOKUP_ERRORS: Final[tuple[tuple[type[Exception], int, str, str], ...]] = (
    (
        UnknownAppError,
        422,
        "integration_unknown_app",
        "The requested integration is not available.",
    ),
    (
        LookupFailedError,
        502,
        "integration_lookup_failed",
        "The integration failed or could not be reached.",
    ),
    (AppLookupNotFoundError, 404, "app-lookup-not-found", "The integration has no such item."),
    (
        IntegrationNotConfiguredError,
        503,
        "integration_not_configured",
        "The integration is not configured.",
    ),
    (
        LookupDeadlineError,
        504,
        LOOKUP_TIMEOUT_CODE,
        LOOKUP_TIMEOUT_MESSAGE,
    ),
)


# ---------------------------------------------------------------------------- scan payload


def scan_payload_builder(public_url: str) -> Callable[[str], str]:
    """``code -> text the sheet's QR encodes`` (OC-15): the hub's own sheet URL, or the short
    form ``sheet:{code}`` when no public URL is given (a test setup)."""
    from app.integrations.urls import base_url  # local: keeps the module import light

    root = base_url(public_url) if public_url.strip() else ""

    def build(code: str) -> str:
        return f"{root}/sheet/{code}" if root else f"sheet:{code}"

    return build


def id_cell_title(vendor: str | None, product_codes: Sequence[str], key: str) -> str:
    """The title line of the ID cell: ``"<first product code> <vendor>"``.

    The code comes first, so when the cell is too small the renderer's cut (always at the end of the
    line) takes the vendor and never the code.
    """
    if vendor and product_codes:
        return f"{product_codes[0]} {vendor}"
    return sheet_type_label(vendor, product_codes, key)


def id_cell_label(code: str, title: str, scan_payload: str) -> LabelData:
    """The label of the sheet ID cell: `qr_two_lines`, the code and the type (spec 10.2).

    The title is the type alone (266-10): on a 45.7 x 21.2 mm cell a "· sheet ID" suffix was
    always cut off. Build it with ``id_cell_title`` (product code first, then the vendor): the
    renderer shortens the title at its end, so on a small cell the vendor goes and the code stays.
    """
    return LabelData(
        source_app="hub",
        primary_id=code,
        title=title,
        qr_payload=scan_payload,
    )


# ---------------------------------------------------------------------------- items


def _items_for_viewer(
    items: list[ResolvedItem], viewer: AuthContext
) -> tuple[list[ResolvedItem], set[int]]:
    """The items as ``viewer`` may see them drawn, and the indexes whose code is withheld."""
    settings = bound_settings()
    shown: list[ResolvedItem] = []
    withheld: set[int] = set()
    for index, item in enumerate(items):
        if item.lookup is None:
            shown.append(item)  # the caller's own payload
            continue
        payload, hidden = preview_qr_for(viewer, item.lookup.app, item.label.qr_payload, settings)
        if hidden:
            withheld.add(index)
        label = item.label.model_copy(update={"qr_payload": payload})
        shown.append(replace(item, label=label))
    return shown, withheld


@dataclass(frozen=True)
class ResolvedItem:
    label: LabelData
    content_type: ContentType
    meta: ItemMeta
    lookup: PrintLookupRequest | None


def default_purpose(title: str | None, primary_id: str | None) -> str:
    """A cell's purpose when the request gave none: the title, else the primary id, cleaned and
    cut to 120, never refused (OC-43). One rule for the print and for the retry of an old
    payload."""
    for candidate in (title, primary_id):
        if candidate:
            cleaned = sanitise_text(
                candidate[:_DEFAULT_PURPOSE_SCAN], max_len=_DEFAULT_PURPOSE_SCAN
            )
            if cleaned:
                return cleaned[:PURPOSE_MAX]
    return _FALLBACK_PURPOSE


def _purpose(item: SheetItem, label: LabelData) -> str:
    """The request's purpose, cleaned; else the title, else the primary id, cut to 120."""
    if item.purpose is not None:
        cleaned = sanitise_text(item.purpose, max_len=PURPOSE_MAX)
        if cleaned:
            return cleaned
    return default_purpose(label.title, label.primary_id)


def _capped_lookup_label(label: LabelData, index: int) -> LabelData:
    """A lookup's answer held to the caps of a raw item (``SheetRawLabelData``).

    Text is cut (``RAW_TEXT_MAX``), the lists keep their first ``RAW_SECONDARY_MAX`` lines and
    ``RAW_LISTING_MAX`` rows: a cell shows far less, and the renderer shortens the rest anyway.
    A QR payload is never cut, a cut payload is another code: one above ``MAX_QR_PAYLOAD``
    (the label's or a listing row's) is refused with the item's index. The integration is not
    trusted to stay small: a hostile one returned megabytes that the job row stored whole and
    every read key could fetch.
    """
    if len(label.qr_payload or "") > MAX_QR_PAYLOAD:
        # A scan URL is short, so this only fires on an odd integration base URL.
        raise ItemContentMismatchError(index, ("qr_payload",))
    rows = label.items[:RAW_LISTING_MAX]
    if any(len(row.qr_payload or "") > MAX_QR_PAYLOAD for row in rows):
        raise ItemContentMismatchError(index, ("qr_payload",))
    return label.model_copy(
        update={
            "source_app": label.source_app[:RAW_TEXT_MAX],
            "title": None if label.title is None else label.title[:RAW_TEXT_MAX],
            "primary_id": None if label.primary_id is None else label.primary_id[:RAW_TEXT_MAX],
            "secondary": tuple(line[:RAW_TEXT_MAX] for line in label.secondary[:RAW_SECONDARY_MAX]),
            "items": tuple(
                row.model_copy(update={"item": row.item[:RAW_TEXT_MAX]}) for row in rows
            ),
        }
    )


def _lookup_error(exc: Exception, index: int) -> ItemLookupFailedError | None:
    for cls, status, code, message in _LOOKUP_ERRORS:
        if isinstance(exc, cls):
            return ItemLookupFailedError(
                status=status, code=code, message=message, item_index=index
            )
    return None


async def resolve_items(
    items: Sequence[SheetItem], lookup: AppLookupService, *, source_app: str = "manual"
) -> list[ResolvedItem]:
    """Label data and record keeping per item, in request order.

    ``source_app`` is the ``label_data.source_app`` of raw items (``"grocy"`` for a Grocy
    label, R-281-15); a lookup's label keeps the integration's own.

    Identical lookups (same app and identifier) run once. Lookups run with at most
    ``LOOKUP_CONCURRENCY`` in flight, all of them within one deadline
    (``integrations.lookup_batch_deadline_s``, #405): one not done by then fails with
    ``lookup-timeout``. All of them finish before the
    answer: when several fail, the lowest index is reported, not the first to come back
    (pre-flight C11). An error that is none of the lookup classes is a bug and propagates.
    """
    gate = asyncio.Semaphore(LOOKUP_CONCURRENCY)
    deadline = BatchDeadline()

    async def gated(request: PrintLookupRequest) -> LabelData:
        async with gate:
            found = await lookup.lookup(request.app, request.identifier)
        # ADR 0033: the printed code follows the integration's web address once it is set.
        return printed_label(request.app, request.identifier, found, bound_settings())

    async def fetch(request: PrintLookupRequest) -> LabelData:
        return await deadline.run(gated(request))

    # One lookup per distinct (app, identifier); the answer fans out to every item that asked.
    wanted: dict[tuple[str, str], PrintLookupRequest] = {}
    for item in items:
        if item.lookup is not None:
            wanted.setdefault((item.lookup.app, item.lookup.identifier), item.lookup)
    fetched = dict(
        zip(
            wanted,
            await asyncio.gather(*(fetch(r) for r in wanted.values()), return_exceptions=True),
            strict=True,
        )
    )

    def raw_label(item: SheetItem) -> LabelData:
        assert item.data is not None  # the schema: exactly one of data and lookup
        raw = item.data
        return LabelData(
            source_app=source_app,
            title=raw.title,
            primary_id=raw.primary_id,
            qr_payload=raw.qr_payload,
            secondary=raw.secondary,
            items=raw.items,
            swatch=raw.swatch,
        )

    results: list[LabelData | BaseException] = [
        raw_label(it) if it.lookup is None else fetched[(it.lookup.app, it.lookup.identifier)]
        for it in items
    ]
    resolved: list[ResolvedItem] = []
    for index, (item, result) in enumerate(zip(items, results, strict=True)):
        if isinstance(result, BaseException):
            if isinstance(result, Exception):
                mapped = _lookup_error(result, index)
                if mapped is not None:
                    raise mapped from None
            raise result
        ref: str | None
        if item.lookup is not None:
            source = item.lookup.app
            ref = sanitise_text(item.lookup.identifier, max_len=PURPOSE_MAX) or None
        else:
            source = item.source or _DEFAULT_SOURCE
            ref = (sanitise_text(item.ref, max_len=PURPOSE_MAX) or None) if item.ref else None
        if item.lookup is not None:
            # A raw item is capped by the schema; a lookup's answer is capped here, before
            # the job row stores it whole (R10-6).
            result = _capped_lookup_label(result, index)
        # #503: a spool layout for a looked-up spool without spool data is drawn as spool_basic, as
        # a tape print draws it; data the client sent itself is never replaced.
        drawn_as, fallback = content_type_for_data(
            item.content_type, result, from_lookup=item.lookup is not None
        )
        resolved.append(
            ResolvedItem(
                label=result,
                content_type=drawn_as,
                meta=ItemMeta(
                    source=source,
                    purpose=_purpose(item, result),
                    ref=ref,
                    content_type=drawn_as,
                    label_data=result.model_dump(mode="json"),  # what the cell keeps (#248)
                    fallback=fallback,
                ),
                lookup=item.lookup,
            )
        )
    return resolved


# ---------------------------------------------------------------------------- views


@dataclass(frozen=True)
class _SheetInfo:
    """What the preview needs about a sheet beyond its ``SheetView``."""

    type_key: str
    version: int
    type_label: str
    hint: str | None  # the probable code of a sheet that does not exist yet
    id_title: str  # the title line of the ID cell: the product code first
    # A new sheet: the placement and preferred ID cell it gets, resolved once (R-350-9).
    id_placement: Literal["cell", "margin", "manual", "back_side"] | None = None
    id_cell: int | None = None


async def _info_of_existing(session: AsyncSession, view: SheetView) -> _SheetInfo:
    t = await repo.get_type_by_key(session, view.type_key)
    v = await session.get(SheetTypeVersion, view.type_version_id)
    if t is None or v is None:  # foreign keys make this unreachable
        raise SheetTypeNotFoundError()
    return _SheetInfo(
        t.key,
        v.version,
        sheet_type_label(t.vendor, t.product_codes, t.key),
        None,
        id_cell_title(t.vendor, t.product_codes, t.key),
    )


def _next_hint(code: str, ahead: int) -> str:
    prefix, _, number = code.rpartition("-")
    return ss.format_code(prefix, int(number) + ahead)


async def _new_view(
    session: AsyncSession, placement: PlacementInModel, ahead: dict[str, int]
) -> tuple[SheetView, _SheetInfo]:
    """The view of a sheet this request would create, without creating it."""
    new = placement.new_sheet
    assert new is not None
    return await _new_view_of(
        session, new.type, new.version, new.id_placement, ahead, id_cell=new.id_cell
    )


async def _new_view_of(
    session: AsyncSession,
    type_key: str,
    version: int | None,
    id_placement: Literal["cell", "margin", "manual", "back_side"] | None,
    ahead: dict[str, int],
    *,
    id_cell: int | None = None,
) -> tuple[SheetView, _SheetInfo]:
    """The view of a sheet of ``type_key`` that would be created, without creating it.

    ``id_placement=None``: the type's placement, resolved without a printer (R-350-9); a ``cell``
    sheet then also takes the type's preferred ID cell unless ``id_cell`` names one.
    """
    t: SheetType | None = await repo.get_type_by_key(session, type_key)
    if t is None:
        raise SheetTypeNotFoundError()
    if t.archived_at is not None:
        raise SheetTypeArchivedError()
    v = (
        await types_repo.current_version(session, t.id)
        if version is None
        else await types_repo.get_version(session, t.id, version)
    )
    if v is None:
        raise SheetTypeVersionNotFoundError()
    # Two new sheets of one type get consecutive hints (pre-flight C35).
    hint = _next_hint(await ss.peek_next_code(session, t.key), ahead.get(t.key, 0))
    ahead[t.key] = ahead.get(t.key, 0) + 1
    geometry = version_geometry(v)
    placement = (
        resolve_type_placement(t.id_placement, geometry) if id_placement is None else id_placement
    )
    if placement == "cell" and id_cell is None:
        id_cell = t.id_cell
    view = SheetView(
        code=None,
        type_key=t.key,
        type_version_id=v.id,
        geometry=geometry,
        allow_qr=t.allow_qr,
        non_free={},
        id_placement=placement,
        id_printed=False,
        has_hub_cell=False,
        margin_id_in_flight=False,
        state="active",
        code_hint=hint,
        id_cell_no=id_cell if placement == "cell" else None,
        margin_rule=(await margin_rules(session, [t]))[t.id],
        type_label=sheet_type_label(t.vendor, t.product_codes, t.key),
    )
    return view, _SheetInfo(
        t.key,
        v.version,
        sheet_type_label(t.vendor, t.product_codes, t.key),
        hint,
        id_cell_title(t.vendor, t.product_codes, t.key),
        placement,
        view.id_cell_no,
    )


async def _placements(
    session: AsyncSession, request: SheetPrintRequest
) -> tuple[list[PlacementIn], dict[int, _SheetInfo], set[int]]:
    """Views for every placement. One sheet is one object (the planner's caller contract)."""
    by_code: dict[str, SheetView] = {}
    infos: dict[int, _SheetInfo] = {}
    new_views: set[int] = set()
    ahead: dict[str, int] = {}
    out: list[PlacementIn] = []
    for p in request.placements:
        if p.sheet is not None:
            view = by_code.get(p.sheet)
            if view is None:
                view = await load_sheet_view(session, p.sheet)
                by_code[p.sheet] = view
                infos[id(view)] = await _info_of_existing(session, view)
        else:
            view, info = await _new_view(session, p, ahead)
            infos[id(view)] = info
            new_views.add(id(view))
        cells = p.cells if isinstance(p.cells, str) else list(p.cells)
        out.append(PlacementIn(sheet=view, cells=cells, skip=list(p.skip), count=p.count))
    return out, infos, new_views


def one_sheet_request(request: SheetPrintRequest) -> SheetPrintRequest:
    """#277: the request of one sheet print run, before anything is read or planned.

    More than ``MAX_SHEETS_PER_RUN`` placements are refused (``preview_too_large``); the one
    placement loses its ``count``, so it takes as many items as its sheet holds.
    """
    if len(request.placements) > MAX_SHEETS_PER_RUN:
        raise PreviewTooLargeError(len(request.placements), MAX_SHEETS_PER_RUN)
    (only,) = request.placements
    if only.count is None:
        return request
    return request.model_copy(update={"placements": [only.model_copy(update={"count": None})]})


def plan_one_sheet(
    placements: list[PlacementIn],
    n_items: int,
    *,
    hw_margins_hmm: Margins | None,
    margin: MarginContext | None,
) -> tuple[Plan, int]:
    """Plan the first items onto the one sheet of the run; returns the plan and the item count.

    Chosen cells take one item each; ``first_free`` takes the sheet's free cells. A sheet without
    room for a single item is still refused (``insufficient_cells``).
    """
    (only,) = placements
    count = n_items if isinstance(only.cells, str) else min(n_items, len(only.cells))
    try:
        return plan(placements, count, hw_margins_hmm=hw_margins_hmm, margin=margin), count
    except InsufficientCellsError as exc:
        room = int((exc.detail or {}).get("free_cells", [0])[0])
        if room <= 0 or room >= count:
            raise
        return plan(placements, room, hw_margins_hmm=hw_margins_hmm, margin=margin), room


# ---------------------------------------------------------------------------- drawing


@dataclass(frozen=True)
class _CellJob:
    cell: int
    content_type: ContentType
    data: LabelData
    item_index: int | None  # None for the sheet ID cell


@dataclass
class _Drawn:
    images: list[tuple[int, CellImage]]
    truncated: set[int]
    png: bytes


def _px(mm: float, dpi: int) -> int:
    return max(1, round(mm / 25.4 * dpi))


def _qr_placeholder(image: Image.Image, edge_px: int) -> None:
    """Hatch the QR square of a cell image and write "QR" in it (the preview's stand-in for a
    symbol too fine for 150 dpi). Drawn on a square of its own and pasted, so nothing reaches
    the text beside it."""
    square = Image.new("1", (edge_px, edge_px), 1)
    draw = ImageDraw.Draw(square)
    draw.rectangle((0, 0, edge_px - 1, edge_px - 1), outline=0)
    step = max(4, edge_px // 10)
    for offset in range(-edge_px, edge_px, step):
        draw.line((offset, edge_px, offset + edge_px, 0), fill=0)
    font = load_cell_font(max(8, edge_px // 4))
    label = "QR"
    w = round(font.getlength(label))
    x, y = (edge_px - w) // 2, edge_px // 2
    draw.rectangle((x - 2, y - edge_px // 6, x + w + 2, y + edge_px // 6), fill=1)
    draw.text((x, y), label, font=font, fill=0, anchor="lm")
    image.paste(square, (0, 0))


def _qr_modules(payload: str) -> int | None:
    """Modules per side of the symbol ``build_qr`` makes for ``payload``; ``None`` if no QR
    holds it. Shares the version cache with ``build_qr``, so a payload is sized once."""
    version = qr_version(payload)
    return None if version is None else 17 + 4 * version


def _qr_fits_at(payload: str, w_mm: float, h_mm: float, dpi: int) -> bool:
    """The rule of ``build_qr`` by arithmetic: a whole-pixel module of at least one pixel
    inside four quiet modules per side."""
    modules = _qr_modules(payload)
    return modules is not None and qr_edge_px(w_mm, h_mm, dpi) >= modules + 8


def _render_cell(renderer: CellRenderer, box: BoxHmm, job: _CellJob, render_dpi: int) -> CellImage:
    """One cell at preview resolution (150 dpi, never more).

    The text is drawn by the renderer. A QR is drawn by ``build_qr_preview``: the symbol of the
    job, at the size the job prints it (whole-pixel modules at the job's resolution), scaled to
    150 dpi. A symbol too fine for 150 dpi gets a hatched "QR" box of the same size instead.
    Whether the job could draw it at all is arithmetic: if not even the job's resolution can, the
    item is drawn normally, which refuses it as a content mismatch (spec 12.5).
    """
    w_mm, h_mm = box.w / 100, box.h / 100
    if is_spool_label(job.content_type):
        return _spool_preview_cell(renderer, box, job, render_dpi)

    def draw(data: LabelData) -> CellImage:
        return renderer.render(
            box_w_mm=w_mm,
            box_h_mm=h_mm,
            dpi=PREVIEW_DPI,
            content_type=job.content_type,
            data=data,
            qr_mask=PREVIEW_QR_MASK,  # a picture needs no mask search (266-08)
        )

    payload = job.data.qr_payload
    if (
        not payload
        or not has_qr(job.content_type)
        or not _qr_fits_at(payload, w_mm, h_mm, render_dpi)
    ):
        return draw(job.data)
    cell = draw(job.data.model_copy(update={"qr_payload": "QR"}))  # the text, and the checks
    modules = _qr_modules(payload)
    if (
        modules is not None
        and modules <= PREVIEW_QR_MAX_MODULES
        and _qr_fits_at(payload, w_mm, h_mm, PREVIEW_DPI)
    ):
        symbol = build_qr_preview(
            payload, w_mm, h_mm, render_dpi, PREVIEW_DPI, mask=PREVIEW_QR_MASK
        )
        assert symbol is not None  # the arithmetic above said it fits
        cell.image.paste(symbol, (0, 0))
    else:
        _qr_placeholder(cell.image, qr_edge_px(w_mm, h_mm, PREVIEW_DPI))
    return cell


SPOOL_LABEL_LAYOUT_VERSION: Final = 3
"""Part of every spool label preview cache key; raise it when the drawing changes (2: the
Classic and Tower layouts of #493, 3: the Swatch layout is drawn again, #503)."""


def downscale_to_preview(
    image: Image.Image, box: BoxHmm, preview_dpi: int = PREVIEW_DPI
) -> Image.Image:
    """A cell drawn at the job's resolution, reduced to the preview's (#346, R-346-11).

    ``1`` -> ``L``, a box filter to exactly the box at ``preview_dpi``, then the ink threshold:
    the preview shows what the job prints, never a layout of its own at 150 dpi.
    """
    size = (to_px(box.w, preview_dpi), to_px(box.h, preview_dpi))
    reduced = image.convert("L").resize(size, Image.Resampling.BOX)
    return reduced.point(lambda v: 0 if v < INK_THRESHOLD else 255, "1")


def spool_cell_key(
    swatch: SpoolSwatch,
    payload: str,
    kind: SpoolKind,
    box: BoxHmm,
    render_dpi: int,
    *,
    primary_id: str | None,
    title: str | None,
) -> str:
    """SHA-256 over everything a spool label preview cell depends on (canonical JSON).

    ``kind`` is part of the key: Classic, Tower and Swatch draw different cells. So are the id
    and the title of the label data: the swatch is not all the cell reads of it, and a key that
    left them out would show one label's cell for another's (audit 1.8.0 run 2, hardening)."""
    canonical = json.dumps(
        {
            "swatch": swatch.model_dump(mode="json"),
            "primary_id": primary_id,
            "title": title,
            "payload": payload,
            "kind": kind,
            "box": [box.w, box.h],
            "render_dpi": render_dpi,
            "version": SPOOL_LABEL_LAYOUT_VERSION,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class _SpoolPreviewCache:
    """In-process LRU of downscaled swatch cells: ``key -> (image, truncated)``.

    Used from the render threads, so every access holds the lock. A cached cell keeps its
    "shortened" mark. 512 cells of at most a few kB each.
    """

    def __init__(self, size: int = 512) -> None:
        self._size = size
        self._cells: OrderedDict[str, tuple[Image.Image, bool]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> tuple[Image.Image, bool] | None:
        with self._lock:
            found = self._cells.get(key)
            if found is not None:
                self._cells.move_to_end(key)
            return found

    def put(self, key: str, value: tuple[Image.Image, bool]) -> None:
        with self._lock:
            self._cells[key] = value
            self._cells.move_to_end(key)
            while len(self._cells) > self._size:
                self._cells.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._cells.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._cells)


SPOOL_PREVIEW_CACHE: Final = _SpoolPreviewCache()


def _spool_preview_cell(
    renderer: CellRenderer, box: BoxHmm, job: _CellJob, render_dpi: int
) -> CellImage:
    """The spool label cell as the job draws it (same call), downscaled to the preview.

    Cached by content hash, so a second copy of a spool or a re-opened preview is not drawn
    again. The mask is the job's (the best of eight, no ``qr_mask``): the preview shows what the
    job prints, never a layout of its own (R-346-11). Refusals (``label_size``, ``qr_payload``)
    come from the same renderer call.
    """
    swatch = job.data.swatch
    kind = spool_kind(job.content_type)
    key = None
    if swatch is not None and kind is not None:
        key = spool_cell_key(
            swatch,
            job.data.qr_payload or "",
            kind,
            box,
            render_dpi,
            primary_id=job.data.primary_id,
            title=job.data.title,
        )
        cached = SPOOL_PREVIEW_CACHE.get(key)
        if cached is not None:
            return CellImage(cached[0].copy(), cached[1])
    cell = renderer.render(
        box_w_mm=box.w / 100,
        box_h_mm=box.h / 100,
        dpi=render_dpi,
        content_type=job.content_type,
        data=job.data,
    )
    small = downscale_to_preview(cell.image, box)
    if key is not None:
        SPOOL_PREVIEW_CACHE.put(key, (small.copy(), cell.truncated))
    return CellImage(small, cell.truncated)


def _draw_page(
    renderer: CellRenderer,
    geometry: Geometry,
    jobs: Sequence[_CellJob],
    margin: MarginIdPayload | None,
    feed_mark: FeedMarkPayload | None,
    render_dpi: int,
    margin_rect: MarginRect | None = None,
) -> _Drawn:
    """Everything CPU-bound for one page (run in a thread)."""
    images: list[tuple[int, CellImage]] = []
    truncated: set[int] = set()
    for job in jobs:
        try:
            image = _render_cell(renderer, content_box(geometry, job.cell), job, render_dpi)
        except ContentTypeDataMismatchError as exc:
            if job.item_index is None:
                raise
            raise ItemContentMismatchError(job.item_index, exc.missing_fields) from None
        images.append((job.cell, image))
        if image.truncated:
            truncated.add(job.cell)
    png = render_preview_png(
        geometry,
        images,
        margin,
        render_dpi=render_dpi,
        feed_mark=feed_mark,
        margin_rect=margin_rect,
    )
    return _Drawn(images, truncated, png)


# ---------------------------------------------------------------------------- preview


def _gate() -> asyncio.Semaphore:
    """The process-wide cap on renders (``render_slots``), shared with the page-job render."""
    return render_slots.gate()


class RenderTimeoutApiError(SheetApiError):
    """#293: a preview page took longer than ``LABELYARD_RENDER_TIMEOUT_S`` to draw."""

    status = 504
    error_code = "render-timeout"
    message = "The preview took too long to draw. Try again later, or with fewer or shorter labels."


class RenderUnavailableApiError(SheetApiError):
    """#293: no render slot became free in time (every slot stuck, or the wait hit the limit)."""

    status = 503
    error_code = "render-unavailable"
    message = "The hub cannot draw a preview right now. Try again later."


async def draw_page_bounded(*args: Any, timeout_s: float | None = None) -> Any:
    """``_draw_page`` in a thread under a render slot (``render_slots.render_bounded``).

    266-07: the slot is held until the thread has finished, not until the caller stops
    waiting: a cancelled request (the client went away) leaves its thread drawing, and a slot
    freed at the cancel would let the next request start one more thread than the cap.
    #293: past the time limit the caller gets ``RenderTimeoutApiError`` (504
    ``render-timeout``). The render slot and the key's preview slot stay with the stuck thread
    until it ends: a key whose render hangs gets 429 ``too-many-previews`` meanwhile, so one
    key cannot hang every render slot by retrying. A key with a stuck page job gets 429 as
    well (stuck renders count per key, ``render_slots.owner_of``). Each owner holds at most
    ``render_slots.capacity() - 1`` slots at once (the configured slot count less one), previews
    and page jobs together. With every slot stuck, or no turn and slot within the limit, the
    caller gets ``RenderUnavailableApiError`` (503).
    """
    # The caller's preview slot (``preview_slot``) stays taken with the render (F3).
    owner = _preview_owner.get()
    held = False

    def take_owner() -> None:
        nonlocal held
        if owner is not None:
            held = True
            _previews_in_progress[owner] = _previews_in_progress.get(owner, 0) + 1

    def release_owner() -> None:
        nonlocal held
        if held:
            held = False
            assert owner is not None
            _release_preview(owner)

    try:
        return await render_slots.render_bounded(
            _draw_page,
            *args,
            label="sheet preview page",
            owner=_render_owner.get(),
            timeout_s=timeout_s,
            on_start=take_owner,
            on_end=release_owner,
        )
    except render_slots.RenderTimeoutError:
        raise RenderTimeoutApiError() from None
    except render_slots.RenderUnavailableError:
        raise RenderUnavailableApiError() from None
    except render_slots.OwnerRenderStuckError:
        raise TooManyPreviewsError() from None


class TooManyPreviewsError(Exception):
    """266-07: the caller has a preview in progress already (one per key at a time)."""


# Per owner: the open ``preview_slot`` plus its renders still drawing in a thread.
_previews_in_progress: dict[Hashable, int] = {}
_preview_owner: ContextVar[Hashable | None] = ContextVar("_preview_owner", default=None)
# #293: whose stuck renders count against this preview (the key, or ``render_slots.NO_KEY``).
_render_owner: ContextVar[Hashable | None] = ContextVar("_render_owner", default=None)


def _release_preview(owner: Hashable) -> None:
    left = _previews_in_progress.get(owner, 0) - 1
    if left > 0:
        _previews_in_progress[owner] = left
    else:
        _previews_in_progress.pop(owner, None)


@contextmanager
def preview_slot(owner: Hashable, render_owner: Hashable | None = None) -> Iterator[None]:
    """One preview per *owner* (API key) at a time; a second one raises at once.

    Synchronous check and claim (no await between them). The slot is free once the block has
    ended AND every render it started has finished: a cancelled request whose picture is still
    drawing in a thread keeps it, so one key cannot take both render slots (F3). All callers
    without a key are grouped by source, user and address (see the route). ``render_owner``
    (default: ``owner``) is whom the preview's renders count against (#293): the key, or
    ``render_slots.NO_KEY`` for every caller without a key, one group that holds at most
    ``render_slots.capacity() - 1`` slots (each of those callers is held to one preview by
    ``owner``).
    """
    if owner in _previews_in_progress:
        raise TooManyPreviewsError()
    _previews_in_progress[owner] = 1
    token = _preview_owner.set(owner)
    render_token = _render_owner.set(owner if render_owner is None else render_owner)
    try:
        yield
    finally:
        _render_owner.reset(render_token)
        _preview_owner.reset(token)
        _release_preview(owner)


def _margin_payload(
    *,
    code: str,
    margin_id: bool,
    placement: MarginPlacement | None,
    feed_mark: FeedMarkPlacement | None,
    type_label: str,
    scan: Callable[[str], str],
) -> MarginIdPayload | None:
    """The one rule for a margin ID (OC-50), whoever asks.

    The text is ``margin_id_text``, the QR encodes ``scan(code)``, and when the feed-direction
    mark shares the top band the text ends ``MARGIN_TEXT_GAP_HMM`` before it. ``None`` when the
    page carries no margin ID.
    """
    if not margin_id or placement is None:
        return None
    # A 1.7.x renderer (after a rollback) draws by the band and ``text_end_hmm``; the rectangle
    # (``SheetPageDetail.margin_id_rect``) is what this hub draws.
    text_end = (
        feed_mark.x_hmm - MARGIN_TEXT_GAP_HMM
        if feed_mark is not None and feed_mark.end == "top_right" and placement.band == "top"
        else None
    )
    text = code if placement.content == "qr_code" else margin_id_text(code, type_label)
    return margin_id_payload(text, scan(code), placement, text_end_hmm=text_end)


def _rect_mm(rect: MarginRect) -> MarginRectMm:
    return MarginRectMm(
        x_mm=hmm_to_mm(rect.x_hmm),
        y_mm=hmm_to_mm(rect.y_hmm),
        w_mm=hmm_to_mm(rect.w_hmm),
        h_mm=hmm_to_mm(rect.h_hmm),
        content=rect.content,
    )


def _decision_keys(page: ReservedPage, margin: MarginIdPayload | None) -> dict[str, Any]:
    """The 1.8.0 keys of a stored page (spec S2, S15): the margin ID's rectangle and the end of
    the top band the feed mark took. Both live in ``SheetPageDetail``, which 1.7.x reads with
    ``extra="ignore"`` (ADR 0034); ``MarginIdPayload`` and ``FeedMarkPayload`` stay as 1.7.1."""
    rect = (
        margin_rect_of(page.margin_placement)
        if margin is not None and page.margin_placement is not None
        else None
    )
    end = None if page.feed_mark is None else page.feed_mark.end
    return {
        "margin_id_rect": rect,
        "feed_mark_end": None if end is None or end == "top_right" else end,
    }


def page_margin_id_payload(
    page: PagePlan, type_label: str, scan: Callable[[str], str]
) -> MarginIdPayload | None:
    """The margin ID of a planned page, as the preview draws it.

    A sheet not created yet is named by its hint. The job builds the same payload from the
    reservation with ``reserved_margin_id_payload``; both go through one rule.
    """
    code = page.sheet.code or page.sheet.code_hint
    assert code is not None  # a view without a code carries its hint
    return _margin_payload(
        code=code,
        margin_id=page.margin_id,
        placement=page.margin_placement,
        feed_mark=page.feed_mark,
        type_label=type_label,
        scan=scan,
    )


def reserved_margin_id_payload(
    page: ReservedPage, type_label: str, scan: Callable[[str], str]
) -> MarginIdPayload | None:
    """The margin ID a job stores: the same rule as ``page_margin_id_payload``, applied to the
    reservation's decision (the sheet's code is known by now)."""
    return _margin_payload(
        code=page.sheet_code,
        margin_id=page.margin_id,
        placement=page.margin_placement,
        feed_mark=page.feed_mark,
        type_label=type_label,
        scan=scan,
    )


async def _reprint_hints(
    session: AsyncSession, items: Sequence[ResolvedItem]
) -> tuple[list[ReprintHint], list[ReprintTotal]]:
    """Where lookup items were printed before: ``used`` cells only (pre-flight C32).

    Every copy of an item is an item of its own; the earlier prints are listed once, on the item
    index of the first copy (#340), not once per copy. That also holds for a second cart line of
    the same source and ref: it carries no hints of its own. The list holds the newest
    ``MAX_HINTS_PER_ITEM`` prints; the totals count all of them, per item and per sheet.
    """
    found: dict[tuple[str, str], list[ss.CellHit]] = {}
    hints: list[ReprintHint] = []
    totals: list[ReprintTotal] = []
    for index, item in enumerate(items):
        if item.lookup is None:
            continue
        if item.meta.ref is None:
            continue
        key = (item.meta.source, item.meta.ref)
        if key in found:
            continue
        found[key] = [
            h for h in await ss.find_cells(session, source=key[0], ref=key[1]) if h.state == "used"
        ]
        hints.extend(
            ReprintHint(item_index=index, sheet_code=h.code, cell=h.cell, printed_at=h.updated_at)
            for h in found[key][:MAX_HINTS_PER_ITEM]
        )
        if found[key]:
            sheets: dict[str, int] = {}
            for h in found[key]:
                sheets[h.code] = sheets.get(h.code, 0) + 1
            totals.append(ReprintTotal(item_index=index, total=len(found[key]), sheets=sheets))
    return hints, totals


async def preview(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    printer: Printer,
    request: SheetPrintRequest,
    lookup: AppLookupService,
    renderer: CellRenderer,
    language: str | None,
    viewer: AuthContext | None = None,
) -> SheetPreview:
    """The plan and the pictures of a sheet print, written nowhere.

    ``viewer`` is the caller: one that cannot print sees a looked-up item's code only in its web
    form, else a stand-in flagged ``qr_withheld`` on the cell (ADR 0033). ``None`` draws the
    printed code (callers inside the hub).

    Order: printer kind, the page bound (a plan has one page per placement, so it is known
    before anything is read or planned), tray, sheets and the plan (only the item count is
    needed), then the integration lookups, then the pictures. A refused request makes no lookup.
    ``language`` is the hub's ``general.language``; it picks the feed-direction mark's text.

    No database connection is held while the lookups run or the pictures are drawn (R10-1): the
    reads happen in one short session before them, the reprint hints in another one after.
    """
    if not is_page_printer(printer):
        raise MediaKindMismatchError()
    request = one_sheet_request(request)  # R10-5, #277: before any planning
    total = len(request.items)
    scan = scan_payload_builder(str(get_settings().public_url))
    async with session_factory() as session:
        tray = await calibration_service.resolve_tray(session, printer.id, request.tray)
        snapshot = await calibration_service.snapshot(session, printer.id, tray)
        facts: PrinterFacts = await load_printer_facts(session, printer.id)

        # Everything that needs only the item count comes before any integration call: a refused
        # request must not fire up to 500 lookups first.
        placements, infos, new_views = await _placements(session, request)
        margin = MarginContext(
            deviation=snapshot_to_deviation(snapshot),
            scan_payload=scan,
            render_dpi=facts.render_dpi,
            language=language,
        )
        # Planning is CPU work (margin and feed-mark geometry per page): off the event loop.
        result, placed = await asyncio.to_thread(
            plan_one_sheet, placements, total, hw_margins_hmm=facts.margins_hmm, margin=margin
        )
        if len(result.pages) > MAX_PREVIEW_PAGES:  # one page per placement; kept as a guard
            raise PreviewTooLargeError(len(result.pages), MAX_PREVIEW_PAGES)
        # #277: the items this sheet does not take are not part of the run (no lookup either).
        request = request.model_copy(update={"items": request.items[:placed]})

        tray_row = await session.get(PrinterTray, (printer.id, tray))
        load_hint = tray_row.load_hint if tray_row is not None else None
        # The cells of each existing sheet, read now so that the drawing needs no connection.
        sheet_cells: dict[UUID, dict[int, tuple[str, str | None]]] = {}
        for page in result.pages:
            sheet_id = page.sheet.sheet_id
            if sheet_id is not None and sheet_id not in sheet_cells:
                sheet_cells[sheet_id] = {
                    row.cell_no: (row.state, row.purpose)
                    for row in await repo.cells_of(session, sheet_id)
                }
    items = await resolve_items(request.items, lookup)
    withheld: set[int] = set()
    if viewer is not None:
        items, withheld = _items_for_viewer(items, viewer)

    pages: list[PreviewPage] = []
    taken_here: dict[int, dict[int, tuple[str, str | None]]] = {}  # earlier pages, same sheet
    next_item = 0
    for page in result.pages:
        view = page.sheet
        info = infos[id(view)]
        code = view.code or view.code_hint
        assert code is not None
        existing: dict[int, tuple[str, str | None]] = {}
        if view.sheet_id is not None:
            existing.update(sheet_cells[view.sheet_id])
        existing.update(taken_here.setdefault(id(view), {}))

        jobs: list[_CellJob] = []
        purposes: dict[int, tuple[int | None, str]] = {}
        mapped_cells: set[int] = set()
        if page.id_cell is not None:
            id_type, _ = map_content_type(ContentType.QR_TWO_LINES, view.allow_qr)
            id_label = id_cell_label(code, info.id_title, scan(code))
            jobs.append(_CellJob(page.id_cell, id_type, id_label, None))
            purposes[page.id_cell] = (None, ID_CELL_PURPOSE)
        for cell in page.item_cells:
            item = items[next_item]
            content_type, was_mapped = map_content_type(item.content_type, view.allow_qr)
            jobs.append(_CellJob(cell, content_type, item.label, next_item))
            purposes[cell] = (next_item, item.meta.purpose)
            if was_mapped:
                mapped_cells.add(cell)
            next_item += 1

        margin_payload = page_margin_id_payload(page, info.type_label, scan)
        mark = feed_mark_payload(page.feed_mark) if page.feed_mark is not None else None
        rect = (
            margin_rect_of(page.margin_placement)
            if margin_payload is not None and page.margin_placement is not None
            else None
        )
        drawn = await draw_page_bounded(
            renderer, view.geometry, jobs, margin_payload, mark, facts.render_dpi, rect
        )
        flagged = set(page.hw_margin_cells)
        cells: list[PreviewCell] = []
        for n in range(1, cell_count(view.geometry) + 1):
            if n in purposes:
                item_index, purpose = purposes[n]
                cells.append(
                    PreviewCell(
                        cell=n,
                        state="new",
                        is_id=n == page.id_cell,
                        purpose=purpose,
                        item_index=item_index,
                        truncated=n in drawn.truncated,
                        mapped=n in mapped_cells,
                        hw_margin=n in flagged,
                        qr_withheld=item_index in withheld,
                    )
                )
            else:
                cell_state, cell_purpose = existing.get(n, ("free", None))
                cells.append(
                    PreviewCell(
                        cell=n,
                        state=cell_state,  # type: ignore[arg-type]
                        is_id=False,
                        purpose=cell_purpose,
                        item_index=None,
                        truncated=False,
                        mapped=False,
                        hw_margin=False,
                    )
                )
        for n, (_item_index, purpose) in purposes.items():
            # What this page takes shows as reserved on a later page of the same sheet.
            taken_here[id(view)][n] = ("reserved", purpose)
        pages.append(
            PreviewPage(
                sheet_code=view.code,
                new_code_hint=info.hint,
                type_key=info.type_key,
                version=info.version,
                geometry=geometry_to_doc(view.geometry),
                cells=cells,
                png_base64=base64.b64encode(drawn.png).decode("ascii"),
                margin_id=page.margin_id,
                margin_band=page.margin_placement.band if page.margin_placement else None,
                id_not_printed=page.id_not_printed,
                feed_mark=page.feed_mark is not None,
                load_hint=load_hint,
                margin_id_rect=None if rect is None else _rect_mm(rect),
                feed_mark_end=None if page.feed_mark is None else page.feed_mark.end,
                id_pending=page.id_pending,
                id_pending_reason=page.id_pending_reason,
                feed_mark_pending=page.feed_mark_pending,
                feed_mark_reason=page.feed_mark_reason,
            )
        )

    async with session_factory() as session:
        hints, totals = await _reprint_hints(session, items)
    return SheetPreview(
        pages=pages,
        free_after=list(result.free_after),
        expected_cells=[
            ExpectedPageModel(sheet=e.sheet, cells=e.cells, id_cell=e.id_cell)
            for e in expected_of(result, new_views)
        ],
        reprint_hints=hints,
        reprint_totals=totals,
        placed=placed,
        remaining=total - placed,
    )


# ---------------------------------------------------------------------------- print


class PageQueue(Protocol):
    """What the print needs of the print queue."""

    async def submit_page_job(
        self,
        printer_id: UUID,
        payload: PagePayload,
        *,
        api_key_id: UUID | None,
        source_ip: str | None,
        job_id: UUID | None = None,
    ) -> UUID: ...

    async def submit_stored_page_job(
        self,
        printer_id: UUID,
        payload: PagePayload,
        *,
        api_key_id: UUID | None,
        job_id: UUID,
    ) -> UUID: ...


def check_item_fits(
    item: ResolvedItem,
    index: int,
    *,
    allow_qr: bool,
    geometry: Geometry,
    cell: int,
    render_dpi: int,
) -> None:
    """Whether ``item`` can be drawn in ``cell`` of a sheet of this geometry (spec 12.5, C16).

    Maps the content type for the sheet type, checks the required fields exactly as the renderer
    does, and for a QR content type asks whether a symbol fits the cell's content box at the
    job's resolution. A failure names the item; the renderer would raise the same later, after
    the cells were reserved. The ID cell is not checked: the hub makes its label, and its QR
    is a short URL.

    #248: the label the cell would keep (``cell_label``) must stay within 4 KiB; a larger one is
    refused here too (422 ``cell_label_too_large``), with the record the reservation stores.
    """
    record = stored_label(item.meta, allow_qr)
    if record is None:  # a caller that built the meta without the label (tests, old helpers)
        record = cell_label.cell_label_record(
            source=item.meta.source,
            purpose=item.meta.purpose,
            ref=item.meta.ref,
            content_type=item.content_type,
            label_data=item.label.model_dump(mode="json"),
            allow_qr=allow_qr,
        )
    cell_label.check_size(record, index)
    content_type, _ = map_content_type(item.content_type, allow_qr)
    try:
        check_required(content_type, item.label)
    except ContentTypeDataMismatchError as exc:
        raise ItemContentMismatchError(index, exc.missing_fields) from None
    box = content_box(geometry, cell)
    if not box_fits_a_line(box):  # a label too small to hold a line (or a negative box)
        raise ItemContentMismatchError(index, ("label_size",))
    kind = spool_kind(content_type)
    if kind == "swatch":
        # #346: the tier from the hmm box, then the tier's QR box at the job's resolution.
        tier = swatch_tier(box.w, box.h, SHEET_METRICS)
        if tier is None:
            raise ItemContentMismatchError(index, ("label_size",))
        edge = swatch_layout(tier, box.w, box.h, SHEET_METRICS).qr_box[2]
        modules = _qr_modules(item.label.qr_payload or "")
        if modules is None or to_px(edge, render_dpi) // (modules + 4) < 1:
            raise ItemContentMismatchError(index, ("qr_payload",))
        return
    if kind == "line" or kind == "two_lines":
        raise ItemContentMismatchError(index, ("label_size",))  # #503: tape layouts, no sheet cell
    if kind == "classic" or kind == "tower":
        # #493: the same functions as the drawing (``spool_label.geometry`` and ``draw``): the
        # symbol's box at the job's resolution with modules of at least 0.25 mm.
        modules = _qr_modules(item.label.qr_payload or "")
        w_px, h_px = box_px(box.w / 100, box.h / 100, render_dpi)
        if kind == "tower":  # drawn upright in a box as tall as the cell is wide, then turned
            w_px, h_px = h_px, w_px
        if modules is None or not symbol_fits(
            kind, modules, w_px, h_px, render_dpi, sheet_min_module_px(render_dpi)
        ):
            raise ItemContentMismatchError(index, ("qr_payload",))
        if not text_fits(kind, modules, w_px, h_px, render_dpi):
            raise ItemContentMismatchError(index, ("label_size",))  # a QR without any text line
        return
    qr_does_not_fit = has_qr(content_type) and not _qr_fits_at(
        item.label.qr_payload or "", box.w / 100, box.h / 100, render_dpi
    )
    if qr_does_not_fit:
        raise ItemContentMismatchError(index, ("qr_payload",))


def check_id_cell_fits(
    geometry: Geometry, *, allow_qr: bool, code: str, scan: Callable[[str], str], render_dpi: int
) -> None:
    """Whether the sheet ID label can be drawn in a cell of this geometry (issue #210).

    The same two checks as ``check_item_fits``, on the cell the hub fills itself: its content box
    must hold a line, and on a type with QR the short-URL symbol must fit. Every cell of a
    geometry has the same box, so the answer does not depend on which cell is free. Raises
    ``IdCellContentMismatchError`` (422) before anything is reserved; no value is echoed.
    """
    box = content_box(geometry, 1)
    if not box_fits_a_line(box):
        raise IdCellContentMismatchError(("label_size",))
    content_type, _ = map_content_type(ContentType.QR_TWO_LINES, allow_qr)
    if has_qr(content_type) and not _qr_fits_at(scan(code), box.w / 100, box.h / 100, render_dpi):
        raise IdCellContentMismatchError(("qr_payload",))


async def _recheck_id_cells(
    session_factory: async_sessionmaker[AsyncSession],
    reserved: Sequence[ReservedPage],
    sheets: Sequence[SheetView],
    *,
    scan: Callable[[str], str],
    render_dpi: int,
    bus: Any,
) -> None:
    """Check the ID cell of every reserved page once the reservation has decided it (#215).

    The dry plan that ``_check_plan_items`` ran on can differ from the reservation: another job
    holding the sheet's ID cell may be released during the item lookups, and the reservation
    then puts the hub's own label into a cell the plan never checked. When that label does not
    fit, every reservation of the run is released and the 422 is raised.
    A stored run (a Grocy label, ``job_id``) is released the same way: its row is still the
    deferred one at this point (``grocy_sheet.py``, the payload swap comes later in
    ``_queue_pages``), so the row's cells were never handed to a page (#405, fix round 1).
    """
    try:
        # strict: one sheet view per reserved page; a missing one is a bug, never a skipped check.
        for page, sheet in zip(reserved, sheets, strict=True):
            if page.id_cell is None:
                continue
            await asyncio.to_thread(
                check_id_cell_fits,
                sheet.geometry,
                allow_qr=sheet.allow_qr,
                code=page.sheet_code,
                scan=scan,
                render_dpi=render_dpi,
            )
    except BaseException:
        # The threaded check is a suspension point after the reservation committed: a cancel or
        # any other error there must not leave the run's cells reserved without a job row.
        await asyncio.shield(_release_all(session_factory, [p.job_id for p in reserved], bus))
        raise


def _check_plan_items(
    plan_pages: Sequence[PagePlan],
    items: Sequence[ResolvedItem],
    dpi: int,
    scan: Callable[[str], str],
) -> None:
    """``check_item_fits`` for every item at the cell the plan gives it (CPU: run in a thread)."""
    index = 0
    for page in plan_pages:
        if page.id_cell is not None:  # the hub's own label comes first, like in the job
            code = page.sheet.code or page.sheet.code_hint
            assert code is not None
            check_id_cell_fits(
                page.sheet.geometry,
                allow_qr=page.sheet.allow_qr,
                code=code,
                scan=scan,
                render_dpi=dpi,
            )
        for cell in page.item_cells:
            check_item_fits(
                items[index],
                index,
                allow_qr=page.sheet.allow_qr,
                geometry=page.sheet.geometry,
                cell=cell,
                render_dpi=dpi,
            )
            index += 1


def _placement_request(
    p: PlacementInModel, version: int | None = None, info: _SheetInfo | None = None
) -> PlacementRequest:
    """The reservation's placement. ``version``: the concrete version of a new sheet, resolved
    and checked by the caller; a request that left it out is not allowed to get whatever is
    current when the reservation runs. ``info``: the view's info, which carries the placement
    and ID cell resolved for a new sheet (R-350-9), so the dry plan and the reservation agree."""
    new = p.new_sheet
    placement = new.id_placement if new is not None else None
    if info is not None and info.id_placement is not None:
        placement = info.id_placement
    return PlacementRequest(
        sheet_code=p.sheet,
        new_sheet=None
        if new is None
        else NewSheetIn(
            type_key=new.type,
            version=new.version if version is None else version,
            id_placement=placement or "margin",
            id_cell=info.id_cell if info is not None else new.id_cell,
        ),
        cells=p.cells if isinstance(p.cells, str) else list(p.cells),
        skip=list(p.skip),
        count=p.count,
    )


@dataclass(frozen=True)
class _TypeInfo:
    key: str
    label: str
    id_title: str
    allow_qr: bool
    geometry: Geometry


async def _type_info(
    session: AsyncSession, version_id: UUID, cache: dict[UUID, _TypeInfo]
) -> _TypeInfo:
    """Type key, label and the **pinned** version's geometry (D14: never the current one)."""
    found = cache.get(version_id)
    if found is not None:
        return found
    version = await session.get(SheetTypeVersion, version_id)
    sheet_type = None if version is None else await session.get(SheetType, version.type_id)
    if version is None or sheet_type is None:  # foreign keys make this unreachable
        raise SheetTypeNotFoundError()
    info = _TypeInfo(
        sheet_type.key,
        sheet_type_label(sheet_type.vendor, sheet_type.product_codes, sheet_type.key),
        id_cell_title(sheet_type.vendor, sheet_type.product_codes, sheet_type.key),
        sheet_type.allow_qr,
        version_geometry(version),
    )
    cache[version_id] = info
    return info


def _cell_payload(
    item: ResolvedItem, index: int, cell: int, info: _TypeInfo, render_dpi: int
) -> SheetCellPayload:
    check_item_fits(
        item,
        index,
        allow_qr=info.allow_qr,
        geometry=info.geometry,
        cell=cell,
        render_dpi=render_dpi,
    )
    content_type, mapped = map_content_type(item.content_type, info.allow_qr)
    return SheetCellPayload(
        cell=cell,
        content_type=content_type,
        label_data=item.label.model_dump(mode="json"),
        mapped=mapped,
        source=item.meta.source,
        purpose=item.meta.purpose,
        ref=item.meta.ref,
        requested_content_type=item.content_type,
        content_type_fallback=item.meta.fallback,
    )


def _page_payload(
    page: ReservedPage,
    items: Sequence[ResolvedItem],
    info: _TypeInfo,
    *,
    tray: str,
    render_dpi: int,
    calibration: Any,
    calibration_history_id: UUID | None = None,
    scan: Callable[[str], str],
) -> PagePayload:
    """The ``sheet_page`` payload of one reserved page: everything the runner draws from."""
    cells: list[SheetCellPayload] = []
    id_cell: SheetCellPayload | None = None
    for a in page.assignments:
        if a.item_index is None:
            id_type, mapped = map_content_type(ContentType.QR_TWO_LINES, info.allow_qr)
            label = id_cell_label(page.sheet_code, info.id_title, scan(page.sheet_code))
            id_cell = SheetCellPayload(
                cell=a.cell,
                content_type=id_type,
                label_data=label.model_dump(mode="json"),
                mapped=mapped,
            )
        else:
            cells.append(_cell_payload(items[a.item_index], a.item_index, a.cell, info, render_dpi))
    mark = feed_mark_payload(page.feed_mark) if page.feed_mark is not None else None
    margin = reserved_margin_id_payload(page, info.label, scan)
    detail = SheetPageDetail(
        sheet_id=page.sheet_id,
        sheet_code=page.sheet_code,
        type_key=info.key,
        type_version_id=page.type_version_id,
        geometry=asdict(info.geometry),
        allow_qr=info.allow_qr,
        cells=cells,
        id_cell=id_cell,
        margin_id=margin,
        feed_mark=mark,
        job_summary={"sheet_code": page.sheet_code, "cell_count": len(cells)},
        **_decision_keys(page, margin),
    )
    return PagePayload(
        kind="sheet_page",
        media=info.geometry.page_size,
        tray=tray,
        render_dpi=render_dpi,
        job_name=f"Sheet {page.sheet_code} · {len(cells)} labels",
        calibration=calibration,
        calibration_history_id=calibration_history_id,
        detail=detail.model_dump(mode="json"),
    )


async def _release_all(
    session_factory: async_sessionmaker[AsyncSession], job_ids: Sequence[UUID], bus: Any
) -> None:
    """Free the reservations of jobs that never reached the queue. One session each, so a
    failed one cannot hold up the next; a release that fails is logged (the startup sweep
    repairs what is left)."""
    for job_id in job_ids:
        try:
            async with session_factory() as session:
                await release(session, job_id, bus=bus)
        except Exception:
            logger.exception("could not release the reservation of job %s", job_id)


async def _job_row_exists(session_factory: async_sessionmaker[AsyncSession], job_id: UUID) -> bool:
    """Whether the jobs table holds the job. The queue's memory is not the answer: a submit that
    fails after its commit forgets the job, and the next start re-enqueues the row."""
    try:
        async with session_factory() as session:
            return await session.get(Job, job_id) is not None
    except Exception:
        logger.exception("could not look up job %s", job_id)
        return True  # unknown: keep the cells, the startup sweep settles them


async def _stored_row_keeps_cells(
    session_factory: async_sessionmaker[AsyncSession], job_id: UUID
) -> bool:
    """Whether the cells of a stored row's page stay reserved after a failed hand-off (R-281-16).

    The exception cannot tell whether the payload swap committed (a ``CancelledError`` may land
    after it), so the row decides: a ``queued`` row with a page payload is printed onto its
    cells by the next recovery (T7-1) and keeps them; a row that is gone, no longer ``queued``
    or still ``deferred`` was never queued and frees them. A lookup that fails keeps the cells
    for the sweep, as ``_job_row_exists`` does.
    """
    try:
        async with session_factory() as session:
            row = await session.get(Job, job_id, populate_existing=True)
    except Exception:
        logger.exception("could not look up job %s", job_id)
        return True
    if row is None or row.state != "queued":
        return False
    payload = row.payload if isinstance(row.payload, dict) else {}
    return payload.get("deferred") is not True


async def _settle_batch(
    session_factory: async_sessionmaker[AsyncSession], batch_id: UUID, job_ids: list[str]
) -> None:
    """Rewrite the batch to the jobs that exist; a batch without any job is deleted."""
    try:
        async with session_factory() as session:
            row = await session.get(PrintBatch, batch_id)
            if row is None:
                return
            if job_ids:
                row.job_ids = job_ids
            else:
                await session.delete(row)
            await session.commit()
    except Exception:
        logger.exception("could not settle batch %s", batch_id)


async def _undo_partial_print(
    session_factory: async_sessionmaker[AsyncSession],
    reserved: Sequence[ReservedPage],
    submitted: list[UUID],
    batch_id: UUID | None,
    bus: Any,
    exc: BaseException,
    *,
    stored: bool = False,
) -> None:
    """After a failure: free the cells of pages that have no job, shrink the batch to the pages
    that do, and tell the client which those are (ruling T7-2).

    The failing page counts as queued if its ``jobs`` row exists (ruling T7-1). ``stored``: the
    page's row was stored before the reservation (a Grocy label), so it always exists; the row's
    state decides instead (``_stored_row_keeps_cells``, R-281-16)."""
    queued = list(submitted)
    pending = list(reserved[len(submitted) :])
    if pending:
        keeps = _stored_row_keeps_cells if stored else _job_row_exists
        if await keeps(session_factory, pending[0].job_id):
            queued.append(pending.pop(0).job_id)
    await _release_all(session_factory, [p.job_id for p in pending], bus)
    if batch_id is None:
        return
    ids = [str(j) for j in queued]
    await _settle_batch(session_factory, batch_id, ids)
    if not ids or not isinstance(exc, Exception):
        return
    if isinstance(exc, SheetApiError):
        exc.detail = {**(exc.detail or {}), "batch_id": str(batch_id), "job_ids": ids}
        return
    # The cause by type and where it was raised (266-13). Not the message: a database error
    # quotes its parameters, and those are the page payload (item titles, QR content).
    logger.error(
        "print interrupted for batch %s (%s)\n%s",
        batch_id,
        type(exc).__name__,
        "".join(traceback.format_tb(exc.__traceback__)),
    )
    raise PrintInterruptedError(str(batch_id), ids) from exc


def _printed_page(page: ReservedPage) -> PrintedPage:
    return PrintedPage(
        job_id=page.job_id,
        sheet_code=page.sheet_code,
        cells=[a.cell for a in page.assignments if a.item_index is not None],
        id_cell=page.id_cell,
        margin_id=page.margin_id,
        margin_band=page.margin_placement.band if page.margin_placement else None,
        id_not_printed=page.id_not_printed,
        feed_mark=page.feed_mark is not None,
        back_side_pending=page.back_side_pending,
        id_pending=page.id_pending,
        id_pending_reason=page.id_pending_reason,
        feed_mark_pending=page.feed_mark_pending,
        feed_mark_reason=page.feed_mark_reason,
    )


async def _queue_pages(
    session_factory: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    *,
    printer: Printer,
    reserved: Sequence[ReservedPage],
    items: Sequence[ResolvedItem],
    tray: str,
    facts: PrinterFacts,
    snapshot: Any,
    scan: Callable[[str], str],
    queue: PageQueue,
    api_key_id: UUID | None,
    source_ip: str | None,
    actor: str,
    bus: Any,
    stored: bool = False,
    retry_of: UUID | None = None,
    calibration_history_id: UUID | None = None,
) -> tuple[UUID, list[PrintedPage]]:
    """Payloads, the batch and the page jobs of reserved pages; the part of a print that follows
    the reservation, shared by ``print_sheets`` and ``create_sheet_with_id_label``.

    ``stored``: each page's ``jobs`` row exists already (a Grocy label's deferred row, #281);
    the hand-off swaps its payload (``submit_stored_page_job``) instead of inserting a row.
    ``retry_of``: the id of the job a retried Grocy label repeats, kept in each page payload.
    ``calibration_history_id``: the history entry ``snapshot`` stands for (#336, S7).

    Everything that can fail without touching the queue comes first, so that the queue is the
    only failure point left once the first page is submitted. A failure frees the reservations
    of the page that failed and of every later one; pages already submitted stay, and their
    outcome handler settles them (``_undo_partial_print``).
    """
    printed: list[PrintedPage] = []
    batch_id: UUID | None = None
    try:
        types: dict[UUID, _TypeInfo] = {}
        payloads: list[PagePayload] = []
        for page in reserved:
            info = await _type_info(session, page.type_version_id, types)
            payload = _page_payload(
                page,
                items,
                info,
                tray=tray,
                render_dpi=facts.render_dpi,
                calibration=snapshot,
                calibration_history_id=calibration_history_id,
                scan=scan,
            )
            if retry_of is not None:
                payload = payload.model_copy(update={"retry_of": retry_of})
            payloads.append(payload)
        # The batch exists before the first job and names all of them (ruling T7-2).
        batch = await batches_repo.create(
            session,
            PrintBatch(
                printer_id=printer.id,
                job_ids=[str(p.job_id) for p in reserved],
                created_by=actor,
            ),
        )
        batch_id = batch.id
        # ``create`` refreshes the row and so opens a read transaction. ``submit_page_job`` opens
        # its own session; this one must not hold a pooled connection meanwhile (issue #210).
        await session.commit()
        for page, payload in zip(reserved, payloads, strict=True):
            try:
                if stored:
                    await queue.submit_stored_page_job(
                        printer.id, payload, api_key_id=api_key_id, job_id=page.job_id
                    )
                else:
                    await queue.submit_page_job(
                        printer.id,
                        payload,
                        api_key_id=api_key_id,
                        source_ip=source_ip,
                        job_id=page.job_id,
                    )
            except KeyError:
                raise PrinterUnavailableError() from None
            printed.append(_printed_page(page))
    except BaseException as exc:
        await asyncio.shield(
            _undo_partial_print(
                session_factory,
                reserved,
                [p.job_id for p in printed],
                batch_id,
                bus,
                exc,
                stored=stored,
            )
        )
        raise
    assert batch_id is not None  # the loop ended without a failure
    return batch_id, printed


async def print_sheets(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    printer: Printer,
    request: SheetPrintRequest,
    lookup: AppLookupService,
    queue: PageQueue,
    actor: str,
    api_key_id: UUID | None,
    source_ip: str | None,
    language: str | None,
    bus: Any = None,
    job_id: UUID | None = None,
    source_app: str = "manual",
    retry_of: UUID | None = None,
) -> SheetPrintResponse:
    """Print the items onto sheets: one page job per planned page, one batch for all of them.

    ``job_id``: the page prints as this stored ``queued`` row (a Grocy label, R-281-16): the
    reservation takes the id, the hand-off swaps the row's payload, and a failure frees the
    cell unless the row already is a queued page. A run prints one sheet, so one page.
    ``source_app`` reaches the label data of raw items. ``retry_of`` (with ``job_id``): the
    id of the failed Grocy label this run repeats, kept in the page payload.

    Order: printer kind, tray and the calibration snapshot (once, before anything is reserved),
    a dry plan for the cheap refusals, the integration lookups, the per-item check against the
    cell each item would get, then ``reserve`` (which compares ``expected_cells``), then per page
    payload and ``submit_page_job``. A failure after the reservation frees the reservations of
    the page that failed and of every later one; pages already submitted stay, and their
    outcome handler settles them. ``language`` is the hub's ``general.language``.
    """
    if not is_page_printer(printer):
        raise MediaKindMismatchError()
    request = one_sheet_request(request)  # #277: one sheet per run
    total = len(request.items)
    scan = scan_payload_builder(str(get_settings().public_url))
    async with session_factory() as session:
        tray = await calibration_service.resolve_tray(session, printer.id, request.tray)
        snapshot, history_id = await calibration_service.snapshot_with_history(
            session, printer.id, tray
        )
        facts = await load_printer_facts(session, printer.id)
        margin = MarginContext(
            deviation=snapshot_to_deviation(snapshot),
            scan_payload=scan,
            render_dpi=facts.render_dpi,
            language=language,
        )
        # A plan on views read without the lock: it tells which cell each item would get, so a
        # sheet that does not exist or does not fit is refused before any lookup.
        views, infos, _ = await _placements(session, request)
        # The version of each new sheet, resolved once here: the fit check below and the
        # reservation then use the same geometry, whatever an admin adds meanwhile.
        pinned = [infos[id(v.sheet)].version for v in views]
        resolved = [infos[id(v.sheet)] for v in views]
        dry, placed = await asyncio.to_thread(
            plan_one_sheet, views, total, hw_margins_hmm=facts.margins_hmm, margin=margin
        )
        # #277: the items the sheet does not take stay with the caller; the reservation below
        # plans exactly the placed ones, so a changed sheet still answers ``plan_changed``.
        request = request.model_copy(update={"items": request.items[:placed]})
        await session.commit()  # no read transaction stays open while the lookups run
        items = await resolve_items(request.items, lookup, source_app=source_app)
        await asyncio.to_thread(_check_plan_items, dry.pages, items, facts.render_dpi, scan)

        expected = (
            None
            if request.expected_cells is None
            else [ExpectedPage(e.sheet, list(e.cells), e.id_cell) for e in request.expected_cells]
        )
        # #298: from the reservation until the pages are handed over, not during the lookups
        # above (whole-branch review 1.8.0, M2).
        async with page_submission():
            reserved = await reserve(
                session,
                placements=[
                    _placement_request(p, v, i)
                    for p, v, i in zip(request.placements, pinned, resolved, strict=True)
                ],
                items=[i.meta for i in items],
                expected=expected,
                hw_margins_hmm=facts.margins_hmm,
                margin=margin,
                required_type_key=None,
                actor=actor,
                bus=bus,
                job_ids=None if job_id is None else [job_id],
            )
            await _recheck_id_cells(
                session_factory,
                reserved,
                [v.sheet for v in views],
                scan=scan,
                render_dpi=facts.render_dpi,
                bus=bus,
            )

            batch_id, printed = await _queue_pages(
                session_factory,
                session,
                printer=printer,
                reserved=reserved,
                items=items,
                tray=tray,
                facts=facts,
                snapshot=snapshot,
                calibration_history_id=history_id,
                scan=scan,
                queue=queue,
                api_key_id=api_key_id,
                source_ip=source_ip,
                actor=actor,
                bus=bus,
                stored=job_id is not None,
                retry_of=retry_of,
            )
    return SheetPrintResponse(
        batch_id=batch_id, pages=printed, placed=placed, remaining=total - placed
    )


async def create_sheet_with_id_label(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    printer: Printer,
    tray: str | None,
    new: NewSheetIn,
    queue: PageQueue,
    actor: str,
    api_key_id: UUID | None,
    source_ip: str | None,
    language: str | None,
    bus: Any = None,
) -> tuple[str, UUID]:
    """Create a sheet with its hand-marked cells and queue its ID-only job (spec 10.1, ``cell``).

    One reservation creates the sheet (counter step, hand marks and note), reserves the lowest
    free cell for the ID label and nothing else (``items=[]``, pre-flight C2/C31); the job goes
    through the same payload, batch and queue path as a print (``_queue_pages``). The job carries
    the feed-direction mark too (OC-58), in ``language`` as read when it is reserved. Returns the
    sheet's code and the job's id.

    A refusal before the reservation commits (no free cell, an archived type, a bad tray) leaves
    no sheet: the counter step rolls back with it. A failure after the commit keeps the sheet,
    frees the ID cell and says so: the error carries ``sheet_code``, and the ID goes onto the
    next job's first free cell (OC-40).
    """
    if not is_page_printer(printer):
        raise MediaKindMismatchError()
    scan = scan_payload_builder(str(get_settings().public_url))
    async with session_factory() as session:
        tray_key = await calibration_service.resolve_tray(session, printer.id, tray)
        snapshot, history_id = await calibration_service.snapshot_with_history(
            session, printer.id, tray_key
        )
        facts = await load_printer_facts(session, printer.id)
        margin = MarginContext(
            deviation=snapshot_to_deviation(snapshot),
            scan_payload=scan,
            render_dpi=facts.render_dpi,
            language=language,
        )
        # The ID cell is checked on the geometry the sheet would get, before anything exists.
        view, info = await _new_view_of(
            session, new.type_key, new.version, "cell", {}, id_cell=new.id_cell
        )
        await session.commit()  # no read transaction stays open into the reservation
        # R-350-7: a request without a preferred cell takes the type's.
        new = replace(new, id_cell=info.id_cell)
        assert info.hint is not None
        await asyncio.to_thread(
            check_id_cell_fits,
            view.geometry,
            allow_qr=view.allow_qr,
            code=info.hint,
            scan=scan,
            render_dpi=facts.render_dpi,
        )
        async with page_submission():  # #298: from the reservation until the hand-off
            reserved = await reserve(
                session,
                placements=[PlacementRequest(sheet_code=None, new_sheet=new)],
                items=[],
                expected=None,
                hw_margins_hmm=facts.margins_hmm,
                margin=margin,
                required_type_key=None,
                actor=actor,
                bus=bus,
            )
            (page,) = reserved
            try:
                await _recheck_id_cells(
                    session_factory,
                    reserved,
                    [view],
                    scan=scan,
                    render_dpi=facts.render_dpi,
                    bus=bus,
                )
                await _queue_pages(
                    session_factory,
                    session,
                    printer=printer,
                    reserved=reserved,
                    items=[],
                    tray=tray_key,
                    facts=facts,
                    snapshot=snapshot,
                    calibration_history_id=history_id,
                    scan=scan,
                    queue=queue,
                    api_key_id=api_key_id,
                    source_ip=source_ip,
                    actor=actor,
                    bus=bus,
                )
            except SheetApiError as exc:
                exc.detail = {**(exc.detail or {}), "sheet_code": page.sheet_code}
                raise
            except Exception as exc:
                # The cell is free again (``_undo_partial_print``); the client still gets the sheet.
                logger.exception("ID-only job of sheet %s failed unexpectedly", page.sheet_code)
                raise SheetIdJobFailedError(page.sheet_code) from exc
    return page.sheet_code, page.job_id


# ---------------------------------------------------------------------------- back side


async def _back_payload(
    session: AsyncSession, sheet: Any, *, tray_key: str, printer_id: UUID, scan: Any
) -> PagePayload:
    """The ``sheet_back_page`` payload of a sheet (R-350-3): everything is read here once and
    stored, so a retry or "Print again" prints the same strip, date and turn."""
    from app.models.backing_design import BackingDesign
    from app.models.sheet import Sheet
    from app.services import tray_loading_service
    from app.sheets.back_side import RENDER_DPI, SheetBackDetail, StripHmm, place_strip

    assert isinstance(sheet, Sheet)
    t = await session.get(SheetType, sheet.type_id)
    v = await session.get(SheetTypeVersion, sheet.type_version_id)
    if t is None or v is None:  # foreign keys make this unreachable
        raise SheetTypeNotFoundError()
    design = (
        None
        if t.backing_design_id is None
        else await session.get(BackingDesign, t.backing_design_id)
    )
    # A design for another page size than the sheet's pinned version does not describe it.
    strips = (
        [StripHmm(int(r["x"]), int(r["y"]), int(r["w"]), int(r["h"])) for r in design.strips]
        if design is not None and design.page_size == v.page_size
        else []
    )
    strip = place_strip(v.page_w, v.page_h, strips)
    loading = await tray_loading_service.get(session, printer_id, tray_key)
    created = sheet.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    detail = SheetBackDetail(
        sheet_id=sheet.id,
        sheet_code=sheet.code,
        type_text=t.product_codes[0] if t.product_codes else t.key,
        date=created.astimezone(UTC).date().isoformat(),
        scan_payload=scan(sheet.code),
        strip=strip,
        rotate_180=loading is not None and loading.leading_edge == "bottom",
    )
    return PagePayload(
        kind="sheet_back_page",
        media=v.page_size,  # type: ignore[arg-type]
        tray=tray_key,
        render_dpi=RENDER_DPI,
        job_name=f"Sheet {sheet.code} · back",
        calibration=None,
        detail=detail.model_dump(mode="json"),
    )


async def _submit_back(
    queue: PageQueue,
    printer: Printer,
    payload: PagePayload,
    *,
    api_key_id: UUID | None,
    source_ip: str | None,
) -> UUID:
    try:
        return await queue.submit_page_job(
            printer.id, payload, api_key_id=api_key_id, source_ip=source_ip
        )
    except KeyError:
        raise PrinterUnavailableError() from None


async def create_sheet_with_back_label(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    printer: Printer,
    tray: str | None,
    new: NewSheetIn,
    queue: PageQueue,
    actor: str,
    api_key_id: UUID | None,
    source_ip: str | None,
    bus: Any = None,
) -> tuple[str, UUID]:
    """Create a ``back_side`` sheet and queue the job that prints its code on the back.

    Everything that can refuse without the sheet (the printer's kind, the tray, a design no
    strip of which takes the code) comes first, so a refusal creates nothing. The sheet is then
    created and committed (``create_sheet``; nothing is reserved: the back has no cells), and
    the job is submitted. A failure after the commit keeps the sheet: the error names it in
    ``error_detail.sheet_code``, and "Print back side" on the sheet page tries again. The job
    never sets ``id_printed``; the person confirms (R-350-6).
    """
    if not is_page_printer(printer):
        raise MediaKindMismatchError()
    scan = scan_payload_builder(str(get_settings().public_url))
    async with session_factory() as session:
        tray_key = await calibration_service.resolve_tray(session, printer.id, tray)
        view, _info = await _new_view_of(session, new.type_key, new.version, "back_side", {})
        await _check_back_strip(session, new.type_key, view.geometry)
        await session.commit()
        sheet = await ss.create_sheet(
            session,
            type_key=new.type_key,
            version=new.version,
            id_placement="back_side",
            used_cells=new.used_cells,
            note=new.note,
            actor=actor,
            bus=bus,
        )
        code = sheet.code
        try:
            payload = await _back_payload(
                session, sheet, tray_key=tray_key, printer_id=printer.id, scan=scan
            )
            await session.commit()
            job_id = await _submit_back(
                queue, printer, payload, api_key_id=api_key_id, source_ip=source_ip
            )
        except SheetApiError as exc:
            exc.detail = {**(exc.detail or {}), "sheet_code": code}
            raise
        except Exception as exc:
            logger.exception("back-side job of sheet %s failed unexpectedly", code)
            raise SheetIdJobFailedError(code) from exc
    return code, job_id


async def _check_back_strip(session: AsyncSession, type_key: str, g: Geometry) -> None:
    """Refuse a type whose backing design has no strip that takes the code (before creating)."""
    from app.models.backing_design import BackingDesign
    from app.sheets.back_side import StripHmm, place_strip

    t = await repo.get_type_by_key(session, type_key)
    if t is None or t.backing_design_id is None:
        return
    design = await session.get(BackingDesign, t.backing_design_id)
    if design is None or design.page_size != g.page_size:
        return
    place_strip(
        g.page_w,
        g.page_h,
        [StripHmm(int(r["x"]), int(r["y"]), int(r["w"]), int(r["h"])) for r in design.strips],
    )


async def print_sheet_back(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    code: str,
    printer: Printer,
    tray: str | None,
    queue: PageQueue,
    actor: str,
    api_key_id: UUID | None,
    source_ip: str | None,
    bus: Any = None,
) -> UUID:
    """Queue the code on the back of an existing sheet ("Print again", "Print back side").

    A ``back_side`` sheet prints as it is; an unprinted ``margin`` sheet (a 3490 from 1.6)
    switches to ``back_side`` in the same call, recorded as a sheet event (R-350-11). A
    ``manual`` sheet and a sheet whose code is printed keep their placement and get an extra
    code on the back: ``back_side_state`` is ``pending`` in the transaction before the job is
    queued, and put back if the job cannot be queued. The strip, the date and the turn are read
    again: a second job prints the same.
    """
    if not is_page_printer(printer):
        raise MediaKindMismatchError()
    scan = scan_payload_builder(str(get_settings().public_url))
    async with session_factory() as session:
        tray_key = await calibration_service.resolve_tray(session, printer.id, tray)
        async with write_transaction(session):
            found = await repo.get_by_code(session, code)
            in_flight = found is not None and await margin_id_in_flight(session, found.id)
            target = await ss.back_side_sheet_locked(
                session, code, margin_in_flight=in_flight, actor=actor
            )
            sheet = target.sheet
            payload = await _back_payload(
                session, sheet, tray_key=tray_key, printer_id=printer.id, scan=scan
            )
            await session.commit()
        if target.change == "switched":
            logger.info("sheet %s switched to the code on the back", sheet.id)
        if target.change is not None:
            await ss.publish_detail(session, sheet, bus)
            await session.commit()
        try:
            return await _submit_back(
                queue, printer, payload, api_key_id=api_key_id, source_ip=source_ip
            )
        except Exception:
            # Not on a cancellation: the job row may be stored by then and print (T7-1).
            if target.change == "extra":
                await ss.undo_extra_back_side(session, code, target.previous_state, bus)
            raise


# ---------------------------------------------------------------------------- margin reprint


@dataclass(frozen=True)
class _ReprintPlan:
    """The placement of a margin-code reprint and what it was decided on (``basis``)."""

    basis: tuple[Any, ...]
    placement: MarginPlacement | None
    margin: MarginIdPayload | None


def _decide_margin_reprint(
    *,
    view: SheetView,
    code: str,
    feed_mark_printed: bool,
    geometry: Geometry,
    rule: MarginRule,
    facts: PrinterFacts,
    deviation: Any,
    scan: Callable[[str], str],
    label: str,
    language: str | None,
) -> tuple[MarginPlacement | None, MarginIdPayload | None]:
    """Where the margin ID of a reprint goes and what it carries; pure, so it runs in a thread."""
    context = MarginContext(
        deviation=deviation, scan_payload=scan, render_dpi=facts.render_dpi, language=language
    )
    # A feed mark already on the sheet, or on its way there, keeps its box: the one rule every
    # placement uses (``printed_boxes``, review rounds 3-5); the code's own old box is left out,
    # the reprint may land where it was.
    taken = printed_boxes(view, context, facts.margins_hmm, include_id=False)
    # A 1.7.x renderer (after a rollback) ends the text before a mark it was drawn beside: for a
    # mark printed by 1.7.x (none recorded), the right-end mark.
    printed_mark = (
        choose_feed_mark(
            geometry, hw=facts.margins_hmm, dev=deviation, text=feed_mark_text(language)
        )[0]
        if feed_mark_printed and view.printed_mark_rect is None
        else None
    )
    placement = _place_id(geometry, rule, facts, deviation, scan, code, label, taken=taken)
    margin = _margin_payload(
        code=code,
        margin_id=True,
        placement=placement,
        feed_mark=printed_mark,
        type_label=label,
        scan=scan,
    )
    return placement, margin


async def _plan_margin_reprint(
    session: AsyncSession,
    sheet: Sheet,
    *,
    facts: PrinterFacts,
    deviation: Any,
    scan: Callable[[str], str],
    language: str | None,
    known: _ReprintPlan | None = None,
) -> _ReprintPlan:
    """The plan of a margin-code reprint for ``sheet``, read fresh from ``session``.

    ``known`` is a plan made earlier: it is returned when the inputs read now (the type's
    geometry and zones, the sheet's printed and in-flight boxes) are the ones it was decided on;
    otherwise the placement is decided again, in a worker thread.
    """
    info = await _type_info(session, sheet.type_version_id, {})
    sheet_type = await session.get(SheetType, sheet.type_id)
    assert sheet_type is not None  # the foreign key holds it
    rule = (await margin_rules(session, [sheet_type]))[sheet_type.id]
    view = await load_sheet_view(session, sheet.code)
    basis = (info.geometry, info.label, rule, view, sheet.feed_mark_printed)
    if known is not None and known.basis == basis:
        return known
    placement, margin = await asyncio.to_thread(
        _decide_margin_reprint,
        view=view,
        code=sheet.code,
        feed_mark_printed=sheet.feed_mark_printed,
        geometry=info.geometry,
        rule=rule,
        facts=facts,
        deviation=deviation,
        scan=scan,
        label=info.label,
        language=language,
    )
    return _ReprintPlan(basis, placement, margin)


async def _plan_margin_reprint_early(
    session_factory: async_sessionmaker[AsyncSession],
    code: str,
    *,
    facts: PrinterFacts,
    deviation: Any,
    scan: Callable[[str], str],
    language: str | None,
) -> _ReprintPlan | None:
    """The plan of a reprint before the lock, or ``None`` when the sheet cannot be reprinted yet.

    A read in a session of its own: nothing it loads reaches the locked transaction, which reads
    again. A sheet the request will refuse (unknown, discarded, not a printed margin sheet) gets
    no plan; the refusal is the locked part's to make.
    """
    async with session_factory() as early:
        sheet = await repo.get_by_code(early, code)
        if (
            sheet is None
            or sheet.state == "discarded"
            or sheet.id_placement != "margin"
            or not sheet.id_printed
        ):
            return None
        return await _plan_margin_reprint(
            early, sheet, facts=facts, deviation=deviation, scan=scan, language=language
        )


_margin_reprint_lock = asyncio.Lock()
"""Serialises "Reprint margin code" from the in-flight check to the stored job: the page has no
cells, so no reservation keeps a second request out between the check and the job row (the
margin ID would print twice onto the same sheet). The hub runs in one process."""


async def print_margin_id(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    code: str,
    printer: Printer,
    tray: str | None,
    queue: PageQueue,
    api_key_id: UUID | None,
    source_ip: str | None,
    language: str | None,
) -> UUID:
    """Queue a ``sheet_page`` that prints only the margin ID of a printed ``margin`` sheet.

    No cell is reserved and no feed mark is drawn: the page carries ``margin_id`` alone, chosen
    by the rule a first job uses (the ID first, by the type's zones and position, D33) for this
    printer, tray and calibration. The stored page counts
    as "margin ID in flight" while it is queued or printing, and a request meanwhile is refused.
    ``id_printed`` is not touched: the code already counts as printed. Refused: a discarded sheet,
    another placement, an unprinted margin sheet (the next print onto it draws the margin ID) and
    a margin ID in flight (``id_placement_mismatch``); no band deep enough on this printer
    (``margin_id_does_not_fit``).
    """
    if not is_page_printer(printer):
        raise MediaKindMismatchError()
    scan = scan_payload_builder(str(get_settings().public_url))
    async with session_factory() as session:
        tray_key = await calibration_service.resolve_tray(session, printer.id, tray)
        snapshot, history_id = await calibration_service.snapshot_with_history(
            session, printer.id, tray_key
        )
        facts = await load_printer_facts(session, printer.id)
        deviation = snapshot_to_deviation(snapshot)
        await session.commit()
        # The placement (keep-out zones of an imported type) is CPU work: it is decided here, in
        # a worker thread and before the lock below, so neither the event loop nor the write
        # transaction waits for it (ADR 0069; audit 1.8.0 run 1, R1-2). The checks of the request
        # stay inside the lock; there the plan is used if what it was decided on still holds.
        early = await _plan_margin_reprint_early(
            session_factory, code, facts=facts, deviation=deviation, scan=scan, language=language
        )
        async with _margin_reprint_lock:
            async with write_transaction(session):
                sheet = await repo.get_by_code(session, code)
                if sheet is None:
                    raise SheetNotFoundError()
                if sheet.state == "discarded":
                    raise SheetDiscardedError()
                if (
                    sheet.id_placement != "margin"
                    or not sheet.id_printed
                    or await margin_id_in_flight(session, sheet.id)
                ):
                    raise IdPlacementMismatchError()
                info = await _type_info(session, sheet.type_version_id, {})
                geometry = info.geometry
                plan = await _plan_margin_reprint(
                    session, sheet, facts=facts, deviation=deviation, scan=scan,
                    language=language, known=early,
                )  # fmt: skip
                placement, margin = plan.placement, plan.margin
                if margin is None:
                    raise MarginIdDoesNotFitError()
                detail = SheetPageDetail(
                    sheet_id=sheet.id,
                    sheet_code=sheet.code,
                    type_key=info.key,
                    type_version_id=sheet.type_version_id,
                    geometry=asdict(geometry),
                    allow_qr=info.allow_qr,
                    cells=[],
                    id_cell=None,
                    margin_id=margin,
                    feed_mark=None,
                    job_summary={"sheet_code": sheet.code, "cell_count": 0},
                    margin_id_rect=None if placement is None else margin_rect_of(placement),
                )
                payload = PagePayload(
                    kind="sheet_page",
                    media=geometry.page_size,
                    tray=tray_key,
                    render_dpi=facts.render_dpi,
                    job_name=f"Sheet {sheet.code} · margin code",
                    calibration=snapshot,
                    calibration_history_id=history_id,
                    detail=detail.model_dump(mode="json"),
                )
                # The reprint has no cells, so no outcome settles it: its box is recorded here,
                # with the earlier code's kept (``merged_margin_rect``), in the transaction that
                # stores the request. A reprint that never prints keeps its box reserved: the
                # conservative side, a later feed mark never lands on a code that did print.
                assert placement is not None  # ``margin`` is ``None`` without one
                r = placement.rect
                sheet.margin_id_rect = merged_margin_rect(
                    sheet.margin_id_rect, {"x": r.x, "y": r.y, "w": r.w, "h": r.h}
                )
                await session.commit()
            try:
                job_id = await queue.submit_page_job(
                    printer.id, payload, api_key_id=api_key_id, source_ip=source_ip
                )
            except KeyError:
                raise PrinterUnavailableError() from None
    logger.info("sheet %s: margin code queued again", log_value(code))
    return job_id


# ---------------------------------------------------------------------------- margin check


@dataclass(frozen=True)
class MarginCheck:
    """Whether, where and how a sheet type's margin ID and feed mark fit a printer and tray.

    ``bands_mm`` are the uncapped depths (they can be negative); ``usable_mm`` is the depth that
    is drawn (capped). ``reason`` is set exactly when ``printable`` is false. ``placement`` is the
    chosen rectangle (#246).
    """

    bands_mm: dict[str, float]
    band: MarginBand | None
    corner: MarginCorner | None
    usable_mm: float | None
    qr: bool
    printable: bool
    reason: str | None
    feed_mark: bool
    default_placement: ResolvedPlacement = "margin"
    placement: MarginPlacement | None = None
    id_reason: IdPlacementReason | None = None
    feed_mark_end: Literal["top_right", "top_left", "bottom"] | None = None
    feed_mark_reason: FeedMarkReason | None = None


NO_MARGIN_BAND_REASON: Final = "no margin band is 4 mm deep on this printer"


def _place_id(
    geometry: Geometry,
    rule: MarginRule,
    facts: PrinterFacts,
    deviation: Any,
    scan: Callable[[str], str],
    code: str,
    type_label: str,
    *,
    taken: Sequence[Rect] = (),
) -> MarginPlacement | None:
    return _place_id_with_reason(
        geometry, rule, facts, deviation, scan, code, type_label, taken=taken
    )[0]


def _place_id_with_reason(
    geometry: Geometry,
    rule: MarginRule,
    facts: PrinterFacts,
    deviation: Any,
    scan: Callable[[str], str],
    code: str,
    type_label: str,
    *,
    taken: Sequence[Rect] = (),
) -> tuple[MarginPlacement | None, IdPlacementReason | None]:
    """The margin ID of ``code`` by the one placement function (spec 5.2), as a page decides it."""
    return margin_placement_with_reason(
        geometry,
        hw=facts.margins_hmm,
        dev=deviation,
        payload=scan(code),
        dpi=facts.render_dpi,
        zones=rule.zones,
        band_rule=rule.band,
        align=rule.align,
        offset_hmm=rule.offset_hmm,
        text=margin_id_text(code, type_label),
        code_text=code,
        taken=taken,
    )


def _place_new_id_with_reason(
    geometry: Geometry,
    rule: MarginRule,
    facts: PrinterFacts,
    deviation: Any,
    scan: Callable[[str], str],
    code: str,
    type_label: str,
    language: str | None,
) -> tuple[MarginPlacement | None, IdPlacementReason | None]:
    """The margin ID of a new sheet's first page, decided beside the feed mark it still owes
    (``margin_placement_beside_mark``), as the print and the probe decide it (re-review N1)."""
    return margin_placement_beside_mark(
        geometry,
        hw=facts.margins_hmm,
        dev=deviation,
        payload=scan(code),
        dpi=facts.render_dpi,
        mark_text=feed_mark_text(language),
        zones=rule.zones,
        band_rule=rule.band,
        align=rule.align,
        offset_hmm=rule.offset_hmm,
        text=margin_id_text(code, type_label),
        code_text=code,
    )


def _place_new_id_and_mark(
    geometry: Geometry,
    rule: MarginRule,
    facts: PrinterFacts,
    deviation: Any,
    scan: Callable[[str], str],
    code: str,
    type_label: str,
    language: str | None,
) -> tuple[
    tuple[MarginPlacement | None, IdPlacementReason | None],
    tuple[FeedMarkPlacement | None, FeedMarkReason | None],
]:
    """``margin_check``'s two decisions: the new sheet's margin ID, then its feed mark beside it."""
    placement, id_reason = _place_new_id_with_reason(
        geometry, rule, facts, deviation, scan, code, type_label, language
    )
    mark = choose_feed_mark(
        geometry,
        hw=facts.margins_hmm,
        dev=deviation,
        text=feed_mark_text(language),
        zones=rule.zones,
        taken=() if placement is None else (placement.rect,),
    )
    return (placement, id_reason), mark


async def _type_and_geometry(
    session: AsyncSession, type_key: str
) -> tuple[SheetType, Geometry, MarginRule]:
    sheet_type = await repo.get_type_by_key(session, type_key)
    if sheet_type is None:
        raise SheetTypeNotFoundError()
    version = await types_repo.current_version(session, sheet_type.id)
    if version is None:  # every type has a version
        raise SheetTypeVersionNotFoundError()
    rule = (await margin_rules(session, [sheet_type]))[sheet_type.id]
    return sheet_type, version_geometry(version), rule


async def margin_check(
    session: AsyncSession,
    *,
    printer: Printer,
    type_key: str,
    tray: str | None,
    language: str | None,
) -> MarginCheck:
    """Where the margin ID of a new sheet of ``type_key`` would go on ``printer``, read-only.

    The same decisions the first job makes (OC-50), from the same inputs: the printer's hardware
    margins, the tray's calibration, the render resolution, the type's zones and position rule,
    the feed-direction mark in the hub's current language (placed after the ID, D33) and, as the
    QR payload, the code the next sheet of the type will probably get (spec 10.1). Nothing is
    written and no lock is taken.
    """
    if not is_page_printer(printer):
        raise MediaKindMismatchError()
    sheet_type, geometry, rule = await _type_and_geometry(session, type_key)
    tray_key = await calibration_service.resolve_tray(session, printer.id, tray)
    deviation = snapshot_to_deviation(
        await calibration_service.snapshot(session, printer.id, tray_key)
    )
    facts = await load_printer_facts(session, printer.id)
    scan = scan_payload_builder(str(get_settings().public_url))
    code = await ss.peek_next_code(session, sheet_type.key)
    label = sheet_type_label(sheet_type.vendor, sheet_type.product_codes, sheet_type.key)
    # The planning runs in a worker thread, as on the print paths: keep-out zones make it the
    # expensive part of this read (audit run 31, R31-1).
    (placement, id_reason), (mark, mark_reason) = await asyncio.to_thread(
        _place_new_id_and_mark, geometry, rule, facts, deviation, scan, code, label, language
    )
    bands = margin_bands_hmm(geometry, hw=facts.margins_hmm, dev=deviation)
    return MarginCheck(
        bands_mm={band: hmm_to_mm(depth) for band, depth in bands.items()},
        band=None if placement is None else placement.band,
        corner=None if placement is None else placement.corner,
        usable_mm=None if placement is None else hmm_to_mm(placement.depth_hmm),
        qr=placement is not None and placement.qr,
        printable=placement is not None,
        reason=NO_MARGIN_BAND_REASON if placement is None else None,
        feed_mark=mark is not None,
        default_placement=resolve_default_placement(
            sheet_type.id_placement,  # type: ignore[arg-type]
            margin_printable=placement is not None,
        ),
        placement=placement,
        id_reason=id_reason,
        feed_mark_end=None if mark is None else mark.end,
        feed_mark_reason=mark_reason,
    )


def margin_rect_mm(placement: MarginPlacement) -> MarginRectMm:
    """The chosen rectangle in mm for an API answer."""
    return _rect_mm(margin_rect_of(placement))


@dataclass(frozen=True)
class IdPlacementResult:
    """The margin ID of a sheet type on one page printer (#246, #326's per-printer view)."""

    printer: Printer
    tray: str
    placement: MarginPlacement | None
    reason: IdPlacementReason | None
    offset_hmm: int | None


async def id_placement_rows(
    session: AsyncSession,
    *,
    type_key: str,
    printers: Sequence[Printer],
    tray: str | None,
    language: str | None,
) -> list[IdPlacementResult]:
    """Whether and where the margin ID of a new sheet of ``type_key`` fits each printer.

    One row per printer, with its default tray or ``tray`` (a printer without that tray is
    evaluated on its default). The same decision ``margin_check`` makes, beside the feed mark in
    ``language`` that a new sheet still owes; the mark itself is not reported. Read-only.
    """
    sheet_type, geometry, rule = await _type_and_geometry(session, type_key)
    scan = scan_payload_builder(str(get_settings().public_url))
    code = await ss.peek_next_code(session, sheet_type.key)
    label = sheet_type_label(sheet_type.vendor, sheet_type.product_codes, sheet_type.key)
    out: list[IdPlacementResult] = []
    for printer in printers:
        try:
            tray_key = await calibration_service.resolve_tray(session, printer.id, tray)
        except SheetApiError:
            tray_key = await calibration_service.resolve_tray(session, printer.id, None)
        deviation = snapshot_to_deviation(
            await calibration_service.snapshot(session, printer.id, tray_key)
        )
        facts = await load_printer_facts(session, printer.id)
        placement, reason = await asyncio.to_thread(
            _place_new_id_with_reason, geometry, rule, facts, deviation, scan, code, label, language
        )
        offset = None
        if placement is not None:
            horizontal = placement.band in ("top", "bottom")
            start = geometry.margin_left if horizontal else geometry.margin_top
            offset = (placement.x_hmm if horizontal else placement.y_hmm) - start
        out.append(IdPlacementResult(printer, tray_key, placement, reason, offset))
    return out


# ---------------------------------------------------------------------------- retry


def _retry_meta(cell: SheetCellPayload) -> ItemMeta:
    """The record keeping of a cell of the failed job, from its payload. A payload stored before
    the record was kept falls back to what the label says (no ``ref``)."""
    label = cell.label_data
    title, primary_id = label.get("title"), label.get("primary_id")
    return ItemMeta(
        source=cell.source or str(label.get("source_app") or _DEFAULT_SOURCE),
        purpose=cell.purpose
        or default_purpose(
            title if isinstance(title, str) else None,
            primary_id if isinstance(primary_id, str) else None,
        ),
        ref=cell.ref,
        # #248: the retry prints the stored cell as it is: keep its drawn type and the type
        # first asked for (a payload from 1.7.x has none: the drawn type stands in).
        content_type=cell.requested_content_type or cell.content_type,
        label_data=cell.label_data,
        drawn=(cell.content_type.value, cell.mapped),
        fallback=cell.content_type_fallback,
    )


def _check_retry_fits(detail: SheetPageDetail, render_dpi: int) -> None:
    """``check_item_fits`` for every stored cell at the retry's fresh render dpi (266-11).

    The printer's resolution may have changed since the first attempt: a QR that fit at the old
    dpi can be too fine for the new one. Refused here as a 422 naming the item, instead of the
    runner failing with ``render_failed`` after the cells were reserved again. The content type
    is the stored, already mapped one. The ID cell (the hub's own label) gets the checks of
    ``check_id_cell_fits`` on its stored label: its short-URL QR can become too fine the same way.
    """
    geometry = Geometry(**detail.geometry)
    if detail.id_cell is not None:
        id_label = LabelData(**detail.id_cell.label_data)
        box = content_box(geometry, detail.id_cell.cell)
        if not box_fits_a_line(box):
            raise IdCellContentMismatchError(("label_size",))
        if (
            has_qr(detail.id_cell.content_type)
            and id_label.qr_payload
            and not _qr_fits_at(id_label.qr_payload, box.w / 100, box.h / 100, render_dpi)
        ):
            raise IdCellContentMismatchError(("qr_payload",))
    for index, cell in enumerate(detail.cells):
        item = ResolvedItem(
            label=LabelData(**cell.label_data),
            content_type=cell.content_type,
            meta=_retry_meta(cell),
            lookup=None,
        )
        check_item_fits(
            item,
            index,
            allow_qr=detail.allow_qr,
            geometry=geometry,
            cell=cell.cell,
            render_dpi=render_dpi,
        )


async def retry_sheet_page(
    session_factory: async_sessionmaker[AsyncSession],
    queue: PageQueue,
    job: Job,
    *,
    actor: str,
    settings_store: SettingsStore,
    api_key_id: UUID | None = None,
    source_ip: str | None = None,
    bus: Any = None,
) -> UUID:
    """Retry a failed or cancelled ``sheet_page`` job: the same cells on the same sheet, a new job.

    Allowed when no cell is still waiting for confirmation (OC-42, ``cells_unconfirmed``); the
    labels stay as the first attempt stored them (no new lookup). The cells are reserved again
    for a new job id, the ID cell where it was (``cells_taken`` with the numbers if any is no
    longer free). Everything that depends on the printer is decided again: a fresh calibration
    snapshot (spec 11.4; a removed or disabled tray answers ``tray_unknown``), the render dpi, and
    whether the margin ID and the feed mark are still due and where they go. The page is queued
    at once. A failure after the reservation frees it unless the job row exists.
    """
    # R1-3 (audit 1.8.0 run 1): a code stored before the integration's web address was set is
    # printed on that address now, as a first print would (ADR 0033); the stored job is untouched.
    # ValueError: not a usable stored payload
    payload = PagePayload.model_validate(rebased_job_payload(job.payload, settings_store))
    detail = SheetPageDetail.model_validate(payload.detail)
    if detail.sheet_code is None:
        raise ValueError("the stored page names no sheet")
    if not detail.cells and detail.id_cell is None and detail.margin_id is not None:
        # A margin-code reprint (``print_margin_id``): the sheet page's "Reprint margin code"
        # is its retry, with the in-flight guard and the band chosen again (review M3).
        raise PageJobNotRetryableError(
            "This page printed only the margin code; reprint it from the sheet page.",
            detail={"reason": "margin_code_only", "sheet_code": detail.sheet_code},
        )
    scan = scan_payload_builder(str(get_settings().public_url))
    language = settings_store.get("general.language")
    new_id = uuid4()
    async with session_factory() as session:
        unconfirmed = await repo.unconfirmed_cells_of_job(session, job.id)
        if unconfirmed:
            raise CellsUnconfirmedError(unconfirmed)
        snapshot, history_id = await calibration_service.snapshot_with_history(
            session, job.printer_id, payload.tray
        )
        facts = await load_printer_facts(session, job.printer_id)
        _check_retry_fits(detail, facts.render_dpi)  # 266-11: before anything is reserved
        margin = MarginContext(
            deviation=snapshot_to_deviation(snapshot),
            scan_payload=scan,
            render_dpi=facts.render_dpi,
            language=None if language is None else str(language),
        )
        async with page_submission():  # #298: from the reservation until the hand-off
            try:
                page = await reserve_exact(
                    session,
                    job_id=new_id,
                    sheet_code=detail.sheet_code,
                    cells=[(c.cell, _retry_meta(c)) for c in detail.cells],
                    id_cell=None if detail.id_cell is None else detail.id_cell.cell,
                    hw_margins_hmm=facts.margins_hmm,
                    margin=margin,
                    actor=actor,
                    bus=bus,
                )
            except SheetNotFoundError:
                # #204: the sheet was purged; the job keeps its payload, nothing was reserved.
                raise SheetPurgedError(detail.sheet_code) from None
            try:
                info = await _type_info(session, page.type_version_id, {})
                retry_margin = reserved_margin_id_payload(page, info.label, scan)
                new_detail = detail.model_copy(
                    update={
                        "id_cell": detail.id_cell if page.id_cell is not None else None,
                        "margin_id": retry_margin,
                        "feed_mark": (
                            feed_mark_payload(page.feed_mark)
                            if page.feed_mark is not None
                            else None
                        ),
                        # Spec S2: the retry decides again for its printer and stores its own.
                        **_decision_keys(page, retry_margin),
                    }
                )
                new_payload = payload.model_copy(
                    update={
                        "render_dpi": facts.render_dpi,
                        "calibration": snapshot,
                        "calibration_history_id": history_id,
                        "detail": new_detail.model_dump(mode="json"),
                        # model_copy(update=) skips validation: a UUID is what the field holds,
                        # and the payload is dumped with mode="json" (a str in the row).
                        "retry_of": job.id,
                    }
                )
                await session.commit()  # no pooled connection is held while the job is submitted
                try:
                    await queue.submit_page_job(
                        job.printer_id,
                        new_payload,
                        api_key_id=api_key_id,
                        source_ip=source_ip,
                        job_id=new_id,
                    )
                except KeyError:
                    raise PrinterUnavailableError() from None
            except BaseException as exc:
                await asyncio.shield(
                    _undo_partial_print(session_factory, [page], [], None, bus, exc)
                )
                raise
    return new_id
