# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Atomic cell reservation for sheet prints (spec 8, 10.1, 10.2).

``reserve`` plans and inserts the ``reserved`` rows in one write transaction: the sheet write
lock is its first statement, every view the plan decides on is read after it, and a plan that
differs from the one the client confirmed (``expected``) rolls the whole transaction back, so a
new sheet and its counter step vanish with it (acceptance 13). Events are published after the
commit (C17).

D15: cells are reserved at job creation, used on completion, unconfirmed when the outcome is
unknown. This module owns the first transition; the outcome handler owns the others.

``load_sheet_view`` and ``margin_id_in_flight`` are shared with the preview, which calls them
without the lock: there they are a best-effort read, here (inside ``write_transaction``) they
are the decision.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.sheet import Sheet, SheetCell, SheetTypeVersion
from app.printer_backends.ipp.attributes import Margins
from app.repositories import sheets as repo
from app.repositories.write_lock import write_transaction
from app.services.event_bus import EventBus
from app.sheets.cell_label import cell_label_record
from app.sheets.errors import (
    CellOutOfRangeError,
    CellsTakenError,
    InvalidPlacementsError,
    PageJobNotRetryableError,
    PlanChangedError,
    SheetDiscardedError,
    SheetNotFoundError,
    SheetTypeMismatchError,
)
from app.sheets.events import SheetTouched, publish_touched
from app.sheets.free_rects import Rect
from app.sheets.geometry import cell_count
from app.sheets.naming import sheet_type_label
from app.sheets.planner import (
    FeedMarkPlacement,
    FeedMarkWait,
    IdPendingReason,
    MarginContext,
    MarginPlacement,
    PlacementIn,
    Plan,
    SheetView,
    _hw_margin_cells,
    decide_margin_and_mark,
    plan,
)
from app.sheets.preprint_service import margin_rules
from app.sheets.sheet_service import (
    HUB_SOURCE,
    ID_CELL_PURPOSE,
    MarkedCell,
    NewSheetBatch,
    prepare_new_sheet,
)
from app.sheets.text import log_value
from app.sheets.type_service import version_geometry

logger = logging.getLogger(__name__)

NEW_SHEET = "new"

__all__ = [
    "CellAssignment",
    "ExpectedPage",
    "ItemMeta",
    "NewSheetIn",
    "PlacementRequest",
    "ReservedPage",
    "expected_of",
    "feed_mark_in_flight",
    "load_sheet_view",
    "load_sheet_views",
    "margin_id_in_flight",
    "release",
    "reserve",
    "reserve_exact",
]


@dataclass
class NewSheetIn:
    """A sheet to create inside the reservation. ``used_cells`` and ``note`` are written in the
    same transaction as the sheet (pre-flight C2), so an ID-only job of a sheet with hand-marked
    cells either commits as a whole or leaves nothing."""

    type_key: str
    version: int | None
    id_placement: Literal["cell", "margin", "manual", "back_side"]
    used_cells: list[MarkedCell] = field(default_factory=list)
    note: str | None = None
    # The preferred ID cell of a ``cell`` sheet (R-350-7); stored on the sheet.
    id_cell: int | None = None


@dataclass
class PlacementRequest:
    """One placement: an existing sheet (``sheet_code``) or a new one (``new_sheet``)."""

    sheet_code: str | None
    new_sheet: NewSheetIn | None
    cells: Literal["first_free"] | list[int] = "first_free"
    skip: list[int] = field(default_factory=list)
    count: int | None = None


@dataclass
class ItemMeta:
    source: str
    purpose: str
    ref: str | None
    # #248: what the cell will show, stored on it at reservation (``cell_label``). ``None`` only
    # in callers that reserve without a label (tests of the reservation alone).
    content_type: str | None = None
    label_data: dict[str, Any] | None = None
    # A retry renders the stored cells as they are: their drawn content type and whether it was
    # mapped stay, whatever the sheet type allows now. ``None`` for a new print.
    drawn: tuple[str, bool] | None = None
    # #503: a spool layout that fell back to ``spool_basic`` because the integration returned no
    # spool data: the layout asked for and the reason, kept on the cell's label.
    fallback: dict[str, str] | None = None


def stored_label(meta: ItemMeta, allow_qr: bool) -> dict[str, Any] | None:
    """The ``sheet_cells.label`` of a cell reserved for ``meta`` on a type with ``allow_qr``
    (#248): built by the same function as the size check of ``check_item_fits``."""
    if meta.content_type is None or meta.label_data is None:
        return None
    return cell_label_record(
        source=meta.source,
        purpose=meta.purpose,
        ref=meta.ref,
        content_type=meta.content_type,
        label_data=meta.label_data,
        allow_qr=allow_qr,
        drawn=meta.drawn,
        fallback=meta.fallback,
    )


@dataclass
class CellAssignment:
    cell: int
    item_index: int | None  # None for the ID cell
    source: str
    purpose: str
    ref: str | None


@dataclass
class ReservedPage:
    job_id: UUID
    sheet_id: UUID
    sheet_code: str
    type_version_id: UUID
    assignments: list[CellAssignment]
    id_cell: int | None
    margin_id: bool
    hw_margin_cells: list[int]
    margin_placement: MarginPlacement | None = None
    id_not_printed: bool = False
    feed_mark: FeedMarkPlacement | None = None
    # The sheet's code goes on the back and is not confirmed yet (#350).
    back_side_pending: bool = False
    # The waiting signal (#403): response-only, never stored with the job.
    id_pending: bool = False
    id_pending_reason: IdPendingReason | None = None
    feed_mark_pending: bool = False
    feed_mark_reason: FeedMarkWait | None = None


@dataclass
class ExpectedPage:
    """What a preview promised for one page; ``sheet`` is the code or ``"new"``."""

    sheet: str
    cells: list[int]
    id_cell: int | None


# ---------------------------------------------------------------------------- views


def _active_sheet_page_carries(
    payloads: Sequence[dict[str, Any]], sheet_id: UUID, key: str
) -> bool:
    """Whether a ``sheet_page`` payload of the sheet in the list has a truthy ``detail[key]``."""
    for payload in payloads:
        if payload.get("kind") != "sheet_page":
            continue
        detail = payload.get("detail")
        if not isinstance(detail, dict):
            continue
        if str(detail.get("sheet_id")) == str(sheet_id) and detail.get(key):
            return True
    return False


async def margin_id_in_flight(session: AsyncSession, sheet_id: UUID) -> bool:
    """Whether another job already carries (or may have printed) the sheet's margin ID.

    True if a queued or printing ``sheet_page`` job of the sheet has ``detail.margin_id``; if
    a job that still owns an ``unconfirmed`` cell of the sheet carried it (it may have printed,
    so it stays in flight until a human resolves the cell, F3-1); or if the sheet has
    ``reserved`` cells whose job has no ``jobs`` row yet: the page job is saved after the
    reservation commits, and in that window a second request must not draw the margin ID again
    (C26). A Grocy label's stored row (#281) counts the same until its hand-off: it is
    ``queued`` and still carries ``payload.deferred``, so no ``detail`` says what it prints;
    or if a job that has ended still owns ``reserved`` cells, because its outcome handler has
    not settled them yet (R10-4). The last two rules are conservative: at worst the margin
    ID moves to a later job (OC-40).
    """
    return (await _in_flight_flags(session, sheet_id))[0]


async def feed_mark_in_flight(session: AsyncSession, sheet_id: UUID) -> bool:
    """Whether another job already carries (or may have printed) the sheet's feed mark.

    The same three rules as ``margin_id_in_flight``, keyed on ``detail.feed_mark`` (OC-56).
    """
    return (await _in_flight_flags(session, sheet_id))[1]


async def _in_flight_many(
    session: AsyncSession, sheet_ids: Sequence[UUID]
) -> dict[UUID, tuple[bool, bool]]:
    """``(margin ID, feed mark)`` in flight for each sheet, in a fixed number of statements:
    a reservation without a job row yet, queued or printing payloads, the payloads of jobs that
    still own unconfirmed cells of the sheet, and those of finished jobs whose cells are not
    settled yet (R10-4). A sheet with an unattached reservation answers at once."""
    return {
        sid: flags for sid, (flags, _, _) in (await _in_flight_details(session, sheet_ids)).items()
    }


def _in_flight_boxes(payloads: Sequence[dict[str, Any]], sheet_id: UUID) -> tuple[Rect, ...]:
    """The boxes of the margin codes and feed marks the sheet's in-flight pages carry (#246):
    what their stored pages say (``printed_margin_rect``, ``printed_mark_rect``)."""
    from app.sheets.sheet_page import printed_margin_rect, printed_mark_rect  # heavy renderer

    boxes: list[Rect] = []
    for payload in payloads:
        detail = payload.get("detail")
        if payload.get("kind") != "sheet_page" or not isinstance(detail, dict):
            continue
        if str(detail.get("sheet_id")) != str(sheet_id):
            continue
        for stored in (printed_margin_rect(detail), printed_mark_rect(detail)):
            box = _rect_or_none(stored)
            if box is not None:
                boxes.append(box)
    return tuple(boxes)


async def _in_flight_details(
    session: AsyncSession, sheet_ids: Sequence[UUID]
) -> dict[UUID, tuple[tuple[bool, bool], tuple[Rect, ...], bool]]:
    """``_in_flight_many`` with the boxes those pages carry (``_in_flight_boxes``) and whether
    the margin ID is in flight only through jobs that own unconfirmed cells (``SheetView.
    margin_id_unconfirmed``, #403). A sheet with an unattached reservation has no stored page yet:
    both in flight, no box known, not unconfirmed."""
    unattached = await repo.unattached_reservation_sheets(session, sheet_ids)
    rest = [sid for sid in sheet_ids if sid not in unattached]
    on_the_way: list[dict[str, Any]] = []
    unconfirmed: list[dict[str, Any]] = []
    if rest:
        on_the_way = [
            *await repo.active_job_payloads(session, rest),
            *await repo.unsettled_job_payloads(session, rest),
        ]
        unconfirmed = await repo.unconfirmed_job_payloads(session, rest)
    payloads = [*on_the_way, *unconfirmed]
    return {
        sid: (
            ((True, True), (), False)
            if sid in unattached
            else (
                (
                    _active_sheet_page_carries(payloads, sid, "margin_id"),
                    _active_sheet_page_carries(payloads, sid, "feed_mark"),
                ),
                _in_flight_boxes(payloads, sid),
                _active_sheet_page_carries(unconfirmed, sid, "margin_id")
                and not _active_sheet_page_carries(on_the_way, sid, "margin_id"),
            )
        )
        for sid in sheet_ids
    }


async def _in_flight_flags(session: AsyncSession, sheet_id: UUID) -> tuple[bool, bool]:
    return (await _in_flight_many(session, [sheet_id]))[sheet_id]


async def load_sheet_views(session: AsyncSession, codes: Sequence[str]) -> dict[str, SheetView]:
    """The planner's views of existing sheets, read fresh, in a fixed number of statements
    whatever the number of sheets (R10-2: this runs under the write lock). A code that does not
    exist is not in the answer. The sheets' **pinned** versions supply the geometry (D14)."""
    sheets = await repo.sheets_by_codes(session, list(dict.fromkeys(codes)))
    if not sheets:
        return {}
    ids = [sheet.id for sheet in sheets.values()]
    types = await repo.types_by_ids(session, list({s.type_id for s in sheets.values()}))
    versions = await repo.versions_by_ids(
        session, list({s.type_version_id for s in sheets.values()})
    )
    cells = await repo.cells_of_many(session, ids)
    flags = await _in_flight_details(session, ids)
    rules = await margin_rules(session, types.values())
    geometries = {vid: version_geometry(v) for vid, v in versions.items()}
    views: dict[str, SheetView] = {}
    for code, sheet in sheets.items():
        sheet_type = types.get(sheet.type_id)
        version = versions.get(sheet.type_version_id)
        if sheet_type is None or version is None:  # foreign keys make this unreachable
            raise SheetNotFoundError()
        rows = cells[sheet.id]
        (margin_in_flight, mark_in_flight), in_flight_boxes, margin_unconfirmed = flags[sheet.id]
        views[code] = SheetView(
            code=sheet.code,
            type_key=sheet_type.key,
            type_version_id=version.id,
            geometry=geometries[version.id],
            allow_qr=sheet_type.allow_qr,
            non_free={c.cell_no: c.state for c in rows},
            id_placement=sheet.id_placement,  # type: ignore[arg-type]
            id_printed=sheet.id_printed,
            has_hub_cell=any(c.source == HUB_SOURCE for c in rows),
            margin_id_in_flight=sheet.id_placement == "margin" and margin_in_flight,
            state=sheet.state,  # type: ignore[arg-type]
            sheet_id=sheet.id,
            feed_mark_printed=sheet.feed_mark_printed,
            feed_mark_in_flight=mark_in_flight,  # every placement
            id_cell_no=sheet.id_cell_no,
            margin_rule=rules[sheet_type.id],
            type_label=sheet_type_label(
                sheet_type.vendor, sheet_type.product_codes, sheet_type.key
            ),
            printed_margin_rect=_rect_or_none(sheet.margin_id_rect),
            earlier_margin_rects=_earlier_rects(sheet.margin_id_rect),
            printed_mark_rect=_rect_or_none(sheet.feed_mark_rect),
            in_flight_boxes=in_flight_boxes,
            margin_id_unconfirmed=sheet.id_placement == "margin" and margin_unconfirmed,
            hub_cell_state=next((c.state for c in rows if c.source == HUB_SOURCE), None),
        )
    return views


def _earlier_rects(stored: Any) -> tuple[Rect, ...]:
    """The earlier margin codes of ``Sheet.margin_id_rect`` (``merged_margin_rect``)."""
    earlier = stored.get("earlier") if isinstance(stored, dict) else None
    if not isinstance(earlier, list):
        return ()
    return tuple(r for r in map(_rect_or_none, earlier) if r is not None)


def _rect_or_none(stored: Any) -> Rect | None:
    """A rectangle recorded on a sheet or a stored page (``{"x", "y", "w", "h"}``) as a ``Rect``;
    anything unreadable counts as not recorded."""
    try:
        return Rect(int(stored["x"]), int(stored["y"]), int(stored["w"]), int(stored["h"]))
    except (KeyError, TypeError, ValueError):
        return None


async def load_sheet_view(session: AsyncSession, code: str) -> SheetView:
    """The planner's view of an existing sheet, read fresh from the database.

    The sheet's **pinned** version supplies the geometry (D14). Inside ``write_transaction``
    this is the view a reservation decides on; the preview calls it without the lock.
    """
    view = (await load_sheet_views(session, [code])).get(code)
    if view is None:
        raise SheetNotFoundError()
    return view


async def _create_sheet_view(batch: NewSheetBatch, new: NewSheetIn, actor: str) -> SheetView:
    """Add a sheet (counter step included) to the caller's transaction and view it."""
    marks, note = prepare_new_sheet(new.used_cells, new.note)
    sheet, sheet_type, version = await batch.add(
        type_key=new.type_key,
        version=new.version,
        id_placement=new.id_placement,
        marks=marks,
        note=note,
        actor=actor,
        id_cell_no=new.id_cell,
    )
    return SheetView(
        code=sheet.code,
        type_key=sheet_type.key,
        type_version_id=version.id,
        geometry=version_geometry(version),
        allow_qr=sheet_type.allow_qr,
        non_free=dict.fromkeys(marks, "used"),
        id_placement=new.id_placement,
        id_printed=False,
        has_hub_cell=False,
        margin_id_in_flight=False,
        state="active",
        sheet_id=sheet.id,
        feed_mark_printed=False,
        feed_mark_in_flight=False,
        id_cell_no=new.id_cell,
        margin_rule=(await margin_rules(batch._session, [sheet_type]))[sheet_type.id],
        type_label=sheet_type_label(sheet_type.vendor, sheet_type.product_codes, sheet_type.key),
    )


# ---------------------------------------------------------------------------- reserve


class _InsertConflictError(Exception):
    """The composite key refused an insert; carries what the attempt tried to take."""

    def __init__(self, cells: list[int], *, explicit: bool) -> None:
        super().__init__("cell insert conflict")
        self.cells = cells
        self.explicit = explicit


def expected_of(pl: Plan, new_views: set[int]) -> list[ExpectedPage]:
    return [
        ExpectedPage(
            sheet=NEW_SHEET if id(p.sheet) in new_views else str(p.sheet.code),
            cells=list(p.item_cells),
            id_cell=p.id_cell,
        )
        for p in pl.pages
    ]


def _plan_detail(pages: Sequence[ExpectedPage]) -> list[dict[str, Any]]:
    return [{"sheet": p.sheet, "cells": p.cells, "id_cell": p.id_cell} for p in pages]


async def _resolve_views(
    session: AsyncSession,
    placements: Sequence[PlacementRequest],
    required_type_key: str | None,
    actor: str,
) -> tuple[list[PlacementIn], set[int]]:
    """Views for every placement. One sheet is one object (the planner's caller contract)."""
    # All existing sheets are read together, before any is created; a missing one is reported
    # where its placement comes in the loop, so the order of the refusals stays the same.
    by_code: dict[str, SheetView] = await load_sheet_views(
        session, [p.sheet_code for p in placements if p.sheet_code is not None]
    )
    new_views: set[int] = set()
    out: list[PlacementIn] = []
    # The write lock is held while this runs (R10-2): what the new sheets share is read once and
    # they go to the database in one flush, not one round trip per sheet.
    batch = NewSheetBatch(session)
    for p in placements:
        if (p.sheet_code is None) == (p.new_sheet is None):
            raise InvalidPlacementsError("sheet_or_new_sheet")
        if p.sheet_code is not None:
            view = by_code.get(p.sheet_code)
            if view is None:
                raise SheetNotFoundError()
            if required_type_key is not None and view.type_key != required_type_key:
                raise SheetTypeMismatchError(required_type_key, view.type_key)
        else:
            assert p.new_sheet is not None
            if required_type_key is not None and p.new_sheet.type_key != required_type_key:
                raise SheetTypeMismatchError(required_type_key, p.new_sheet.type_key)
            view = await _create_sheet_view(batch, p.new_sheet, actor)
            new_views.add(id(view))
        out.append(PlacementIn(sheet=view, cells=p.cells, skip=list(p.skip), count=p.count))
    await batch.flush()
    return out, new_views


async def _attempt(
    session: AsyncSession,
    *,
    placements: Sequence[PlacementRequest],
    items: Sequence[ItemMeta],
    expected: Sequence[ExpectedPage] | None,
    hw_margins_hmm: Margins | None,
    margin: MarginContext,
    required_type_key: str | None,
    actor: str,
    job_ids: Sequence[UUID] | None = None,
) -> tuple[list[ReservedPage], list[SheetTouched]]:
    explicit = any(isinstance(p.cells, list) for p in placements)
    async with write_transaction(session):
        views, new_views = await _resolve_views(session, placements, required_type_key, actor)
        # 266-14: planning is CPU work (margin and feed-mark geometry); it runs in a thread while
        # this transaction holds the write lock, so the event loop serves other requests meanwhile.
        pl = await asyncio.to_thread(
            plan, views, len(items), hw_margins_hmm=hw_margins_hmm, margin=margin
        )
        fresh = expected_of(pl, new_views)
        if expected is not None and list(expected) != fresh:
            raise PlanChangedError(_plan_detail(fresh))  # write_transaction rolls it all back
        if job_ids is not None and len(job_ids) != len(pl.pages):
            # A caller's own ids (a stored job row, #281): one per planned page, or nothing.
            raise ValueError(f"job_ids: {len(job_ids)} given, {len(pl.pages)} pages planned")

        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        pages: list[ReservedPage] = []
        touched: dict[UUID, SheetTouched] = {}
        next_item = 0
        for index, page in enumerate(pl.pages):
            sheet_id = page.sheet.sheet_id
            assert sheet_id is not None and page.sheet.code is not None
            job_id = uuid4() if job_ids is None else job_ids[index]
            assignments: list[CellAssignment] = []
            if page.id_cell is not None:
                assignments.append(
                    CellAssignment(page.id_cell, None, HUB_SOURCE, ID_CELL_PURPOSE, None)
                )
            for cell in page.item_cells:
                meta = items[next_item]
                assignments.append(
                    CellAssignment(cell, next_item, meta.source, meta.purpose, meta.ref)
                )
                next_item += 1
            rows.extend(
                {
                    "sheet_id": sheet_id,
                    "cell_no": a.cell,
                    "state": "reserved",  # D15
                    "job_id": job_id,
                    "source": a.source,
                    "purpose": a.purpose,
                    "ref": a.ref,
                    "marked_by_hand": False,
                    "updated_at": now,
                    "updated_by": actor,
                    # #248: what the cell will show, from the item it is reserved for
                    "label": None
                    if a.item_index is None
                    else stored_label(items[a.item_index], page.sheet.allow_qr),
                    "printed_at": None,
                }
                for a in assignments
            )
            pages.append(
                ReservedPage(
                    job_id=job_id,
                    sheet_id=sheet_id,
                    sheet_code=page.sheet.code,
                    type_version_id=page.sheet.type_version_id,
                    assignments=assignments,
                    id_cell=page.id_cell,
                    margin_id=page.margin_id,
                    hw_margin_cells=list(page.hw_margin_cells),
                    margin_placement=page.margin_placement,
                    id_not_printed=page.id_not_printed,
                    feed_mark=page.feed_mark,
                    back_side_pending=(
                        page.sheet.id_placement == "back_side" and not page.sheet.id_printed
                    ),
                    id_pending=page.id_pending,
                    id_pending_reason=page.id_pending_reason,
                    feed_mark_pending=page.feed_mark_pending,
                    feed_mark_reason=page.feed_mark_reason,
                )
            )
            t = touched.setdefault(
                sheet_id,
                SheetTouched(
                    code=page.sheet.code,
                    total=cell_count(page.sheet.geometry),
                    free=cell_count(page.sheet.geometry) - len(page.sheet.non_free),
                    changed=[],
                ),
            )
            t.changed.extend(a.cell for a in assignments)
        try:
            # One bulk statement under the write lock (R10-2); the composite key is the last
            # guard (spec 8).
            await session.execute(insert(SheetCell), rows)
        except IntegrityError:
            raise _InsertConflictError(
                sorted(r["cell_no"] for r in rows), explicit=explicit
            ) from None
        for t in touched.values():
            t.free -= len(t.changed)
        await session.commit()
    return pages, list(touched.values())


async def reserve(
    session: AsyncSession,
    *,
    placements: Sequence[PlacementRequest],
    items: Sequence[ItemMeta],
    expected: Sequence[ExpectedPage] | None,
    hw_margins_hmm: Margins | None,
    margin: MarginContext,
    required_type_key: str | None,
    actor: str,
    bus: EventBus | None = None,
    job_ids: Sequence[UUID] | None = None,
) -> list[ReservedPage]:
    """Plan and reserve in one write transaction; publish ``sheet.updated`` after the commit.

    ``job_ids``: the job id of each planned page, for a caller that stored its job row first
    (a Grocy label, #281); a count that differs from the plan raises ``ValueError`` and nothing
    is written. ``None``: every page gets a new id.

    ``margin`` is required on purpose: the margin context chooses the band of the margin ID, and
    a print without it would store no band (ruling T2-1). A preview without a printer calls
    ``plan`` directly.

    An ``IntegrityError`` on insert cannot happen between two lock holders; it is kept as a
    defence. Explicit cells answer ``cells_taken``; ``first_free`` re-plans once in a fresh
    transaction and then gives up with ``cells_taken``.
    """
    kwargs: dict[str, Any] = {
        "placements": placements,
        "items": items,
        "expected": expected,
        "hw_margins_hmm": hw_margins_hmm,
        "margin": margin,
        "required_type_key": required_type_key,
        "actor": actor,
        "job_ids": job_ids,
    }
    try:
        pages, touched = await _attempt(session, **kwargs)
    except _InsertConflictError as conflict:
        if conflict.explicit:
            raise CellsTakenError(conflict.cells) from None
        try:
            pages, touched = await _attempt(session, **kwargs)
        except _InsertConflictError as again:
            raise CellsTakenError(again.cells) from None
    publish_touched(bus, touched)
    logger.info("reserved %d cells on %d pages", sum(len(p.assignments) for p in pages), len(pages))
    return pages


async def reserve_exact(
    session: AsyncSession,
    *,
    job_id: UUID,
    sheet_code: str,
    cells: Sequence[tuple[int, ItemMeta]],
    id_cell: int | None,
    hw_margins_hmm: Margins | None,
    margin: MarginContext,
    actor: str,
    bus: EventBus | None = None,
) -> ReservedPage:
    """Reserve exactly these cells of one sheet for ``job_id`` (the retry of a page job).

    The planner is not asked where the cells go: they are the ones the failed job had, and the
    ID cell stays where it was (pre-flight C21), unless the sheet's ID has been printed or has a
    cell since (ruling T9-1): then it is dropped, and a job with nothing left is
    ``job_not_retryable``. One write transaction: if any cell is no longer free, nothing is
    written and the answer is ``cells_taken`` with every conflicting cell. (The insert's own
    ``IntegrityError`` is unreachable under the lock; it names all requested cells.)

    The margin ID and the feed mark are decided again with the rule ``plan`` uses
    (``decide_margin_and_mark``), for the printer, the tray and the calibration of ``margin``:
    the band chosen for the failed job is not reused. ``load_sheet_view`` reads whether another
    job carries them **before** this call inserts its own rows, because rows without a job row
    count as "in flight" (C26) and the retry's own would suppress the margin ID for good.
    """
    async with write_transaction(session):
        view = await load_sheet_view(session, sheet_code)  # in-flight flags: before the insert
        if view.state == "discarded":
            raise SheetDiscardedError()
        assert view.sheet_id is not None
        if id_cell is not None and (view.id_printed or view.has_hub_cell):
            # The planner's own rule (needs_id_cell): the ID goes out once. Another job printed
            # it, or holds a cell for it, since the first attempt (ruling T9-1).
            id_cell = None
        if not cells and id_cell is None:
            raise PageJobNotRetryableError()  # an ID-only job with nothing left to print
        wanted = [n for n, _ in cells] + ([id_cell] if id_cell is not None else [])
        total = cell_count(view.geometry)
        out = sorted(n for n in wanted if n < 1 or n > total)
        if out:
            raise CellOutOfRangeError(out, total)
        taken = sorted(n for n in wanted if n in view.non_free)
        if taken:
            raise CellsTakenError(taken)
        decision = decide_margin_and_mark(view, margin, hw_margins_hmm)

        assignments: list[CellAssignment] = []
        if id_cell is not None:
            assignments.append(CellAssignment(id_cell, None, HUB_SOURCE, ID_CELL_PURPOSE, None))
        assignments.extend(
            CellAssignment(n, i, meta.source, meta.purpose, meta.ref)
            for i, (n, meta) in enumerate(cells)
        )
        now = datetime.now(UTC)
        try:
            session.add_all(
                SheetCell(
                    sheet_id=view.sheet_id,
                    cell_no=a.cell,
                    state="reserved",  # D15
                    job_id=job_id,
                    source=a.source,
                    purpose=a.purpose,
                    ref=a.ref,
                    marked_by_hand=False,
                    updated_at=now,
                    updated_by=actor,
                    # #248: the label of the failed job's cell, as its payload stored it
                    label=None
                    if a.item_index is None
                    else stored_label(cells[a.item_index][1], view.allow_qr),
                )
                for a in assignments
            )
            await session.flush()  # the composite key is the last guard (spec 8)
        except IntegrityError:
            raise CellsTakenError(sorted(wanted)) from None
        await session.commit()
    publish_touched(
        bus,
        [
            SheetTouched(
                code=sheet_code,
                total=total,
                free=total - len(view.non_free) - len(assignments),
                changed=[a.cell for a in assignments],
            )
        ],
    )
    logger.info("re-reserved %d cells of job %s", len(assignments), log_value(str(job_id)))
    return ReservedPage(
        job_id=job_id,
        sheet_id=view.sheet_id,
        sheet_code=sheet_code,
        type_version_id=view.type_version_id,
        assignments=assignments,
        id_cell=id_cell,
        margin_id=decision.margin_id,
        hw_margin_cells=_hw_margin_cells(view.geometry, wanted, hw_margins_hmm),
        margin_placement=decision.placement,
        id_not_printed=decision.id_not_printed,
        feed_mark=decision.feed_mark,
        back_side_pending=view.id_placement == "back_side" and not view.id_printed,
        id_pending=decision.id_pending,
        id_pending_reason=decision.id_pending_reason,
        feed_mark_pending=decision.feed_mark_pending,
        feed_mark_reason=decision.feed_mark_reason,
    )


async def release(session: AsyncSession, job_id: UUID, *, bus: EventBus | None = None) -> list[int]:
    """Delete a job's ``reserved`` rows (queue submission failed after the commit).

    Cells the job already turned into used or unconfirmed are not touched.
    """
    touched: list[SheetTouched] = []
    freed: list[int] = []
    async with write_transaction(session):
        rows = await repo.reserved_cells_of_job(session, job_id)
        by_sheet: dict[UUID, list[int]] = {}
        for row in rows:
            by_sheet.setdefault(row.sheet_id, []).append(row.cell_no)
            freed.append(row.cell_no)
            await session.delete(row)  # D15: reserved -> free
        await session.flush()
        for sheet_id, cells in by_sheet.items():
            sheet = await session.get(Sheet, sheet_id, populate_existing=True)
            version = (
                None
                if sheet is None
                else await session.get(SheetTypeVersion, sheet.type_version_id)
            )
            if sheet is None or version is None:  # a sheet purged since (#204); the version is a FK
                continue
            total = cell_count(version_geometry(version))
            remaining = len(await repo.cells_of(session, sheet_id))
            touched.append(
                SheetTouched(
                    code=sheet.code,
                    total=total,
                    free=total - remaining,
                    changed=cells,
                    state=sheet.state,
                )
            )
        await session.commit()
    publish_touched(bus, touched)
    if freed:
        logger.info("released %d reserved cells of job %s", len(freed), log_value(str(job_id)))
    return sorted(freed)
