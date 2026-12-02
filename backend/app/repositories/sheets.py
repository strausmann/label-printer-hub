# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Queries for physical sheets and their non-free cells (spec 7.1).

Reads that a write decides on run inside the writer's transaction, after the write lock. They
use ``populate_existing`` so a long-lived session never decides on a row it loaded before
another session changed it.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    delete,
    exists,
    false,
    func,
    literal_column,
    not_,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.models.job import PAGE_SHEET_EXPR, Job, JobState, json_at
from app.models.sheet import Sheet, SheetCell, SheetIdCounter, SheetType, SheetTypeVersion

_FRESH = {"populate_existing": True}


async def get_type_by_key(session: AsyncSession, key: str) -> SheetType | None:
    result = await session.execute(
        select(SheetType).where(col(SheetType.key) == key).execution_options(**_FRESH)
    )
    return result.scalar_one_or_none()


async def get_by_code(session: AsyncSession, code: str) -> Sheet | None:
    result = await session.execute(
        select(Sheet).where(col(Sheet.code) == code).execution_options(**_FRESH)
    )
    return result.scalar_one_or_none()


async def cells_of(session: AsyncSession, sheet_id: UUID) -> list[SheetCell]:
    result = await session.execute(
        select(SheetCell)
        .where(col(SheetCell.sheet_id) == sheet_id)
        .order_by(col(SheetCell.cell_no))
        .execution_options(**_FRESH)
    )
    return list(result.scalars().all())


async def sheets_by_codes(session: AsyncSession, codes: Sequence[str]) -> dict[str, Sheet]:
    """The sheets with these codes, fresh; a code that does not exist is not in the answer."""
    result = await session.execute(
        select(Sheet).where(col(Sheet.code).in_(list(codes))).execution_options(**_FRESH)
    )
    return {sheet.code: sheet for sheet in result.scalars().all()}


async def types_by_ids(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, SheetType]:
    result = await session.execute(
        select(SheetType).where(col(SheetType.id).in_(list(ids))).execution_options(**_FRESH)
    )
    return {t.id: t for t in result.scalars().all()}


async def versions_by_ids(
    session: AsyncSession, ids: Sequence[UUID]
) -> dict[UUID, SheetTypeVersion]:
    result = await session.execute(
        select(SheetTypeVersion)
        .where(col(SheetTypeVersion.id).in_(list(ids)))
        .execution_options(**_FRESH)
    )
    return {v.id: v for v in result.scalars().all()}


async def cells_of_many(
    session: AsyncSession, sheet_ids: Sequence[UUID]
) -> dict[UUID, list[SheetCell]]:
    """The non-free cells of each sheet, by cell number (one statement for all of them)."""
    out: dict[UUID, list[SheetCell]] = {sid: [] for sid in sheet_ids}
    result = await session.execute(
        select(SheetCell)
        .where(col(SheetCell.sheet_id).in_(list(sheet_ids)))
        .order_by(col(SheetCell.sheet_id), col(SheetCell.cell_no))
        .execution_options(**_FRESH)
    )
    for cell in result.scalars().all():
        out[cell.sheet_id].append(cell)
    return out


async def counter(session: AsyncSession, prefix: str) -> SheetIdCounter | None:
    return await session.get(SheetIdCounter, prefix, populate_existing=True)


def _cell_count(state: str) -> Any:
    """The sheet's cells in ``state``, correlated to the outer ``sheets`` row.

    A lookup on the ``(sheet_id, cell_no)`` primary key per sheet, never a pass over every row of
    ``sheet_cells`` (#204: a list request costs the sheets it looks at, not the whole archive).
    """
    return (
        select(func.count())
        .select_from(SheetCell)
        .where(col(SheetCell.sheet_id) == col(Sheet.id), col(SheetCell.state) == state)
        .correlate(Sheet)
        .scalar_subquery()
    )


@dataclass(frozen=True)
class SheetListFilter:
    """What ``GET /api/v1/sheets`` narrows by; every part runs in SQL (#204)."""

    type_id: UUID | None = None
    sheet_state: str | None = None  # ``active``, ``discarded`` or ``None`` (all)
    full: bool = False  # only active sheets without a free cell
    q: str | None = None  # part of the code, case-insensitive
    back_missing: bool = False  # a wanted code on the back is not confirmed yet
    hide_used_up: bool = False  # leave out active sheets without a free cell


def _listing(f: SheetListFilter) -> tuple[Any, ColumnElement[int], ColumnElement[bool]]:
    """The sheet rows with their counts, narrowed by ``f`` except ``hide_used_up``.

    Returns the statement, the free-cell expression (cells of the pinned version minus the
    used, reserved and unconfirmed ones) and the "used up" condition (active, nothing free).
    """
    used = _cell_count("used")
    reserved = _cell_count("reserved")
    unconfirmed = _cell_count("unconfirmed")
    free = col(SheetTypeVersion.cols) * col(SheetTypeVersion.rows) - used - reserved - unconfirmed
    used_up = and_(col(Sheet.state) == "active", free <= 0)
    stmt = (
        select(Sheet, SheetType, SheetTypeVersion, used, reserved, unconfirmed)
        .join(SheetType, col(SheetType.id) == col(Sheet.type_id))
        .join(SheetTypeVersion, col(SheetTypeVersion.id) == col(Sheet.type_version_id))
    )
    if f.type_id is not None:
        stmt = stmt.where(col(Sheet.type_id) == f.type_id)
    if f.sheet_state is not None:
        stmt = stmt.where(col(Sheet.state) == f.sheet_state)
    if f.full:
        stmt = stmt.where(used_up)
    if f.q:
        stmt = stmt.where(func.lower(col(Sheet.code)).contains(f.q.lower(), autoescape=True))
    if f.back_missing:  # the rule of ``sheet_service.back_side_missing``
        stmt = stmt.where(
            col(Sheet.state) == "active",
            or_(
                and_(col(Sheet.id_placement) == "back_side", col(Sheet.id_printed).is_(false())),
                and_(
                    col(Sheet.id_placement) != "back_side",
                    col(Sheet.back_side_state) == "pending",
                ),
            ),
        )
    return stmt, free, used_up


_ListRow = tuple[Sheet, SheetType, SheetTypeVersion, int, int, int]


def _rows(result: Any) -> list[_ListRow]:
    return [(row[0], row[1], row[2], int(row[3]), int(row[4]), int(row[5])) for row in result.all()]


async def list_with_counts(
    session: AsyncSession, *, type_id: UUID | None, sheet_state: str | None
) -> Sequence[_ListRow]:
    """Sheets with type, pinned version and the number of used/reserved/unconfirmed cells.

    Unordered and unbounded: for one type's active sheets only, which the per-type cap bounds.
    """
    stmt, _free, _used_up = _listing(SheetListFilter(type_id=type_id, sheet_state=sheet_state))
    return _rows(await session.execute(stmt))


async def list_page(
    session: AsyncSession,
    f: SheetListFilter,
    *,
    free_at_least: int,
    limit: int,
    offset: int,
) -> tuple[list[_ListRow], bool]:
    """One page in the OC-34 order: rows with ``free >= free_at_least`` first, then most free,
    then (length, code) so a five-digit code comes after the four-digit ones (264-05).

    Returns the rows and whether more follow (one row more is read to know).
    """
    rows = _rows(
        await session.execute(
            page_statement(f, free_at_least=free_at_least, limit=limit, offset=offset)
        )
    )
    return rows[:limit], len(rows) > limit


def page_statement(f: SheetListFilter, *, free_at_least: int, limit: int, offset: int) -> Any:
    """The statement of ``list_page``: one row more than ``limit``, to know whether more follow."""
    stmt, free, used_up = _listing(f)
    if f.hide_used_up:
        stmt = stmt.where(not_(used_up))
    return (
        stmt.order_by(
            case((free >= free_at_least, 0), else_=1),
            free.desc(),
            func.length(col(Sheet.code)),
            col(Sheet.code),
        )
        .limit(limit + 1)
        .offset(offset)
    )


async def count_used_up(session: AsyncSession, f: SheetListFilter) -> int:
    """How many sheets matching ``f`` are used up (what ``hide_used_up`` leaves out)."""
    result = await session.execute(used_up_count_statement(f))
    return int(result.scalar_one())


def used_up_count_statement(f: SheetListFilter) -> Any:
    """The statement of ``count_used_up``."""
    stmt, _free, used_up = _listing(f)
    inner = stmt.where(used_up).with_only_columns(col(Sheet.id)).subquery()
    return select(func.count()).select_from(inner)


async def count_active(session: AsyncSession, type_id: UUID | None = None) -> int:
    """Active sheets of the hub, or of one type (the caps, #204)."""
    stmt = select(func.count()).select_from(Sheet).where(col(Sheet.state) == "active")
    if type_id is not None:
        stmt = stmt.where(col(Sheet.type_id) == type_id)
    return int((await session.execute(stmt)).scalar_one())


async def purge_candidates(
    session: AsyncSession, *, discarded_before: datetime, limit: int
) -> tuple[list[tuple[UUID, str]], bool]:
    """Discarded sheets discarded before the cut-off, oldest first, and whether more match."""
    result = await session.execute(
        select(col(Sheet.id), col(Sheet.code))
        .where(
            col(Sheet.state) == "discarded",
            col(Sheet.discarded_at).is_not(None),
            col(Sheet.discarded_at) < discarded_before,
        )
        .order_by(col(Sheet.discarded_at), col(Sheet.code))
        .limit(limit + 1)
        .execution_options(**_FRESH)
    )
    rows = [(sid, code) for sid, code in result.all()]
    return rows[:limit], len(rows) > limit


async def purge_state_of(
    session: AsyncSession, codes: Sequence[str]
) -> dict[str, tuple[UUID, str, datetime | None]]:
    """``code -> (id, state, discarded_at)`` of the named sheets that exist (#204, review F10)."""
    result = await session.execute(
        select(col(Sheet.code), col(Sheet.id), col(Sheet.state), col(Sheet.discarded_at))
        .where(col(Sheet.code).in_(list(codes)))
        .execution_options(**_FRESH)
    )
    return {code: (sid, state, at) for code, sid, state, at in result.all()}


async def delete_sheets(session: AsyncSession, sheet_ids: Sequence[UUID]) -> None:
    """Delete the sheets and their cells; the prefix counters stay as they are."""
    ids = list(sheet_ids)
    for start in range(0, len(ids), _JOB_CHUNK):
        chunk = ids[start : start + _JOB_CHUNK]
        await session.execute(delete(SheetCell).where(col(SheetCell.sheet_id).in_(chunk)))
        await session.execute(delete(Sheet).where(col(Sheet.id).in_(chunk)))


async def cells_by_ref(
    session: AsyncSession, *, source: str, ref: str
) -> Sequence[tuple[str, SheetCell]]:
    """Cells of an integration item with their sheet code, newest first."""
    result = await session.execute(
        select(col(Sheet.code), SheetCell)
        .join(Sheet, col(Sheet.id) == col(SheetCell.sheet_id))
        .where(col(SheetCell.source) == source, col(SheetCell.ref) == ref)
        .order_by(col(SheetCell.updated_at).desc(), col(Sheet.code), col(SheetCell.cell_no))
    )
    return [(code, cell) for code, cell in result.all()]


async def unattached_reservation_sheets(
    session: AsyncSession, sheet_ids: Sequence[UUID]
) -> set[UUID]:
    """Which of the sheets have a ``reserved`` cell whose job has no ``jobs`` row yet, or
    whose job is a stored Grocy row not handed off yet (``queued`` with ``payload.deferred``,
    #281): neither tells yet whether its page carries the margin ID or the feed mark (C26)."""
    no_row = ~exists().where(col(Job.id) == col(SheetCell.job_id))
    deferred = exists().where(
        col(Job.id) == col(SheetCell.job_id),
        col(Job.state) == JobState.QUEUED.value,
        literal_column(json_at("$.deferred")) == 1,
    )
    result = await session.execute(
        select(col(SheetCell.sheet_id))
        .where(
            col(SheetCell.sheet_id).in_(list(sheet_ids)),
            col(SheetCell.state) == "reserved",
            no_row | deferred,
        )
        .distinct()
        .execution_options(**_FRESH)
    )
    return set(result.scalars().all())


_CARRIED_KEYS = ("margin_id", "feed_mark", "margin_id_rect", "geometry")
"""The ``detail`` entries the in-flight rules read: what a page carries, and (#246) where its
margin ID and feed mark sit, which needs the stored rectangle and the page's geometry."""


def _carried(key: str) -> tuple[ColumnElement[Any], ColumnElement[Any]]:
    path = f"$.detail.{key}"
    return (
        literal_column(json_at(path)),
        literal_column(f"CASE WHEN json_valid(payload) THEN json_type(payload, '{path}') END"),
    )


async def _carrier_rows(session: AsyncSession, *where: ColumnElement[bool]) -> list[dict[str, Any]]:
    """What the jobs matching ``where`` carry, without their payloads.

    Only the sheet id and the small ``detail`` entries the in-flight rules look at are selected
    (``_CARRIED_KEYS``: a margin ID, a feed mark, a rectangle, the geometry); a payload holds
    every cell's label and can be megabytes. Rows come back shaped like the part of a payload
    ``_active_sheet_page_carries`` reads, so the rule stays one function.
    """
    columns: list[ColumnElement[Any]] = [literal_column(PAGE_SHEET_EXPR)]
    for key in _CARRIED_KEYS:
        columns.extend(_carried(key))
    result = await session.execute(
        select(*columns)
        .select_from(Job)
        .where(literal_column(json_at("$.kind")) == "sheet_page", *where)
        .execution_options(**_FRESH)
    )
    out: list[dict[str, Any]] = []
    for sheet, *carried in result.all():
        detail: dict[str, Any] = {"sheet_id": sheet}
        for i, key in enumerate(_CARRIED_KEYS):
            raw, kind = carried[2 * i], carried[2 * i + 1]
            # json_extract answers an object or an array as JSON text, a scalar as a value.
            detail[key] = json.loads(raw) if kind in ("object", "array") and raw else raw
        out.append({"kind": "sheet_page", "detail": detail})
    return out


def _of_sheets(sheet_ids: Sequence[UUID]) -> ColumnElement[bool]:
    return literal_column(PAGE_SHEET_EXPR).in_([str(i) for i in sheet_ids])


async def active_job_payloads(
    session: AsyncSession, sheet_ids: Sequence[UUID]
) -> list[dict[str, Any]]:
    """What the queued or printing page jobs of these sheets carry.

    Scoped to the sheets by the index on the sheet expression, so the cost does not depend on
    how many unrelated jobs are queued (R11-1).
    """
    return await _carrier_rows(
        session,
        _of_sheets(sheet_ids),
        col(Job.state).in_((JobState.QUEUED.value, JobState.PRINTING.value)),
    )


async def back_side_job_active(session: AsyncSession, sheet_id: UUID) -> bool:
    """Whether a ``sheet_back_page`` job of the sheet is queued or printing."""
    result = await session.execute(
        select(func.count())
        .select_from(Job)
        .where(
            literal_column(json_at("$.kind")) == "sheet_back_page",
            _of_sheets([sheet_id]),
            col(Job.state).in_((JobState.QUEUED.value, JobState.PRINTING.value)),
        )
        .execution_options(**_FRESH)
    )
    return int(result.scalar_one()) > 0


async def unconfirmed_job_payloads(
    session: AsyncSession, sheet_ids: Sequence[UUID]
) -> list[dict[str, Any]]:
    """What the jobs that still own an ``unconfirmed`` cell of these sheets carry.

    Such a job may have printed its page, so what it carried (margin ID, feed mark) counts as
    maybe printed until a human resolves the cells (spec 10.2a, F3-1). Retention spares these
    jobs, so their rows exist; a cell whose row is gone contributes nothing.
    """
    return await _carrier_rows(
        session,
        _of_sheets(sheet_ids),
        col(Job.id).in_(
            select(col(SheetCell.job_id)).where(
                col(SheetCell.sheet_id).in_(list(sheet_ids)),
                col(SheetCell.state) == "unconfirmed",
                col(SheetCell.job_id).is_not(None),
            )
        ),
    )


async def unsettled_job_payloads(
    session: AsyncSession, sheet_ids: Sequence[UUID]
) -> list[dict[str, Any]]:
    """What the jobs that are over but still own a ``reserved`` cell of these sheets carry.

    A page job's end is committed first and its cells are settled by the outcome handler in a
    second transaction. Between the two the job is no longer queued or printing and its cells
    are not yet ``used`` or ``unconfirmed``, so neither of the other rules sees what it carried
    (R10-4). A job that ended cleanly without printing counts too until its cells are freed: at
    worst the margin ID moves to a later job.
    """
    return await _carrier_rows(
        session,
        _of_sheets(sheet_ids),
        col(Job.state).not_in((JobState.QUEUED.value, JobState.PRINTING.value)),
        col(Job.id).in_(
            select(col(SheetCell.job_id)).where(
                col(SheetCell.sheet_id).in_(list(sheet_ids)),
                col(SheetCell.state) == "reserved",
                col(SheetCell.job_id).is_not(None),
            )
        ),
    )


async def reserved_cells_of_job(session: AsyncSession, job_id: UUID) -> list[SheetCell]:
    result = await session.execute(
        select(SheetCell)
        .where(col(SheetCell.job_id) == job_id, col(SheetCell.state) == "reserved")
        .order_by(col(SheetCell.sheet_id), col(SheetCell.cell_no))
        .execution_options(**_FRESH)
    )
    return list(result.scalars().all())


async def unconfirmed_cells_of_job(session: AsyncSession, job_id: UUID) -> list[int]:
    """The numbers of the ``unconfirmed`` cells that still point at the job (OC-42)."""
    result = await session.execute(
        select(col(SheetCell.cell_no))
        .where(col(SheetCell.job_id) == job_id, col(SheetCell.state) == "unconfirmed")
        .order_by(col(SheetCell.cell_no))
        .execution_options(**_FRESH)
    )
    return list(result.scalars().all())


async def all_reserved_cells(session: AsyncSession) -> list[SheetCell]:
    """Every ``reserved`` cell of every sheet (the startup sweep)."""
    result = await session.execute(
        select(SheetCell)
        .where(col(SheetCell.state) == "reserved")
        .order_by(col(SheetCell.sheet_id), col(SheetCell.cell_no))
        .execution_options(**_FRESH)
    )
    return list(result.scalars().all())


_JOB_CHUNK = 500  # well below SQLite's bound-variable limit


async def jobs_by_id(session: AsyncSession, job_ids: Sequence[UUID]) -> dict[UUID, Job]:
    """The ``jobs`` rows that exist among ``job_ids`` (a missing id has no entry)."""
    found: dict[UUID, Job] = {}
    ids = list(job_ids)
    for start in range(0, len(ids), _JOB_CHUNK):
        result = await session.execute(
            select(Job)
            .where(col(Job.id).in_(ids[start : start + _JOB_CHUNK]))
            .execution_options(**_FRESH)
        )
        found.update({j.id: j for j in result.scalars().all()})
    return found


def _carried_sheet(job: Job | None, key: str) -> str | None:
    if job is None or not isinstance(job.payload, dict):
        return None
    if job.payload.get("kind") != "sheet_page":
        return None
    detail = job.payload.get("detail")
    if not isinstance(detail, dict) or not detail.get(key):
        return None
    return str(detail.get("sheet_id"))


def margin_id_sheet(job: Job | None) -> str | None:
    """The sheet id a ``sheet_page`` job's margin ID belongs to; ``None``: it carries none.

    A job row already deleted by retention (``job is None``) counts as not carrying one.
    """
    return _carried_sheet(job, "margin_id")


def feed_mark_sheet(job: Job | None) -> str | None:
    """The sheet id a ``sheet_page`` job's feed-direction mark belongs to; ``None``: none."""
    return _carried_sheet(job, "feed_mark")
