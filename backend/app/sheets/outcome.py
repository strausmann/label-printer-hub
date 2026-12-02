# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""How a sheet page job ends decides its cells (spec 8, D15) and the startup orphan sweep.

D15: cells are reserved at job creation (``reservation``), and this module owns the other
transitions:

* the job completed        -> ``used``       (``sheets.last_used_at`` is set);
* it ended cleanly, never printed -> the rows are deleted (the cells are free);
* it may have printed (started, interrupted, outcome unknown) -> ``unconfirmed``.

``SheetCellsOutcome`` is the outcome handler of the ``sheet_page`` kind. Every call is one write
transaction under the sheet write lock, touches only ``reserved`` rows of that job (so a second
call, or a late contradicting one, changes nothing and publishes nothing) and publishes
``sheet.updated`` after the commit. ``id_printed`` and ``feed_mark_printed`` are set in the **same**
transaction that turns the cells into ``used``: a crash can never leave used cells with an ID
label or mark that is "not printed" (or the reverse). A job that fails cleanly leaves them
false (OC-40, OC-56).

``release_job_cells`` is the admin's way out (#298, spec 8.2): it settles the ``reserved`` cells
of one job that is not running, by the same rule (``_release_outcome``), recorded on the job.

``sweep_orphan_reservations`` repairs reservations whose job ended, or vanished, while the hub
was down. It applies the same rule to what the database holds. A job counts as possibly printed
if ``result.started`` is true, ``jobs.error`` starts with ``interrupted:`` or the state is
``failed_restart``: the queue backstop persists an interrupted job *without* a result (the
stored one can still say ``started: false``), so ``started`` alone would free the cells of a
page that may have printed, and a second label would be printed on top of it (C4). The same
test holds for a ``cancelled`` job: a page job can be cancelled after it started at the printer
(spec S4).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.job import Job, JobState
from app.models.sheet import Sheet, SheetCell, SheetTypeVersion
from app.repositories import sheets as repo
from app.repositories.write_lock import write_transaction
from app.services.event_bus import EventBus
from app.services.job_lifecycle import JobState as LiveState
from app.services.page_jobs import PagePayload
from app.services.producers.print_queue_producer import publish_job_state_changed
from app.sheets.errors import JobNotFoundError, JobPendingError, JobRunningError
from app.sheets.events import SheetTouched, publish_touched
from app.sheets.geometry import cell_count
from app.sheets.sheet_page import SheetPageDetail, printed_margin_rect, printed_mark_rect
from app.sheets.sheet_service import HUB_SOURCE
from app.sheets.submissions import page_submissions_pending
from app.sheets.text import log_value
from app.sheets.type_service import version_geometry

logger = logging.getLogger(__name__)

SessionFactory = async_sessionmaker[AsyncSession]
Outcome = Literal["used", "unconfirmed", "free"]

ACTOR = "hub"
INTERRUPTED = "interrupted"

SWEEP_GRACE = timedelta(seconds=30)
"""A reservation commits before its page job is saved (C26). In that window the rows have no
``jobs`` row yet and are not orphans: the sweep spares rows younger than this.

Only safe at startup: the sweep runs in the lifespan before the app serves a request, so no
live request owns a job-less row; age is merely a belt. A periodic sweep must not decide by
age alone (a slow ``submit_page_job`` under load would lose its reservation while the job
prints): it has to ask the in-memory queue (``queue.has_job``) as well."""

__all__ = [
    "SWEEP_GRACE",
    "ReleaseReport",
    "SheetCellsOutcome",
    "SweepReport",
    "release_job_cells",
    "sweep_orphan_reservations",
    "sweep_reservations",
]


# ---------------------------------------------------------------------------- shared core


async def _summary(session: AsyncSession, sheet: Sheet, changed: list[int]) -> SheetTouched:
    version = await session.get(SheetTypeVersion, sheet.type_version_id)
    assert version is not None  # a foreign key
    total = cell_count(version_geometry(version))
    remaining = len(await repo.cells_of(session, sheet.id))
    return SheetTouched(
        code=sheet.code, total=total, free=total - remaining, changed=changed, state=sheet.state
    )


async def _settle_locked(
    session: AsyncSession,
    decisions: Sequence[tuple[SheetCell, Outcome]],
    jobs: dict[UUID, Job],
    *,
    actor: str = ACTOR,
) -> list[SheetTouched]:
    """Apply the decisions. The caller holds the write lock and commits.

    ``id_printed`` and ``feed_mark_printed`` are set only by a decision that moves a cell
    reserved -> used (T5-2): a late or contradicting call finds no reserved row and changes
    nothing. Nothing is committed here, so cells and the flags always land together.
    """
    now = datetime.now(UTC)
    changed: dict[UUID, list[int]] = {}
    used_at: dict[UUID, datetime] = {}
    id_printed_on: set[UUID] = set()
    margin_rects: dict[UUID, dict[str, int]] = {}
    mark_rects: dict[UUID, dict[str, int]] = {}
    feed_mark_on: set[UUID] = set()
    for row, outcome in decisions:
        changed.setdefault(row.sheet_id, []).append(row.cell_no)
        if outcome == "free":
            await session.delete(row)  # D15: reserved -> free
            continue
        row.state = outcome  # D15: reserved -> used | unconfirmed
        row.updated_at = now
        row.updated_by = actor
        if outcome != "used":
            continue
        job = jobs.get(row.job_id) if row.job_id is not None else None
        finished = job.finished_at if job is not None else None
        stamp = _aware(finished) if finished is not None else now
        row.printed_at = stamp  # #248: when the cell got its label
        used_at[row.sheet_id] = max(used_at.get(row.sheet_id, stamp), stamp)
        carries_margin = repo.margin_id_sheet(job)
        if row.source == HUB_SOURCE or carries_margin:
            id_printed_on.add(row.sheet_id)  # the ID label is on the sheet now
        if carries_margin and job is not None:
            rect = printed_margin_rect((job.payload or {}).get("detail"))
            if rect is not None:  # where it sits, for a feed mark printed later (#246)
                margin_rects[row.sheet_id] = rect
        if repo.feed_mark_sheet(job):  # its own check: the ID-cell job carries both
            feed_mark_on.add(row.sheet_id)  # the orientation mark is on the sheet now
            mark_rect = (
                None if job is None else printed_mark_rect((job.payload or {}).get("detail"))
            )
            if mark_rect is not None:  # where it sits, for a code reprinted later (#246)
                mark_rects[row.sheet_id] = mark_rect
    await session.flush()
    touched: list[SheetTouched] = []
    for sheet_id in sorted(changed, key=str):
        sheet = await session.get(Sheet, sheet_id, populate_existing=True)
        if sheet is None:  # purged since (#204): its cells went with it
            continue
        if sheet_id in used_at:
            known = _aware(sheet.last_used_at) if sheet.last_used_at is not None else None
            if known is None or used_at[sheet_id] > known:
                sheet.last_used_at = used_at[sheet_id]  # the job's finish time, never earlier
        if sheet_id in id_printed_on:
            sheet.id_printed = True
        if sheet_id in margin_rects:
            sheet.margin_id_rect = margin_rects[sheet_id]
        if sheet_id in feed_mark_on:
            sheet.feed_mark_printed = True
            if sheet_id in mark_rects:
                sheet.feed_mark_rect = mark_rects[sheet_id]
        await session.flush()
        touched.append(await _summary(session, sheet, sorted(changed[sheet_id])))
    return touched


# ---------------------------------------------------------------------------- handler


class SheetCellsOutcome:
    """``PageOutcomeHandler`` of the ``sheet_page`` kind."""

    def __init__(self, session_factory: SessionFactory, bus: EventBus | None) -> None:
        self._factory = session_factory
        self._bus = bus

    async def on_started(self, job_id: UUID) -> None:
        """A documented no-op: the cells stay ``reserved``.

        ``on_started`` is best-effort (a crash between the persisted ``started`` and the call
        leaves it undelivered), so nothing here may depend on it. ``started`` reaches this
        class through ``on_ended``; a restart through ``on_unknown``.
        """
        del job_id

    async def on_completed(self, job_id: UUID) -> None:
        await self._apply(job_id, "used")

    async def on_ended(
        self,
        job_id: UUID,
        *,
        state: Literal["cancelled", "failed"],
        started: bool,
        error_code: str,
    ) -> None:
        del state
        # The rule of the sweeps and the release (spec S4), from the call's own values.
        await self._apply(job_id, _ended_outcome(started=started, error=error_code))

    async def on_unknown(self, job_id: UUID) -> None:
        await self._apply(job_id, "unconfirmed")

    async def may_recover(self, job_id: UUID, payload: PagePayload) -> bool:
        """The recovery check of the ``sheet_page`` kind (263-47): a ``queued`` sheet page prints
        after a restart only while every cell it prints (and its ID cell) is still ``reserved``
        for this job on its sheet. Cells freed meanwhile may carry another print's labels. A
        payload that does not describe a sheet page is refused (it could not render either)."""
        try:
            detail = SheetPageDetail.model_validate(payload.detail)
        except ValueError:
            return False
        wanted = {c.cell for c in detail.cells}
        if detail.id_cell is not None:
            wanted.add(detail.id_cell.cell)
        async with self._factory() as session:
            rows = await repo.reserved_cells_of_job(session, job_id)
        held = {r.cell_no for r in rows if r.sheet_id == detail.sheet_id}
        return wanted <= held

    async def _apply(self, job_id: UUID, outcome: Outcome) -> None:
        async with self._factory() as session, write_transaction(session):
            rows = await repo.reserved_cells_of_job(session, job_id)
            jobs = await repo.jobs_by_id(session, [job_id])
            touched = await _settle_locked(session, [(r, outcome) for r in rows], jobs)
            await session.commit()
        publish_touched(self._bus, touched)
        if touched:
            logger.info("job %s ended: cells %s", log_value(str(job_id)), outcome)


# ---------------------------------------------------------------------------- sweep


@dataclass
class SweepReport:
    """What a sweep changed, in cells."""

    used: int = 0
    unconfirmed: int = 0
    freed: int = 0
    untouched: int = 0
    """Cells of jobs that are still queued or printing."""
    spared: int = 0
    """Cells younger than the grace period whose job has no ``jobs`` row yet."""


def _possibly_printed(*, started: bool, error: str | None) -> bool:
    """The one test of "this page may have printed" (spec S4), for the outcome handler, both
    sweeps and the release. ``error`` is an error code (``on_ended``) or a stored ``code: text``
    (``jobs.error``). ``interrupted`` means it may have printed whatever ``started`` says (C4)."""
    code = (error or "").split(":", 1)[0].strip()
    return started or code == INTERRUPTED


def _ended_outcome(*, started: bool, error: str | None) -> Outcome:
    """What the cells of a page job that ended ``failed`` or ``cancelled`` become."""
    return "unconfirmed" if _possibly_printed(started=started, error=error) else "free"


def _stored_possibly_printed(job: Job) -> bool:
    return _possibly_printed(started=(job.result or {}).get("started") is True, error=job.error)


def _decide(job: Job) -> Outcome | None:
    """The outcome a stored job state stands for; ``None``: it is not over."""
    if job.state == JobState.DONE.value:
        return "used"
    if job.state == JobState.FAILED_RESTART.value:
        return "unconfirmed"
    if job.state in (JobState.CANCELLED.value, JobState.FAILED.value):
        # A page job can be cancelled after it started at the printer (spec S4): the same test.
        return _ended_outcome(started=(job.result or {}).get("started") is True, error=job.error)
    return None  # queued, printing: the job still decides


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


async def sweep_orphan_reservations(
    session_factory: SessionFactory,
    *,
    bus: EventBus | None = None,
    grace: timedelta = SWEEP_GRACE,
) -> SweepReport:
    """Settle ``reserved`` cells whose job ended, or vanished, while the hub was down.

    One write transaction: the lock comes first, every read happens after it. A cell with no
    ``jobs`` row is deleted only if it is older than ``grace``: a reservation that has just
    committed has no job row yet, and the job is saved after the commit, so re-reading under
    the lock cannot tell the two apart; only age can (C26).
    """
    return await sweep_reservations(session_factory, bus=bus, grace=grace)


async def sweep_reservations(
    session_factory: SessionFactory,
    *,
    bus: EventBus | None = None,
    grace: timedelta = SWEEP_GRACE,
    keep: Callable[[Job], bool] | None = None,
    settle_jobless: bool = True,
    name: str = "orphan sweep",
) -> SweepReport:
    """The selection and settling of ``sweep_orphan_reservations``, with two narrowings for a
    sweep that runs while the hub serves requests (``SheetReservationSweep``).

    ``keep(job)`` is asked for a job whose stored state is over; ``True`` leaves its cells to
    the job (it still runs in memory, or ended a moment ago). It is called after every read, under
    the write lock, so a job taken up after the cells were read is still asked about.
    ``settle_jobless=False`` leaves cells without a ``jobs`` row alone (counted ``spared``).
    """
    report = SweepReport()
    async with session_factory() as session, write_transaction(session):
        reserved = await repo.all_reserved_cells(session)
        jobs = await repo.jobs_by_id(session, sorted({r.job_id for r in reserved if r.job_id}))
        cutoff = datetime.now(UTC) - grace
        decisions: list[tuple[SheetCell, Outcome]] = []
        for row in reserved:
            job = jobs.get(row.job_id) if row.job_id is not None else None
            if job is None:
                if not settle_jobless or _aware(row.updated_at) > cutoff:
                    report.spared += 1
                else:
                    # T5-1: the row may have been purged by retention after the page printed,
                    # so "never saved" cannot be told from "printed and forgotten": say so.
                    decisions.append((row, "unconfirmed"))
                continue
            outcome = _decide(job)
            if outcome is None or (keep is not None and keep(job)):
                report.untouched += 1
            else:
                decisions.append((row, outcome))
        touched = await _settle_locked(session, decisions, jobs)
        await session.commit()
    for _, outcome in decisions:
        if outcome == "used":
            report.used += 1
        elif outcome == "unconfirmed":
            report.unconfirmed += 1
        else:
            report.freed += 1
    publish_touched(bus, touched)
    if decisions or (report.spared and settle_jobless):
        logger.info(
            "%s: %d used, %d unconfirmed, %d freed, %d untouched, %d spared",
            name,
            report.used,
            report.unconfirmed,
            report.freed,
            report.untouched,
            report.spared,
        )
    return report


# ---------------------------------------------------------------------------- release (#298)


@dataclass
class ReleaseReport:
    """The cell numbers an admin release changed, by what they became."""

    freed: list[int] = field(default_factory=list)
    unconfirmed: list[int] = field(default_factory=list)
    used: list[int] = field(default_factory=list)


class _HeldQueue(Protocol):
    def held_state(self, job_id: str | UUID) -> LiveState | None: ...


_RUNNABLE = frozenset({LiveState.QUEUED, LiveState.PAUSED})

CELLS_RELEASED = "cells_released"
"""The error code of a ``queued`` job ended because an admin freed its cells (#298)."""
CELLS_RELEASED_ERROR = f"{CELLS_RELEASED}: An admin released the cells before the job printed."


def _release_outcome(
    job: Job | None, *, held_state: LiveState | None, runnable: bool
) -> Outcome | Literal["refuse"]:
    """The state matrix of spec 8.2: what the ``reserved`` cells of a job become on release.

    ``held_state`` is the queue's in-memory state of the job (``None``: it does not hold it),
    ``runnable`` whether the queue would still print it. Only a job that certainly did not
    print frees its cells; every terminal state is decided by ``_decide``, the rule of the
    outcome handler and both sweeps (spec S4).
    """
    if runnable or held_state == LiveState.PRINTING:
        return "refuse"  # the job still runs: its own outcome settles the cells
    if job is None:
        return "unconfirmed"  # no row: retention may have purged it after the page printed (T5-1)
    if job.state == JobState.QUEUED.value:
        # Never left ``queued`` (``mark_printing`` comes before the upload): never sent.
        return "unconfirmed" if _stored_possibly_printed(job) else "free"
    if job.state == JobState.PRINTING.value:
        return "unconfirmed"  # the queue lost it at the printer: the outcome is unknown
    return _decide(job) or "unconfirmed"  # a state the matrix does not name never frees


_REPORT_FIELD: dict[Outcome, str] = {"free": "freed", "unconfirmed": "unconfirmed", "used": "used"}


async def release_job_cells(
    session_factory: SessionFactory,
    queue: _HeldQueue | None,
    bus: EventBus | None,
    job_id: UUID,
    *,
    actor: str,
) -> ReleaseReport:
    """Settle the ``reserved`` cells of a job that is not running (the admin action, #298).

    One write transaction under the sheet write lock, touching only that job's ``reserved``
    rows: a race with the startup recovery or the periodic sweep settles each cell once, and a
    second release changes nothing. The queue is asked after the reads, under the lock. A
    ``queued`` row whose cells are freed is ended (``cancelled``, error ``cells_released``) in the
    same transaction, so a queue that takes it up later never prints onto them (``mark_printing``
    refuses it); its ``job.state_changed`` goes out after the commit. Recorded
    on the job as ``result.cells_released``; ``sheet.updated`` is published after the commit.

    Raises ``JobRunningError`` while the queue holds the job as runnable or at the printer,
    ``JobPendingError`` for cells of a job with no row and no queue entry while a page submission
    is in flight (they may be that print's, C26), and ``JobNotFoundError`` for a job with no row,
    no cells and not in the queue.
    """
    report = ReleaseReport()
    async with session_factory() as session, write_transaction(session):
        rows = await repo.reserved_cells_of_job(session, job_id)
        jobs = await repo.jobs_by_id(session, [job_id])
        job = jobs.get(job_id)
        held = queue.held_state(job_id) if queue is not None else None  # at decision time
        decided = _release_outcome(job, held_state=held, runnable=held in _RUNNABLE)
        if decided == "refuse":
            raise JobRunningError(detail={"job_id": str(job_id)})
        if job is None and held is None and rows and page_submissions_pending():
            # C26: a print in flight reserves first and saves its job after; these cells may be
            # its own and print a moment later. Asked under the lock, after the reads.
            raise JobPendingError(detail={"job_id": str(job_id)})
        if not rows:
            if job is None and held is None:
                raise JobNotFoundError(detail={"job_id": str(job_id)})
            return report  # nothing reserved (any more): nothing changes, nothing is recorded
        cells = sorted(r.cell_no for r in rows)
        getattr(report, _REPORT_FIELD[decided]).extend(cells)
        now = datetime.now(UTC)
        ended: Job | None = None
        if job is not None and decided == "free" and job.state == JobState.QUEUED.value:
            job.state = JobState.CANCELLED.value
            job.finished_at = now
            job.error = CELLS_RELEASED_ERROR  # the row says why it ended
            ended = job
        touched = await _settle_locked(session, [(r, decided) for r in rows], jobs, actor=actor)
        if job is not None:
            job.result = {
                **(job.result or {}),
                "cells_released": {
                    "by": actor,
                    "at": now.isoformat(),
                    "freed": report.freed,
                    "unconfirmed": report.unconfirmed,
                    "used": report.used,
                },
            }
        await session.commit()
    publish_touched(bus, touched)
    if ended is not None:  # no worker transition announces it: other job views would keep "queued"
        publish_job_state_changed(
            bus,
            printer_id=ended.printer_id,
            job_id=ended.id,
            from_state=JobState.QUEUED.value,
            to_state=JobState.CANCELLED.value,
            error_code=CELLS_RELEASED,
        )
    logger.info("job %s: cells released (%s)", log_value(str(job_id)), decided)
    return report
