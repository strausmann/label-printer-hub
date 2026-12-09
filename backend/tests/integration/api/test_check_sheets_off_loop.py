# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Release audit of 1.8.0, run 1, R1-1: the check-sheet routes lay the page out off the loop.

The layout measures every text of the page (0.3 to 2.9 s for a large grid). ``/page/layout``
already runs it in a render slot (R31-2, ADR 0069); the open-sheet read and the print route
laid out the same page on the event loop. The tests look at the effect: where the layout runs
and how often, not only which function was called.
"""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID

import pytest
from app.calibration import page as page_module

from tests.integration.api.test_calibration_runs_api import _Env
from tests.integration.api.test_check_sheets import _open, _printed, _setup, env

pytestmark = pytest.mark.asyncio

__all__ = ["env"]


def _watch_layouts(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Record, per ``payload_layout`` call, whether it ran on the event loop's thread."""
    seen: list[bool] = []
    real = page_module.payload_layout

    def layout(*args: Any, **kwargs: Any) -> Any:
        try:
            asyncio.get_running_loop()
            seen.append(True)
        except RuntimeError:
            seen.append(False)
        return real(*args, **kwargs)

    monkeypatch.setattr(page_module, "payload_layout", layout)
    return seen


async def test_the_open_sheet_lays_pass_1_out_once_and_off_the_loop(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _setup(env)
    await _printed(env, "new")  # a sheet of three passes: two later passes to check
    seen = _watch_layouts(monkeypatch)
    opened = await _open(env)
    assert opened["passes_total"] == 3
    # One layout for both later passes (it was one per pass), and none on the event loop.
    assert seen == [False]


async def test_a_later_pass_print_lays_the_page_out_off_the_loop(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page codes of the print and the run line box of pass 2 are laid out in a thread."""
    await _setup(env)
    seen = _watch_layouts(monkeypatch)
    await _printed(env, "new")
    await _printed(env, "next")
    assert seen, "the print never laid a page out"
    assert not any(seen), f"{seen.count(True)} of {len(seen)} layouts ran on the event loop"


async def test_the_open_sheet_without_pass_1s_job_lays_nothing_out(
    env: _Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pass 1's job was cleaned up: there is no layout to read the slots from, so every later
    pass prints its crosses only, and nothing is laid out for it."""
    from app.models.job import Job
    from sqlalchemy import delete

    await _setup(env)
    first = await _printed(env, "new")
    async with env.factory() as s:
        await s.execute(delete(Job).where(Job.id == UUID(first)))
        await s.commit()
    seen = _watch_layouts(monkeypatch)
    opened = await _open(env)
    assert opened["run_line_slots"] == 0
    assert opened["passes_without_run_line"] == [2, 3]
    assert seen == []
