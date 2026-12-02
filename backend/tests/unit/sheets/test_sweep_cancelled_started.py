# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Spec S4: both sweeps leave the cells of a page job cancelled while printing ``unconfirmed``.

A page job can end ``cancelled`` after it started at the printer (``mark_cancelled(...,
allow_printing=True)``). Until 1.8.0 ``_decide`` freed every cancelled job's cells, so a sweep
could free a cell that had printed. Now ``cancelled`` follows the same possibly-printed test as
``failed``: ``result.started`` set, or an ``interrupted:`` error.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from app.sheets import type_service as ts
from app.sheets.outcome import sweep_orphan_reservations
from app.sheets.sweep import SheetReservationSweep
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.unit.sheets.test_outcome import add_job, read_cells, seed_reserved, states
from tests.unit.sheets.test_reservation import G48, _fields, make_sheet
from tests.unit.sheets.test_sweep import FakeQueue, age_jobs

Factory = async_sessionmaker[AsyncSession]

CASES: dict[str, dict[str, Any]] = {
    "started": {"result": {"started": True}},
    "interrupted": {"result": {"started": False}, "error": "interrupted: lost"},
    "clean": {"result": {"started": False}},
}
EXPECTED = {"started": "unconfirmed", "interrupted": "unconfirmed", "clean": None}


@pytest_asyncio.fixture
async def session(async_session_factory: Factory) -> AsyncIterator[AsyncSession]:
    async with async_session_factory() as s:
        await ts.create_type(s, _fields(), G48, actor="tester")
        yield s


async def _cancelled_world(session: AsyncSession, factory: Factory) -> dict[str, int]:
    await make_sheet(session)
    world: dict[str, int] = {}
    for n, (name, kw) in enumerate(CASES.items(), start=1):
        job_id = uuid4()
        await add_job(session, job_id, "cancelled", **kw)
        await seed_reserved(session, factory, "", n, job_id)
        world[name] = n
    return world


@pytest.mark.parametrize("sweep", ["periodic", "startup"])
async def test_sweep_treats_cancelled_while_printing_as_unconfirmed(
    session: AsyncSession, async_session_factory: Factory, sweep: str
) -> None:
    world = await _cancelled_world(session, async_session_factory)
    if sweep == "periodic":
        await age_jobs(async_session_factory)
        await SheetReservationSweep(async_session_factory, FakeQueue(), None).run_once()
    else:
        await sweep_orphan_reservations(async_session_factory)

    got = states(await read_cells(async_session_factory))
    assert {name: got.get(cell) for name, cell in world.items()} == EXPECTED


@pytest.mark.parametrize("rule", [True, False])
async def test_handler_sweeps_and_release_share_one_rule(
    session: AsyncSession,
    async_session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
    rule: bool,
) -> None:
    """Spec S4: one function decides "may have printed" for the outcome handler, both sweeps and
    the release. A different rule put into ``_possibly_printed`` changes all four at once (the
    test against a second copy of the rule in ``on_ended``)."""
    from app.sheets import outcome
    from app.sheets.outcome import SheetCellsOutcome, release_job_cells

    monkeypatch.setattr(outcome, "_possibly_printed", lambda **_kw: rule)
    expected = "unconfirmed" if rule else None
    await make_sheet(session)
    # The opposite of what the real rule says, so the patched rule shows in the result.
    handler_job, swept_job, released_job = uuid4(), uuid4(), uuid4()
    started = not rule
    await seed_reserved(session, async_session_factory, "", 1, handler_job)
    await add_job(session, swept_job, "cancelled", result={"started": started})
    await seed_reserved(session, async_session_factory, "", 2, swept_job)
    await add_job(session, released_job, "failed", result={"started": started})
    await seed_reserved(session, async_session_factory, "", 3, released_job)

    await SheetCellsOutcome(async_session_factory, None).on_ended(
        handler_job, state="failed", started=started, error_code="ipp_aborted"
    )
    report = await release_job_cells(async_session_factory, None, None, released_job, actor="admin")
    await sweep_orphan_reservations(async_session_factory)

    got = states(await read_cells(async_session_factory))
    assert {n: got.get(n) for n in (1, 2, 3)} == {1: expected, 2: expected, 3: expected}
    assert (report.unconfirmed if rule else report.freed) == [3]  # the release decided cell 3
