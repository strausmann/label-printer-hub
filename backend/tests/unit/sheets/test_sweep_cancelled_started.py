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
