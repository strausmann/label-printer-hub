# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``POST /api/v1/jobs/{id}/release-cells`` (#298, spec 8.2): admin only, and races.

The state matrix is tested in ``tests/unit/sheets/test_release_cells.py``. Here: the route
(scope, answer, record, 409, 404) and the release racing the periodic sweep and the startup
recovery on the production engine (SERIALIZABLE, WAL, the real write lock): every cell is
settled exactly once, with one ``sheet.updated`` per change, and both sides agree.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from app.models.job import Job
from app.models.sheet import Sheet, SheetCell
from app.services.job_lifecycle import JobState as LiveState
from app.sheets.outcome import release_job_cells, sweep_orphan_reservations
from app.sheets.sweep import SheetReservationSweep
from sqlalchemy import select

from tests.integration.api.test_sheet_print_api import _err, _printer, _sheet, _type, running
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio

ROUNDS = 6


class _Bus:
    """Records ``sheet.updated`` events."""

    def __init__(self) -> None:
        self.events: list[Any] = []
        self._n = 0

    def next_event_id(self, channel: str) -> int:
        self._n += 1
        return self._n

    def publish(self, channel: str, event: Any) -> None:
        self.events.append(event)


class _Queue:
    """Holds nothing: the jobs of these races are over."""

    def has_job(self, job_id: str | UUID) -> bool:
        return False

    def held_state(self, job_id: str | UUID) -> LiveState | None:
        return None


async def _admin() -> dict[str, str]:
    return {"X-Label-Hub-Key": await _insert_key(["admin"])}


_PRINTER: dict[str, UUID] = {}


async def _job(state: str, *, aged: bool = True, **kw: Any) -> UUID:
    """A page-job row on the test's printer (``running`` makes one, a race ``_race_printer``)."""
    job_id = uuid4()
    stamp = datetime.now(UTC) - timedelta(hours=2) if aged else datetime.now(UTC)
    async with _factory()() as s:
        s.add(
            Job(
                id=job_id,
                printer_id=_PRINTER["id"],
                state=state,
                payload={"kind": "sheet_page", "detail": {"margin_id": False}},
                created_at=stamp,
                updated_at=stamp,
                **kw,
            )
        )
        await s.commit()
    return job_id


async def _reserve(code: str, job_id: UUID | None, *cells: int) -> None:
    async with _factory()() as s:
        sheet = (await s.execute(select(Sheet).where(Sheet.code == code))).scalar_one()
        for cell in cells:
            s.add(
                SheetCell(
                    sheet_id=sheet.id,
                    cell_no=cell,
                    state="reserved",
                    job_id=job_id,
                    source="api",
                    purpose="p",
                    ref=None,
                    marked_by_hand=False,
                    updated_at=datetime.now(UTC) - timedelta(hours=1),
                    updated_by="t",
                )
            )
        await s.commit()


async def _states(code: str) -> dict[int, str]:
    async with _factory()() as s:
        sheet = (await s.execute(select(Sheet).where(Sheet.code == code))).scalar_one()
        rows = (await s.execute(select(SheetCell).where(SheetCell.sheet_id == sheet.id))).scalars()
        return {r.cell_no: r.state for r in rows}


async def _row(job_id: UUID) -> Job:
    async with _factory()() as s:
        job = await s.get(Job, job_id)
        assert job is not None
        return job


# ------------------------------------------------------------------ the route


async def test_non_admin_403() -> None:
    async with running() as rig:
        _PRINTER["id"] = rig.printer_id
        code = await _sheet()
        job_id = await _job("failed", result={"started": True})
        await _reserve(code, job_id, 4, 5)
        for headers in (rig.key, rig.reader):
            resp = await rig.client.post(f"/api/v1/jobs/{job_id}/release-cells", headers=headers)
            assert resp.status_code == 403, resp.text
        assert await _states(code) == {4: "reserved", 5: "reserved"}


async def test_admin_release_answers_and_records() -> None:
    async with running() as rig:
        _PRINTER["id"] = rig.printer_id
        code = await _sheet()
        job_id = await _job("failed", result={"started": True}, error="ipp_aborted: x")
        await _reserve(code, job_id, 4, 5)
        admin = await _admin()

        resp = await rig.client.post(f"/api/v1/jobs/{job_id}/release-cells", headers=admin)

        assert resp.status_code == 200, resp.text
        assert resp.json() == {
            "job_id": str(job_id),
            "freed": [],
            "unconfirmed": [4, 5],
            "used": [],
        }
        assert await _states(code) == {4: "unconfirmed", 5: "unconfirmed"}
        shown = await rig.client.get(f"/api/v1/jobs/{job_id}", headers=admin)
        record = shown.json()["result"]["cells_released"]
        assert record["unconfirmed"] == [4, 5] and record["freed"] == []
        assert record["by"].startswith("key:")


async def test_release_recorded_on_the_job() -> None:
    """The record survives on the row and a second release keeps it (it changes nothing)."""
    async with running() as rig:
        _PRINTER["id"] = rig.printer_id
        code = await _sheet()
        job_id = await _job("cancelled", result={"started": False})
        await _reserve(code, job_id, 7)
        admin = await _admin()

        first = await rig.client.post(f"/api/v1/jobs/{job_id}/release-cells", headers=admin)
        again = await rig.client.post(f"/api/v1/jobs/{job_id}/release-cells", headers=admin)

        assert first.json()["freed"] == [7]
        assert again.status_code == 200
        assert again.json() == {"job_id": str(job_id), "freed": [], "unconfirmed": [], "used": []}
        record = ((await _row(job_id)).result or {})["cells_released"]
        assert record["freed"] == [7]
        assert await _states(code) == {}


async def test_running_job_is_409(monkeypatch: pytest.MonkeyPatch) -> None:
    async with running() as rig:
        _PRINTER["id"] = rig.printer_id
        code = await _sheet()
        job_id = await _job("queued")
        await _reserve(code, job_id, 4)
        queue = rig.app.state.print_queue
        monkeypatch.setattr(queue, "held_state", lambda _id: LiveState.QUEUED)

        resp = await rig.client.post(f"/api/v1/jobs/{job_id}/release-cells", headers=await _admin())

        assert resp.status_code == 409, resp.text
        assert _err(resp)["error_code"] == "job_running"
        assert await _states(code) == {4: "reserved"}
        assert (await _row(job_id)).state == "queued"


async def test_unknown_job_without_cells_is_404() -> None:
    async with running() as rig:
        _PRINTER["id"] = rig.printer_id
        resp = await rig.client.post(
            f"/api/v1/jobs/{uuid4()}/release-cells", headers=await _admin()
        )

        assert resp.status_code == 404, resp.text
        assert _err(resp)["error_code"] == "job_not_found"


async def test_unknown_job_with_cells_is_released() -> None:
    """The row was purged (T5-1): the cells may have printed, so they become unconfirmed."""
    async with running() as rig:
        _PRINTER["id"] = rig.printer_id
        code = await _sheet()
        job_id = uuid4()
        await _reserve(code, job_id, 3)

        resp = await rig.client.post(f"/api/v1/jobs/{job_id}/release-cells", headers=await _admin())

        assert resp.status_code == 200, resp.text
        assert resp.json()["unconfirmed"] == [3]


async def test_db_error_rolls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.sheets import outcome

    async with running() as rig:
        _PRINTER["id"] = rig.printer_id
        code = await _sheet()
        job_id = await _job("queued")
        await _reserve(code, job_id, 4)
        real = outcome._settle_locked

        async def settle_then_fail(*args: Any, **kwargs: Any) -> Any:
            await real(*args, **kwargs)
            raise RuntimeError("disk full")

        monkeypatch.setattr(outcome, "_settle_locked", settle_then_fail)

        with pytest.raises(RuntimeError):
            await rig.client.post(f"/api/v1/jobs/{job_id}/release-cells", headers=await _admin())

        assert await _states(code) == {4: "reserved"}
        row = await _row(job_id)
        assert row.state == "queued" and "cells_released" not in (row.result or {})


# ------------------------------------------------------------------ races (production engine)


async def _race_printer() -> None:
    await _type()
    _PRINTER["id"] = await _printer("race-1")


async def _race_world() -> tuple[str, dict[str, UUID], dict[str, tuple[int, ...]]]:
    """Three ended jobs on one sheet, two cells each: one per outcome."""
    code = await _sheet()
    jobs = {
        "cancelled_started": await _job("cancelled", result={"started": True}),
        "done": await _job("done", result={"started": True}),
        "failed_clean": await _job("failed", result={"started": False}, error="ipp_busy: x"),
    }
    cells = {"cancelled_started": (1, 2), "done": (3, 4), "failed_clean": (5, 6)}
    for name, job_id in jobs.items():
        await _reserve(code, job_id, *cells[name])
    return code, jobs, cells


EXPECTED = {1: "unconfirmed", 2: "unconfirmed", 3: "used", 4: "used"}


def _settled_once(bus: _Bus) -> None:
    """Every cell appears in exactly one event: each change was published once."""
    changed = [c for e in bus.events for c in e.data["changed"]]
    assert sorted(changed) == [1, 2, 3, 4, 5, 6], changed


async def test_release_racing_the_sweep_settles_each_cell_once(production_engine) -> None:
    await _race_printer()
    sweep_won = release_won = 0
    for _ in range(ROUNDS):
        code, jobs, _cells = await _race_world()
        bus = _Bus()
        sweep = SheetReservationSweep(_factory(), _Queue(), bus)

        released, swept = await asyncio.gather(
            release_job_cells(_factory(), _Queue(), bus, jobs["cancelled_started"], actor="admin"),
            sweep.run_once(),
        )

        assert await _states(code) == EXPECTED  # both sides reach the same outcome
        _settled_once(bus)
        assert len(bus.events) in (1, 2)  # one per write that changed something
        if released.unconfirmed:
            release_won += 1
            assert swept.unconfirmed == 0 and swept.used == 2 and swept.freed == 2
        else:
            sweep_won += 1
            assert swept.unconfirmed == 2
        # A second release of the same job changes nothing.
        again = await release_job_cells(
            _factory(), _Queue(), bus, jobs["cancelled_started"], actor="admin"
        )
        assert (again.freed, again.unconfirmed, again.used) == ([], [], [])
    assert sweep_won + release_won == ROUNDS


async def test_release_racing_startup_recovery_settles_once(production_engine) -> None:
    await _race_printer()
    for _ in range(ROUNDS):
        code, jobs, _cells = await _race_world()
        bus = _Bus()

        results = await asyncio.gather(
            release_job_cells(_factory(), _Queue(), bus, jobs["done"], actor="admin"),
            release_job_cells(_factory(), _Queue(), bus, jobs["failed_clean"], actor="admin"),
            sweep_orphan_reservations(_factory(), bus=bus),  # type: ignore[arg-type]
        )

        assert await _states(code) == EXPECTED
        _settled_once(bus)
        release_done, release_clean, swept = results
        assert len(release_done.used) + swept.used == 2  # cells 3 and 4, by one side only
        assert len(release_clean.freed) + swept.freed == 2  # cells 5 and 6
        released_done = (await _row(jobs["done"])).result or {}
        if "cells_released" in released_done:
            assert released_done["cells_released"]["used"] == [3, 4]


async def test_two_releases_at_once_settle_once(production_engine) -> None:
    """Two admins release the same job at the same moment: each cell is settled once, by one of
    them, with one ``sheet.updated``; the other changes and records nothing."""
    await _race_printer()
    for _ in range(ROUNDS):
        code, jobs, cells = await _race_world()
        for name, job_id in jobs.items():
            bus = _Bus()

            first, second = await asyncio.gather(
                release_job_cells(_factory(), _Queue(), bus, job_id, actor="admin-1"),
                release_job_cells(_factory(), _Queue(), bus, job_id, actor="admin-2"),
            )

            settled = [r for r in (first, second) if r.freed or r.unconfirmed or r.used]
            assert len(settled) == 1, (name, first, second)
            (winner,) = settled
            assert sorted(winner.freed + winner.unconfirmed + winner.used) == list(cells[name])
            changed = [c for e in bus.events for c in e.data["changed"]]
            assert sorted(changed) == list(cells[name]) and len(bus.events) == 1
            record = ((await _row(job_id)).result or {})["cells_released"]
            assert record["by"] in ("admin-1", "admin-2")
        assert await _states(code) == EXPECTED


@pytest.mark.parametrize("how", ["print", "retry", "id_label"])
async def test_release_waits_for_a_print_still_being_submitted(
    production_engine, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    """Codex P1 on #465: a print reserves its cells, then saves and queues its page. In between the
    cells have no job row and no queue entry. A release there must not decide them (they print a
    moment later), so it answers 409 ``job_pending``; the page then prints onto its own cells.
    For every way a page is submitted: a sheet print, the retry of a page job, and a new sheet
    whose ID label goes into a cell."""
    from app.sheets import print_service

    from tests.integration.api.test_page_job_retry import _fail_cleanly, _retry
    from tests.integration.api.test_sheet_print_api import _body

    hold = False
    reserved_now = asyncio.Event()
    go_on = asyncio.Event()

    def held(real: Any) -> Any:
        async def after_the_reservation(*args: Any, **kwargs: Any) -> Any:
            done = await real(*args, **kwargs)
            if hold:
                reserved_now.set()
                await go_on.wait()
            return done

        return after_the_reservation

    monkeypatch.setattr(print_service, "reserve", held(print_service.reserve))
    monkeypatch.setattr(print_service, "reserve_exact", held(print_service.reserve_exact))
    async with running() as rig:
        admin = await _admin()
        before: set[UUID | None] = set()
        if how == "print":
            code = await _sheet()
            hold = True
            submitting = asyncio.create_task(rig.print(_body(code, 2)))
        elif how == "retry":
            failed_id, code = await _fail_cleanly(rig, _body(await _sheet(), 2))
            hold = True
            submitting = asyncio.create_task(_retry(rig, failed_id))
        else:
            hold = True
            submitting = asyncio.create_task(
                rig.client.post(
                    "/api/v1/sheets",
                    json={"type": "acme-t1", "id_placement": "cell", "printer": rig.printer},
                    headers=rig.key,
                )
            )
        async with asyncio.timeout(30):
            await reserved_now.wait()
        async with _factory()() as s:
            rows = (
                (await s.execute(select(SheetCell).where(SheetCell.state == "reserved")))
                .scalars()
                .all()
            )
            job_ids = {r.job_id for r in rows} - before
            code = (await s.get(Sheet, rows[0].sheet_id)).code  # type: ignore[union-attr]
            (job_id,) = job_ids
            assert job_id is not None and await s.get(Job, job_id) is None  # the C26 window
        assert rig.app.state.print_queue.held_state(job_id) is None

        resp = await rig.client.post(f"/api/v1/jobs/{job_id}/release-cells", headers=admin)

        assert resp.status_code == 409, resp.text
        assert _err(resp)["error_code"] == "job_pending"
        assert "unconfirmed" not in (await _states(code)).values()
        go_on.set()
        answer = await submitting
        assert answer.status_code in (201, 202), answer.text
        done = await rig.until_sheet(code, lambda s: s["reserved"] == 0)
        mine = [c for c in done["cells"] if c.get("job_id") == str(job_id)]
        assert mine and {c["state"] for c in mine} == {"used"}  # printed onto its own cells


async def test_a_print_in_its_item_lookups_does_not_hold_back_a_release(
    production_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whole-branch review 1.8.0, M2: the window in which a release answers ``job_pending``
    starts at the reservation, not at the lookups before it (which may wait for a slow
    integration). A row-less orphan is released while another print still looks its items up."""
    from app.sheets import print_service

    from tests.integration.api.test_sheet_print_api import _body

    looking_up = asyncio.Event()
    go_on = asyncio.Event()
    real = print_service.resolve_items

    async def slow_lookup(*args: Any, **kwargs: Any) -> Any:
        looking_up.set()
        await go_on.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(print_service, "resolve_items", slow_lookup)
    async with running() as rig:
        _PRINTER["id"] = rig.printer_id
        admin = await _admin()
        printing = await _sheet()
        orphaned = await _sheet()
        orphan = uuid4()
        await _reserve(orphaned, orphan, 3)  # the row was purged (T5-1)
        submitting = asyncio.create_task(rig.print(_body(printing, 2)))
        async with asyncio.timeout(30):
            await looking_up.wait()

        resp = await rig.client.post(f"/api/v1/jobs/{orphan}/release-cells", headers=admin)

        go_on.set()
        answer = await submitting
        assert resp.status_code == 200, resp.text
        assert resp.json()["unconfirmed"] == [3]
        assert answer.status_code in (201, 202), answer.text


async def test_release_waits_until_the_page_is_handed_to_the_queue(
    production_engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-review of #469, T1: the window ends at the hand-off, not at the reservation. Held on
    the way into ``PrintQueue.submit_page_job`` (batch committed, no job row, no queue entry yet),
    a release of the print's job still answers 409 ``job_pending``."""
    from app.services.print_queue import PrintQueue

    from tests.integration.api.test_sheet_print_api import _body

    handing_over = asyncio.Event()
    go_on = asyncio.Event()
    real = PrintQueue.submit_page_job

    async def held(self: PrintQueue, *args: Any, **kwargs: Any) -> Any:
        handing_over.set()
        await go_on.wait()
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(PrintQueue, "submit_page_job", held)
    async with running() as rig:
        admin = await _admin()
        code = await _sheet()
        submitting = asyncio.create_task(rig.print(_body(code, 2)))
        async with asyncio.timeout(30):
            await handing_over.wait()
        async with _factory()() as s:
            rows = (
                (await s.execute(select(SheetCell).where(SheetCell.state == "reserved")))
                .scalars()
                .all()
            )
            (job_id,) = {r.job_id for r in rows}
            assert job_id is not None and await s.get(Job, job_id) is None  # still row-less

        resp = await rig.client.post(f"/api/v1/jobs/{job_id}/release-cells", headers=admin)

        go_on.set()
        answer = await submitting
        assert resp.status_code == 409, resp.text
        assert _err(resp)["error_code"] == "job_pending"
        assert answer.status_code in (201, 202), answer.text
