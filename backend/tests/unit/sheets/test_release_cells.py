# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""An admin releases the cells of a failed page job (#298, spec 8.2).

One test per row of the state matrix. The state is the queue's in-memory job when it holds one,
else the ``jobs`` row. Nothing that may have printed is freed: a possibly printed cell becomes
``unconfirmed``; only a cell that certainly did not print is freed.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from app.models.job import Job
from app.services.job_lifecycle import JobState as LiveState
from app.sheets import outcome
from app.sheets import type_service as ts
from app.sheets.errors import JobRunningError
from app.sheets.outcome import ReleaseReport, release_job_cells
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.unit.sheets.test_outcome import add_job, read_cells, read_sheet, seed_reserved, states
from tests.unit.sheets.test_reservation import G48, FakeBus, _fields, make_sheet

Factory = async_sessionmaker[AsyncSession]


@pytest_asyncio.fixture
async def session(async_session_factory: Factory) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        await ts.create_type(s, _fields(), G48, actor="tester")
        yield s


class FakeQueue:
    """``held_state`` as the print queue answers it: the state of a job it tracks in memory."""

    def __init__(self) -> None:
        self.held: dict[UUID, LiveState] = {}

    def held_state(self, job_id: str | UUID) -> LiveState | None:
        return self.held.get(UUID(str(job_id)))


async def _world(
    session: AsyncSession,
    factory: Factory,
    state: str | None,
    *,
    cells: tuple[int, ...] = (4, 5),
    **job: Any,
) -> UUID:
    """A sheet with ``cells`` reserved for one job; ``state=None``: the job has no row."""
    await make_sheet(session)
    job_id = uuid4()
    if state is not None:
        await add_job(session, job_id, state, **job)
    for cell in cells:
        await seed_reserved(session, factory, "", cell, job_id)
    return job_id


async def _release(
    factory: Factory, job_id: UUID, queue: FakeQueue | None = None, bus: FakeBus | None = None
) -> ReleaseReport:
    return await release_job_cells(factory, queue or FakeQueue(), bus, job_id, actor="admin-user")


async def _job(factory: Factory, job_id: UUID) -> Job:
    async with factory() as s:
        job = await s.get(Job, job_id)
        assert job is not None
        return job


# ------------------------------------------------------------------ the matrix, one row each


async def test_queued_not_runnable_frees(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(session, async_session_factory, "queued")

    report = await _release(async_session_factory, job_id)

    assert report == ReleaseReport(freed=[4, 5], unconfirmed=[], used=[])
    assert await read_cells(async_session_factory) == []


async def test_freeing_a_queued_row_ends_it(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """A row still ``queued`` whose cells are freed must never print onto them later: a queue
    that takes it up afterwards finds it ended (``mark_printing`` refuses a row not queued)."""
    job_id = await _world(session, async_session_factory, "queued")

    await _release(async_session_factory, job_id)

    job = await _job(async_session_factory, job_id)
    assert job.state == "cancelled"
    assert job.finished_at is not None


async def test_ending_a_queued_row_says_why_and_announces_it(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """Other job views see the change (a job event after the commit), and the row says why."""
    job_id = await _world(session, async_session_factory, "queued")
    bus = FakeBus()

    await _release(async_session_factory, job_id, bus=bus)

    job = await _job(async_session_factory, job_id)
    assert (job.error or "").startswith("cells_released: ")
    kinds = [e.event_type for e in bus.events]
    assert sorted(kinds) == ["job.state_changed", "sheet.updated"]
    (state_event,) = [e for e in bus.events if e.event_type == "job.state_changed"]
    assert state_event.channel == f"printer:{job.printer_id}:queue"
    assert state_event.data["job_id"] == str(job_id)
    assert (state_event.data["from_state"], state_event.data["to_state"]) == ("queued", "cancelled")
    assert state_event.data["error_code"] == "cells_released"


@pytest.mark.parametrize("state", ["failed", "cancelled", "done"])
async def test_a_release_of_an_ended_job_keeps_its_state_and_error(
    session: AsyncSession, async_session_factory: Factory, state: str
) -> None:
    job_id = await _world(session, async_session_factory, state, error="ipp_busy: x")
    bus = FakeBus()

    await _release(async_session_factory, job_id, bus=bus)

    job = await _job(async_session_factory, job_id)
    assert (job.state, job.error) == (state, "ipp_busy: x")
    assert [e.event_type for e in bus.events] == ["sheet.updated"]


async def test_queued_row_the_queue_holds_as_ended_frees(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """The queue ended the job in memory but could not write it: the row still says queued,
    and a row that never left ``queued`` was never sent."""
    job_id = await _world(session, async_session_factory, "queued")
    queue = FakeQueue()
    queue.held[job_id] = LiveState.CANCELLED

    report = await _release(async_session_factory, job_id, queue)

    assert report.freed == [4, 5]


@pytest.mark.parametrize("live", [LiveState.QUEUED, LiveState.PAUSED])
async def test_queued_runnable_is_409(
    session: AsyncSession, async_session_factory: Factory, live: LiveState
) -> None:
    job_id = await _world(session, async_session_factory, "queued")
    queue = FakeQueue()
    queue.held[job_id] = live
    bus = FakeBus()

    with pytest.raises(JobRunningError):
        await _release(async_session_factory, job_id, queue, bus)

    assert states(await read_cells(async_session_factory)) == {4: "reserved", 5: "reserved"}
    assert bus.events == []
    assert "cells_released" not in ((await _job(async_session_factory, job_id)).result or {})


@pytest.mark.parametrize("row", ["printing", "queued", "failed"])
async def test_printing_held_by_queue_is_409(
    session: AsyncSession, async_session_factory: Factory, row: str
) -> None:
    """Whatever the row says: the queue holds the job at the printer (the row may lag)."""
    job_id = await _world(session, async_session_factory, row)
    queue = FakeQueue()
    queue.held[job_id] = LiveState.PRINTING

    with pytest.raises(JobRunningError):
        await _release(async_session_factory, job_id, queue)

    assert states(await read_cells(async_session_factory)) == {4: "reserved", 5: "reserved"}


async def test_printing_row_not_in_queue_unconfirmed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(
        session, async_session_factory, "printing", result={"phase": "uploading", "started": False}
    )

    report = await _release(async_session_factory, job_id)

    assert report == ReleaseReport(freed=[], unconfirmed=[4, 5], used=[])
    assert states(await read_cells(async_session_factory)) == {4: "unconfirmed", 5: "unconfirmed"}


async def test_printing_row_the_queue_holds_as_ended_unconfirmed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(session, async_session_factory, "printing")
    queue = FakeQueue()
    queue.held[job_id] = LiveState.FAILED

    report = await _release(async_session_factory, job_id, queue)

    assert report.unconfirmed == [4, 5]


async def test_failed_started_unconfirmed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(
        session, async_session_factory, "failed", result={"started": True}, error="ipp_aborted: x"
    )

    report = await _release(async_session_factory, job_id)

    assert report.unconfirmed == [4, 5] and report.freed == []
    assert states(await read_cells(async_session_factory)) == {4: "unconfirmed", 5: "unconfirmed"}


async def test_failed_interrupted_unconfirmed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """The queue backstop stores ``interrupted`` without a result: ``started`` can be false."""
    job_id = await _world(
        session,
        async_session_factory,
        "failed",
        result={"phase": "uploading", "started": False},
        error="interrupted: the hub stopped",
    )

    report = await _release(async_session_factory, job_id)

    assert report.unconfirmed == [4, 5] and report.freed == []


async def test_failed_not_started_frees(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(
        session, async_session_factory, "failed", result={"started": False}, error="ipp_busy: x"
    )

    report = await _release(async_session_factory, job_id)

    assert report.freed == [4, 5]
    assert await read_cells(async_session_factory) == []


async def test_cancelled_started_unconfirmed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """Spec S4: a page job can be cancelled while printing (``allow_printing=True``)."""
    job_id = await _world(session, async_session_factory, "cancelled", result={"started": True})

    report = await _release(async_session_factory, job_id)

    assert report.unconfirmed == [4, 5] and report.freed == []


async def test_cancelled_interrupted_unconfirmed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(
        session, async_session_factory, "cancelled", error="interrupted: cancel lost"
    )

    report = await _release(async_session_factory, job_id)

    assert report.unconfirmed == [4, 5] and report.freed == []


async def test_cancelled_not_started_frees(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(session, async_session_factory, "cancelled", result={"started": False})

    report = await _release(async_session_factory, job_id)

    assert report.freed == [4, 5]
    assert await read_cells(async_session_factory) == []


async def test_failed_restart_unconfirmed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(
        session, async_session_factory, "failed_restart", error="page_outcome_unknown"
    )

    report = await _release(async_session_factory, job_id)

    assert report.unconfirmed == [4, 5] and report.freed == []


async def test_other_state_started_unconfirmed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """``started`` set on a row the matrix would otherwise free (a ``queued`` one: the column's
    check allows no state beyond the six) never frees."""
    job_id = await _world(session, async_session_factory, "queued", result={"started": True})

    report = await _release(async_session_factory, job_id)

    assert report.unconfirmed == [4, 5] and report.freed == []


async def test_done_sets_used_and_flags(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    await make_sheet(session)
    sheet = await read_sheet(async_session_factory)
    job_id = uuid4()
    await add_job(session, job_id, "done", margin_id=True, feed_mark=True, sheet_id=sheet.id)
    await seed_reserved(session, async_session_factory, "", 4, job_id)

    report = await _release(async_session_factory, job_id)

    assert report == ReleaseReport(freed=[], unconfirmed=[], used=[4])
    assert states(await read_cells(async_session_factory)) == {4: "used"}
    after = await read_sheet(async_session_factory)
    assert after.id_printed is True
    assert after.feed_mark_printed is True
    assert after.last_used_at is not None


async def test_unknown_job_unconfirmed(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """No row and not in the queue: retention may have purged the row after the page printed."""
    job_id = await _world(session, async_session_factory, None)

    report = await _release(async_session_factory, job_id)

    assert report.unconfirmed == [4, 5] and report.freed == []


async def test_unknown_job_without_cells_is_not_found(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    from app.sheets.errors import JobNotFoundError

    await make_sheet(session)

    with pytest.raises(JobNotFoundError):
        await _release(async_session_factory, uuid4())


# ------------------------------------------------------------------ scope and record


async def test_only_the_jobs_reserved_cells_change(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(session, async_session_factory, "failed", result={"started": True})
    other = uuid4()
    await add_job(session, other, "failed", result={"started": True})
    await seed_reserved(session, async_session_factory, "", 9, other)

    await _release(async_session_factory, job_id)

    assert states(await read_cells(async_session_factory)) == {
        4: "unconfirmed",
        5: "unconfirmed",
        9: "reserved",
    }


async def test_release_publishes_one_sheet_updated_after_the_commit(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(session, async_session_factory, "failed", result={"started": False})
    bus = FakeBus()

    await _release(async_session_factory, job_id, bus=bus)

    (event,) = bus.events
    assert event.event_type == "sheet.updated"
    assert event.data["changed"] == [4, 5]
    assert event.data["free"] == 48


async def test_second_release_changes_nothing(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(session, async_session_factory, "failed", result={"started": True})
    await _release(async_session_factory, job_id)
    first = (await _job(async_session_factory, job_id)).result
    bus = FakeBus()

    again = await _release(async_session_factory, job_id, bus=bus)

    assert again == ReleaseReport()
    assert bus.events == []
    assert states(await read_cells(async_session_factory)) == {4: "unconfirmed", 5: "unconfirmed"}
    assert (await _job(async_session_factory, job_id)).result == first  # the record stays


async def test_release_recorded_on_the_job(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    await make_sheet(session)
    job_id = uuid4()
    await add_job(session, job_id, "failed", result={"started": False, "phase": "ended"})
    await seed_reserved(session, async_session_factory, "", 4, job_id)
    await seed_reserved(session, async_session_factory, "", 5, job_id)

    await _release(async_session_factory, job_id)

    result = (await _job(async_session_factory, job_id)).result or {}
    assert result["started"] is False and result["phase"] == "ended"  # the rest is kept
    record = result["cells_released"]
    assert record["by"] == "admin-user"
    assert record["freed"] == [4, 5]
    assert record["unconfirmed"] == []
    assert record["used"] == []
    assert isinstance(record["at"], str) and record["at"].endswith("+00:00")


async def test_cells_written_by_the_admin(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    job_id = await _world(session, async_session_factory, "failed", result={"started": True})

    await _release(async_session_factory, job_id)

    assert {r.updated_by for r in await read_cells(async_session_factory)} == {"admin-user"}


async def test_db_error_rolls_back(
    session: AsyncSession, async_session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    job_id = await _world(session, async_session_factory, "queued")
    bus = FakeBus()
    real = outcome._settle_locked

    async def settle_then_fail(*args: Any, **kwargs: Any) -> Any:
        await real(*args, **kwargs)
        raise RuntimeError("disk full")

    monkeypatch.setattr(outcome, "_settle_locked", settle_then_fail)

    with pytest.raises(RuntimeError):
        await _release(async_session_factory, job_id, bus=bus)

    assert states(await read_cells(async_session_factory)) == {4: "reserved", 5: "reserved"}
    job = await _job(async_session_factory, job_id)
    assert job.state == "queued"
    assert "cells_released" not in (job.result or {})
    assert bus.events == []


async def test_queue_asked_after_the_reads(
    session: AsyncSession, async_session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrency: the queue takes the job up after the cells were read. It is asked at decision
    time, under the lock, so the release still refuses."""
    from app.repositories import sheets as sheets_repo

    job_id = await _world(session, async_session_factory, "queued")
    queue = FakeQueue()
    real = sheets_repo.jobs_by_id

    async def read_then_track(s: AsyncSession, ids: Any) -> dict[UUID, Job]:
        found = await real(s, ids)
        queue.held[job_id] = LiveState.QUEUED  # e.g. a re-wired printer's recovery took it
        return found

    monkeypatch.setattr(sheets_repo, "jobs_by_id", read_then_track)

    with pytest.raises(JobRunningError):
        await _release(async_session_factory, job_id, queue)


def test_a_state_the_matrix_does_not_name_never_frees() -> None:
    """The fallback of ``_release_outcome``: a row state outside the six (the column's check keeps
    it out of the database, an old row may still hold one) is ``unconfirmed``."""
    from app.sheets.outcome import _release_outcome

    job = Job(id=uuid4(), printer_id=uuid4(), state="paused", payload={}, result=None)

    assert _release_outcome(job, held_state=None, runnable=False) == "unconfirmed"


async def test_jobless_cells_wait_while_a_submission_is_in_flight(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """C26: a print reserves its cells, then saves and queues its job. In between the cells have no
    job row and no queue entry, yet the job is about to print. While any page submission is in
    flight the release refuses such cells (409 ``job_pending``) instead of deciding them."""
    from app.sheets.errors import JobPendingError
    from app.sheets.submissions import page_submission

    job_id = await _world(session, async_session_factory, None)
    bus = FakeBus()

    async with page_submission():
        with pytest.raises(JobPendingError):
            await _release(async_session_factory, job_id, bus=bus)
        assert states(await read_cells(async_session_factory)) == {4: "reserved", 5: "reserved"}
        assert bus.events == []

    report = await _release(async_session_factory, job_id)  # the submission ended: decided
    assert report.unconfirmed == [4, 5]


async def test_a_submission_in_flight_does_not_hold_up_a_job_with_a_row(
    session: AsyncSession, async_session_factory: Factory
) -> None:
    """Only cells without a row and queue entry can belong to a submission in flight."""
    from app.sheets.submissions import page_submission

    job_id = await _world(session, async_session_factory, "failed", result={"started": True})

    async with page_submission():
        report = await _release(async_session_factory, job_id)

    assert report.unconfirmed == [4, 5]


async def test_page_submission_counts_nested_and_failing_submissions() -> None:
    from app.sheets.submissions import page_submission, page_submissions_pending

    assert page_submissions_pending() is False
    async with page_submission():
        async with page_submission():
            assert page_submissions_pending() is True
        assert page_submissions_pending() is True
    assert page_submissions_pending() is False
    with pytest.raises(RuntimeError):
        async with page_submission():
            raise RuntimeError("the submission failed")
    assert page_submissions_pending() is False
