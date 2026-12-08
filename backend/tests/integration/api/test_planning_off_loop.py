# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Release audit of 1.8.0, run 1, R1-2: planning on imported geometry runs off the event loop.

``probe/pdf`` and the margin-code reprint (``margin-id``) planned a margin placement on the loop,
the reprint inside the margin lock and the write transaction (0.5 to 1 s for an imported type
with 16 + 16 zones). ADR 0069 point 5: the routes plan in a worker thread. The reprint plans
before it takes the lock and, if the sheet changed meanwhile, again inside it. The tests look at
where the placement runs, not at which function was called.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from app.models.sheet import Sheet
from app.sheets import planner, print_service
from sqlalchemy import select
from sqlmodel import col

from tests.integration.api.test_calibration_page_api import _factory as _api_factory
from tests.integration.api.test_calibration_page_api import _key, _printer, _type
from tests.integration.api.test_sheet_code_panel_api import _factory, _margin, _printed
from tests.integration.api.test_sheet_print_api import running

pytestmark = pytest.mark.asyncio


def _on_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


async def test_probe_pdf_plans_the_margin_off_the_loop(
    api_client_with_seed: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _type(_api_factory(), "plan-probe")
    pid = await _printer(_api_factory())
    seen: list[bool] = []
    real = planner.margin_placement_beside_mark

    def watched(*args: Any, **kwargs: Any) -> Any:
        seen.append(_on_loop())
        return real(*args, **kwargs)

    monkeypatch.setattr(planner, "margin_placement_beside_mark", watched)
    resp = await api_client_with_seed.get(
        f"/api/v1/printers/{pid}/calibration/auto/probe/pdf?type=plan-probe",
        headers=await _key(["read"]),
    )
    assert resp.status_code == 200, resp.text
    assert seen == [False]


def _watch_placements(monkeypatch: pytest.MonkeyPatch) -> list[tuple[bool, bool]]:
    """Per placement of a margin reprint: ``(ran on the loop, the margin lock was held)``."""
    seen: list[tuple[bool, bool]] = []
    real = print_service._place_id

    def watched(*args: Any, **kwargs: Any) -> Any:
        seen.append((_on_loop(), print_service._margin_reprint_lock.locked()))
        return real(*args, **kwargs)

    monkeypatch.setattr(print_service, "_place_id", watched)
    return seen


async def test_margin_reprint_plans_off_the_loop_and_before_the_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running() as rig:
        code = await _printed("margin")
        seen = _watch_placements(monkeypatch)
        resp = await _margin(rig, code)
        assert resp.status_code == 202, resp.text
        # One placement, in a thread, while no lock is held.
        assert seen == [(False, False)]


async def test_margin_reprint_plans_again_when_the_sheet_changed_before_the_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What the early plan was decided on no longer holds (the sheet's feed mark was printed in
    between): the locked part decides again, still off the loop, and the job is queued."""
    async with running() as rig:
        code = await _printed("margin")
        seen = _watch_placements(monkeypatch)
        real_early = print_service._plan_margin_reprint_early

        async def early_then_change(*args: Any, **kwargs: Any) -> Any:
            plan = await real_early(*args, **kwargs)
            async with _factory()() as s:
                row = (await s.execute(select(Sheet).where(col(Sheet.code) == code))).scalar_one()
                row.feed_mark_printed = not row.feed_mark_printed
                await s.commit()
            return plan

        monkeypatch.setattr(print_service, "_plan_margin_reprint_early", early_then_change)
        resp = await _margin(rig, code)
        assert resp.status_code == 202, resp.text
        assert seen == [(False, False), (False, True)]


async def test_the_probe_print_plans_the_margin_off_the_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``build_probe_payload`` also serves the probe print (``POST .../probe``): the same
    placement, in a worker thread, before the run takes its write lock."""
    from tests.integration.api.test_probe_routes import _probe

    async with running() as rig:
        seen: list[bool] = []
        real = planner.margin_placement_beside_mark

        def watched(*args: Any, **kwargs: Any) -> Any:
            seen.append(_on_loop())
            return real(*args, **kwargs)

        monkeypatch.setattr(planner, "margin_placement_beside_mark", watched)
        resp = await _probe(rig)
        assert resp.status_code == 202, resp.text
        assert seen == [False]
