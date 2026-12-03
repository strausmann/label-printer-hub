# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A stored spool label job re-renders upright, turned for an ``across`` batch (#346, #493)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from app.models.job import Job as DbJob
from app.printer_backends.mock_backend import MockPrinterBackend
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation
from app.services.job_store import MemoryJobStore
from app.services.layout_engine import LayoutEngine
from app.services.print_queue import PrintQueue
from PIL import Image

from tests.helpers.spool_label import SAMPLE_URL, spool

_PRINTER = UUID("cccccccc-0000-0000-0000-000000000346")


class _QueuePrinter:
    def __init__(self, backend: MockPrinterBackend) -> None:
        self.id = _PRINTER
        self.backend = backend

    async def print_image(self, image: Image.Image, *, tape_mm: int, **options: Any) -> None:
        raw = options.get("orientation")
        await self.backend.print_image(
            image,
            SimpleNamespace(width_mm=tape_mm),  # type: ignore[arg-type]
            orientation=LabelOrientation(str(raw)) if raw else None,
        )

    async def print_images(
        self, images: list[Image.Image], *, tape_mm: int, **options: Any
    ) -> None:
        for image in images:
            await self.print_image(image, tape_mm=tape_mm, **options)


def _payload(
    orientation: str, tape_mm: int = 62, content_type: str = "spool_swatch"
) -> dict[str, Any]:
    label = LabelData(source_app="spoolman", qr_payload=SAMPLE_URL, swatch=spool())
    return {
        "label_data": label.model_dump(),
        "content_type": content_type,
        "rendered_tape_mm": tape_mm,
        "tape_mm": tape_mm,
        "options": {"copies": 1, "auto_cut": True, "orientation": orientation},
    }


def _native(
    tape_mm: int = 62, content_type: ContentType = ContentType.SPOOL_CLASSIC
) -> Image.Image:
    data = LabelData(source_app="spoolman", qr_payload=SAMPLE_URL, swatch=spool())
    return LayoutEngine().render(tape_mm, content_type, data)


async def _printed(backend: MockPrinterBackend) -> None:
    for _ in range(500):
        if backend.printed_images:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("nothing printed")


async def _queue_with_row(
    orientation: str, content_type: str = "spool_swatch", tape_mm: int = 62
) -> tuple[PrintQueue, MockPrinterBackend, DbJob]:
    backend = MockPrinterBackend(loaded_tape_mm=tape_mm)
    store = MemoryJobStore()
    row = DbJob(
        id=uuid4(), printer_id=_PRINTER, payload=_payload(orientation, tape_mm, content_type)
    )
    await store.save_queued(row)
    queue = PrintQueue([_QueuePrinter(backend)], store=store, engine=LayoutEngine())  # type: ignore[list-item]
    return queue, backend, row


async def test_queue_rerender_of_spool_swatch_equals_classic() -> None:
    """A stored ``spool_swatch`` job (along and across batch) re-renders byte-equal to Classic."""
    for orientation in ("along", "across"):
        classic = await _rerender(orientation, "spool_classic")
        old = await _rerender(orientation, "spool_swatch")
        assert old.tobytes() == classic.tobytes()


async def _rerender(orientation: str, content_type: str) -> Image.Image:
    queue, _, _ = await _queue_with_row(orientation, content_type)
    return queue._rerender_from_db_payload(_payload(orientation, 62, content_type))


async def test_recovered_along_batch_spool_label_is_handed_as_drawn() -> None:
    queue, backend, _ = await _queue_with_row("along")
    await queue.start()  # recovery re-renders the stored row
    try:
        await _printed(backend)
        assert backend.printed_orientations[-1] is LabelOrientation.ALONG
        assert backend.printed_images[-1].tobytes() == _native().tobytes()
    finally:
        await queue.stop()


async def test_retry_of_an_along_batch_spool_label() -> None:
    backend = MockPrinterBackend(loaded_tape_mm=62)
    store = MemoryJobStore()
    queue = PrintQueue([_QueuePrinter(backend)], store=store, engine=LayoutEngine())  # type: ignore[list-item]
    await queue.start()
    try:
        row = DbJob(id=uuid4(), printer_id=_PRINTER, payload=_payload("along"))
        await store.save_queued(row)
        await queue.enqueue_persisted(row)
        await _printed(backend)
        assert backend.printed_orientations[-1] is LabelOrientation.ALONG
        assert backend.printed_images[-1].tobytes() == _native().tobytes()
    finally:
        await queue.stop()


async def test_recovered_across_batch_spool_label_is_turned() -> None:
    """The backend turns nothing in an across batch: the queue turns the image as it would."""
    queue, backend, _ = await _queue_with_row("across", "spool_classic")
    await queue.start()
    try:
        await _printed(backend)
        assert backend.printed_orientations[-1] is LabelOrientation.ACROSS
        printed = backend.printed_images[-1]
        assert printed.tobytes() == _native().transpose(Image.Transpose.ROTATE_270).tobytes()
    finally:
        await queue.stop()


async def test_recovered_tower_on_62mm_is_handed_as_drawn() -> None:
    queue, backend, _ = await _queue_with_row("along", "spool_tower")
    await queue.start()
    try:
        await _printed(backend)
        native = _native(62, ContentType.SPOOL_TOWER)
        assert backend.printed_images[-1].tobytes() == native.tobytes()
    finally:
        await queue.stop()


async def test_recovered_along_spool_label_on_38mm_is_handed_as_rendered() -> None:
    queue, backend, _ = await _queue_with_row("along", tape_mm=38)
    await queue.start()
    try:
        await _printed(backend)
        assert backend.printed_orientations[-1] is LabelOrientation.ALONG
        assert backend.printed_images[-1].tobytes() == _native(38).tobytes()
    finally:
        await queue.stop()
