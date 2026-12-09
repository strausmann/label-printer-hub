# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Release audit of 1.8.0, run 1, R1-3 (the batch reprint): ``reprint_from`` and the web address.

A reprint re-queues labels of a stopped run from their stored rows and from the pictures the run
holds. A label of a looked-up item stored under the internal base, whose integration got a web
address since, is drawn again with the code a first print would print now; its new row stores
that code. A label without such a code keeps its picture.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from app.integrations import links
from app.services.print_queue import PrintQueue, RunStateError
from PIL import Image

from tests.unit.services.test_print_queue_tape_runs import (
    TapeRoll,
    _run,
    _stopped,
    _until,
)

pytestmark = pytest.mark.anyio

BASE = "http://snipe.internal.example.invalid"
WEB = "https://inventory.example.invalid/snipe"
REDRAWN = (111, 22)


class _Settings:
    def get(self, key: str) -> Any:
        return {
            "integrations.snipeit.url": BASE,
            "integrations.snipeit.web_url": WEB,
        }.get(key, "")


@pytest.fixture
def web_address() -> Iterator[None]:
    previous = links.bind_settings(_Settings())
    yield
    links.bind_settings(previous)


async def test_a_reprint_draws_the_web_address_set_after_the_run_was_queued(
    web_address: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    printer = TapeRoll(15)
    sizes: list[tuple[int, int]] = []
    real_print = printer.print_images

    async def watched(images: list[Image.Image], **kw: Any) -> None:
        sizes.extend(i.size for i in images)
        await real_print(images, **kw)

    printer.print_images = watched  # type: ignore[method-assign]
    queue, run_id, ids, store = await _run(printer, 30)
    try:
        await _until(_stopped(queue, run_id))
        printer.k = None
        drawn: list[str] = []

        def redraw(self: PrintQueue, payload: dict[str, Any]) -> Image.Image:
            drawn.append(payload["label_data"]["qr_payload"])
            return Image.new("1", REDRAWN, color=1)

        monkeypatch.setattr(PrintQueue, "_rerender_from_db_payload", redraw)
        # Label 14 is a Snipe-IT item stored under the internal base; the rest are manual.
        row = await store.get(ids[13])
        assert row is not None
        row.payload["label_data"]["source_app"] = "snipeit"
        row.payload["label_data"]["qr_payload"] = f"{BASE}/hardware/14"

        result = await queue.reprint_from(run_id, 14)
        await _until(lambda: queue.run_info(run_id) is None)

        assert drawn == [f"{WEB}/hardware/14"]  # drawn again, with the web address
        first = await store.get(result.new_job_ids[0])
        assert first is not None
        assert first.payload["label_data"]["qr_payload"] == f"{WEB}/hardware/14"
        assert sizes.count(REDRAWN) == 1  # only that label got a new picture
        # The source row is history and keeps the code it was queued with.
        assert row.payload["label_data"]["qr_payload"] == f"{BASE}/hardware/14"
    finally:
        await queue.stop(timeout_s=2.0)


async def test_a_label_that_cannot_be_drawn_again_stops_the_reprint_cleanly(
    web_address: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The picture of a label whose code moved cannot be drawn: the reprint answers
    ``run_pictures_lost``, the run stays stopped and no new job exists."""
    printer = TapeRoll(15)
    queue, run_id, ids, store = await _run(printer, 30)
    try:
        await _until(_stopped(queue, run_id))
        printer.k = None

        def broken(self: PrintQueue, payload: dict[str, Any]) -> Image.Image:
            raise ValueError("cannot draw")

        monkeypatch.setattr(PrintQueue, "_rerender_from_db_payload", broken)
        row = await store.get(ids[13])
        assert row is not None
        row.payload["label_data"]["source_app"] = "snipeit"
        row.payload["label_data"]["qr_payload"] = f"{BASE}/hardware/14"
        before = len(queue.run_info(run_id).job_ids)  # type: ignore[union-attr]

        with pytest.raises(RunStateError) as raised:
            await queue.reprint_from(run_id, 14)

        assert raised.value.code == "run_pictures_lost"
        info = queue.run_info(run_id)
        assert info is not None and info.state == "stopped"
        assert len(info.job_ids) == before  # nothing was queued
    finally:
        await queue.stop(timeout_s=2.0)


async def test_a_dropped_picture_is_drawn_again_from_the_stored_row(web_address: None) -> None:
    """A label whose code did not move and whose picture the run dropped is drawn from its row
    (the existing path); the reprint prints it with that new drawing, not an empty picture."""
    printer = TapeRoll(15)
    sizes: list[tuple[int, int]] = []
    real_print = printer.print_images

    async def watched(images: list[Image.Image], **kw: Any) -> None:
        sizes.extend(i.size for i in images)
        await real_print(images, **kw)

    printer.print_images = watched  # type: ignore[method-assign]
    queue, run_id, ids, _store = await _run(printer, 30)
    try:
        await _until(_stopped(queue, run_id))
        printer.k = None
        queue._live_run(run_id).payloads.pop(str(ids[13]))  # dropped while the run waited

        result = await queue.reprint_from(run_id, 14)
        await _until(lambda: queue.run_info(run_id) is None)

        assert len(result.new_job_ids) == 17
        # The run's blank pictures are 80 x 40; the one drawn from the row is a real label.
        assert sum(1 for s in sizes[15:] if s != (80, 40)) == 1
    finally:
        await queue.stop(timeout_s=2.0)
