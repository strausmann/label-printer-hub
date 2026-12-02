# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A test label keeps the resolution it was drawn at after a restart and a retry (review of
#469, T2): both queue paths that rebuild a job from its row pass ``drawn_dpi`` to the printer,
so a 360 dpi P-touch does not print the label at twice its size."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from app.models.job import Job as DbJob
from app.printer_backends.snmp_helper import PreflightStatus
from app.services.job_store import MemoryJobStore
from app.services.layout_engine import LayoutEngine
from app.services.print_queue import PrintQueue
from app.services.print_service import PrintService
from app.services.test_label import TapeTestText
from app.services.test_label import test_label_band as band_of
from PIL import Image

_PRINTER = UUID("dddddddd-0000-0000-0000-000000000469")


class _Recorder:
    """A queue printer that records the options each label is sent with."""

    def __init__(self) -> None:
        self.id = _PRINTER
        self.options: list[dict[str, Any]] = []

    async def print_image(self, image: Image.Image, *, tape_mm: int, **options: Any) -> None:
        self.options.append(dict(options))

    async def print_images(
        self, images: list[Image.Image], *, tape_mm: int, **options: Any
    ) -> None:
        for image in images:
            await self.print_image(image, tape_mm=tape_mm, **options)


async def _test_label_payload() -> dict[str, Any]:
    """The stored payload of a test label for a PT-P900W (360 dpi) on 12 mm tape."""
    backend = AsyncMock()
    backend.preflight_check = AsyncMock(
        return_value=PreflightStatus(hr_printer_status="idle", loaded_tape_mm=12, error_flags=[])
    )
    queue = MagicMock()
    queue.submit_with_id = AsyncMock()
    store = MagicMock()
    store.save_queued = AsyncMock()
    svc = PrintService(
        printer_id=_PRINTER, backend=backend, queue=queue, store=store, engine=LayoutEngine()
    )
    text = TapeTestText(
        printer="Workshop", width_mm=12, printed_at="2026-12-02 01:00", version="1.8.0",
        qr_payload="https://hub.example.invalid/printers/x",
    )  # fmt: skip
    await svc.submit_test_label(lambda _mm: text, lambda mm: band_of("ptouch", "PT-P900W", mm))
    payload: dict[str, Any] = store.save_queued.await_args.args[0].payload
    assert payload["test_label"]["dpi"] == 360
    assert "drawn_dpi" not in payload["options"]  # 1.7.x reads ``options`` strictly
    return payload


async def _sent(printer: _Recorder) -> dict[str, Any]:
    for _ in range(500):
        if printer.options:
            return printer.options[-1]
        await asyncio.sleep(0.01)
    raise AssertionError("nothing printed")


async def test_a_recovered_test_label_keeps_its_drawn_dpi() -> None:
    printer = _Recorder()
    store = MemoryJobStore()
    await store.save_queued(
        DbJob(id=uuid4(), printer_id=_PRINTER, payload=await _test_label_payload())
    )
    queue = PrintQueue([printer], store=store, engine=LayoutEngine())  # type: ignore[list-item]
    await queue.start()  # recovery rebuilds the job from its row
    try:
        assert (await _sent(printer))["drawn_dpi"] == 360
    finally:
        await queue.stop()


async def test_a_retried_test_label_keeps_its_drawn_dpi() -> None:
    printer = _Recorder()
    store = MemoryJobStore()
    queue = PrintQueue([printer], store=store, engine=LayoutEngine())  # type: ignore[list-item]
    await queue.start()
    try:
        row = DbJob(id=uuid4(), printer_id=_PRINTER, payload=await _test_label_payload())
        await store.save_queued(row)
        await queue.enqueue_persisted(row)  # the retry route's hand-off
        assert (await _sent(printer))["drawn_dpi"] == 360
    finally:
        await queue.stop()
