# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A looked-up spool without spool data prints as ``spool_basic`` (#503).

The print path of a cart line looks the spool up on the server, as the lookup route does, and
draws the chosen layout from that data. Only when Spoolman gives no spool data for the spool (no
filament, an unusable id) is the label drawn as ``spool_basic`` (QR code, ``#<id>`` and the name),
and the job says so under ``content_type_fallback``. Data a client sends itself is never replaced.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from app.printer_backends.exceptions import ContentTypeDataMismatchError
from app.printer_backends.mock_backend import MockPrinterBackend
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.schemas.print_request import PrintLookupRequest, PrintOptions, PrintRequest, RawLabelData
from app.services.job_store import MemoryJobStore
from app.services.layout_engine import LayoutEngine
from app.services.lookup_service import AppLookupService
from app.services.print_queue import PrintQueue
from app.services.print_service import PrintService, content_type_for_data

from tests.helpers.spool_label import SAMPLE_URL, spool
from tests.unit.services.test_print_service_layout import _PRINTER_ID, _printed, _QueuePrinter

BASIC = ContentType.SPOOL_BASIC
WITHOUT = LabelData(
    source_app="spoolman", title="PETG Orange", primary_id="#12", qr_payload=SAMPLE_URL
)
WITH = WITHOUT.model_copy(update={"swatch": spool(spool_id=12)})
NEEDS_DATA = [
    ContentType.SPOOL_CLASSIC,
    ContentType.SPOOL_TOWER,
    ContentType.SPOOL_SWATCH,
    ContentType.SPOOL_LINE,
    ContentType.SPOOL_TWO_LINES,
]


async def _live(found: LabelData, tape_mm: int = 62):  # type: ignore[no-untyped-def]
    backend = MockPrinterBackend(loaded_tape_mm=tape_mm)
    store = MemoryJobStore()
    queue = PrintQueue([_QueuePrinter(backend)], store=store, engine=LayoutEngine())  # type: ignore[list-item]
    await queue.start()
    lookups = AsyncMock(spec=AppLookupService)
    lookups.lookup = AsyncMock(return_value=found)
    svc = PrintService(
        printer_id=_PRINTER_ID,
        backend=backend,
        queue=queue,
        store=store,
        engine=LayoutEngine(),
        lookup_service=lookups,
    )
    return svc, backend, store, queue


def _request(content_type: ContentType) -> PrintRequest:
    return PrintRequest(
        content_type=content_type,
        lookup=PrintLookupRequest(app="spoolman", identifier="12"),
        options=PrintOptions(),
    )


@pytest.mark.parametrize("content_type", NEEDS_DATA)
def test_the_helper_falls_back_only_for_a_lookup_without_spool_data(
    content_type: ContentType,
) -> None:
    drawn, note = content_type_for_data(content_type, WITHOUT, from_lookup=True)
    assert drawn is BASIC
    assert note == {"requested": str(content_type), "reason": "no_spool_data"}
    assert content_type_for_data(content_type, WITH, from_lookup=True) == (content_type, None)
    assert content_type_for_data(content_type, WITHOUT, from_lookup=False) == (content_type, None)


def test_a_general_layout_is_never_replaced() -> None:
    for content_type in (ContentType.QR_TWO_LINES, BASIC):
        assert content_type_for_data(content_type, WITHOUT, from_lookup=True) == (
            content_type,
            None,
        )


@pytest.mark.parametrize("content_type", [ContentType.SPOOL_CLASSIC, ContentType.SPOOL_SWATCH])
async def test_a_cart_line_without_spool_data_prints_as_spool_basic_and_says_so(
    content_type: ContentType,
) -> None:
    svc, backend, store, queue = await _live(WITHOUT)
    try:
        ids = await svc.submit_batch_job([_request(content_type)], half_cut=False)
        await _printed(backend, 1)
        row = await store.get(ids[0])  # type: ignore[attr-defined]
        assert row.payload["content_type"] == "spool_basic"
        assert row.payload["content_type_fallback"] == {
            "requested": str(content_type),
            "reason": "no_spool_data",
        }
        expected = LayoutEngine().render(62, BASIC, WITHOUT)
        # the batch of a Swatch line is ``across``: the upright label is turned for it
        assert sorted(backend.printed_images[0].size) == sorted(expected.size)  # type: ignore[attr-defined]
    finally:
        await queue.stop()


async def test_a_cart_line_with_spool_data_keeps_its_layout_and_has_no_note() -> None:
    svc, backend, store, queue = await _live(WITH)
    try:
        ids = await svc.submit_batch_job([_request(ContentType.SPOOL_CLASSIC)], half_cut=False)
        await _printed(backend, 1)
        row = await store.get(ids[0])  # type: ignore[attr-defined]
        assert row.payload["content_type"] == "spool_classic"
        assert "content_type_fallback" not in row.payload
    finally:
        await queue.stop()


async def test_a_single_print_of_a_spool_without_data_falls_back_too() -> None:
    svc, backend, store, queue = await _live(WITHOUT, tape_mm=24)
    try:
        job_id = await svc.submit_print_job(_request(ContentType.SPOOL_CLASSIC))
        await _printed(backend, 1)
        row = await store.get(job_id)  # type: ignore[attr-defined]
        assert row.payload["content_type"] == "spool_basic"
        assert row.payload["content_type_fallback"]["reason"] == "no_spool_data"
    finally:
        await queue.stop()


async def test_a_stored_fallback_job_rerenders_as_spool_basic() -> None:
    svc, _, store, queue = await _live(WITHOUT)
    try:
        ids = await svc.submit_batch_job([_request(ContentType.SPOOL_CLASSIC)], half_cut=False)
        row = await store.get(ids[0])  # type: ignore[attr-defined]
        again = queue._rerender_from_db_payload(row.payload)
        assert again.size == LayoutEngine().render(62, BASIC, WITHOUT).size
    finally:
        await queue.stop()


async def test_data_the_client_sends_is_never_replaced() -> None:
    """A raw request for Classic without ``swatch`` stays the 422 of a client error."""
    svc, _, _, queue = await _live(WITHOUT)
    try:
        request = PrintRequest(
            content_type=ContentType.SPOOL_CLASSIC,
            data=RawLabelData(qr_payload=SAMPLE_URL),
            options=PrintOptions(),
        )
        with pytest.raises(ContentTypeDataMismatchError):
            await svc.submit_batch_job([request], half_cut=False)
    finally:
        await queue.stop()


@pytest.mark.parametrize("tape_mm", [29, 62, 102])
async def test_a_single_swatch_print_without_spool_data_is_the_along_image_of_spool_basic(
    tape_mm: int,
) -> None:
    """Swatch is ``across`` on 29, 54, 62 and 102 mm; spool_basic is ``along``. The job takes the
    direction of what is drawn, so the backend turns the right image (#503)."""
    from app.schemas.label_layout import LabelOrientation

    svc, backend, store, queue = await _live(WITHOUT, tape_mm=tape_mm)
    try:
        job_id = await svc.submit_print_job(_request(ContentType.SPOOL_SWATCH))
        await _printed(backend, 1)
        row = await store.get(job_id)  # type: ignore[attr-defined]
        expected = LayoutEngine().render(tape_mm, BASIC, WITHOUT)
        assert backend.printed_orientations[-1] is LabelOrientation.ALONG  # type: ignore[attr-defined]
        assert row.payload["options"]["orientation"] == "along"
        assert row.payload["content_type"] == "spool_basic"
        assert backend.printed_images[0].tobytes() == expected.tobytes()  # type: ignore[attr-defined]
        # a retry or a restart draws the same image
        assert queue._rerender_from_db_payload(row.payload).tobytes() == expected.tobytes()
    finally:
        await queue.stop()


@pytest.mark.parametrize("tape_mm", [29, 62, 102])
async def test_a_batch_swatch_line_without_spool_data_rerenders_as_it_printed(
    tape_mm: int,
) -> None:
    svc, backend, store, queue = await _live(WITHOUT, tape_mm=tape_mm)
    try:
        ids = await svc.submit_batch_job([_request(ContentType.SPOOL_SWATCH)], half_cut=False)
        await _printed(backend, 1)
        row = await store.get(ids[0])  # type: ignore[attr-defined]
        again = queue._rerender_from_db_payload(row.payload)
        assert again.tobytes() == backend.printed_images[0].tobytes()  # type: ignore[attr-defined]
    finally:
        await queue.stop()
