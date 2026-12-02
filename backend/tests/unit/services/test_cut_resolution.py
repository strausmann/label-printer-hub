# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The cut between labels (D39, ADR 0035): one resolver, used by every tape route.

Precedence: the request's explicit value, else the printer's "Half cut by default", else a full
cut; never a half cut on a backend without a half cutter; a single label is cut fully unless
the request asks otherwise; a stored job keeps the cut resolved at submit time.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from app.printer_backends.snmp_helper import PreflightStatus
from app.schemas.content_type import ContentType
from app.schemas.print_request import PrintOptions, PrintRequest, RawLabelData
from app.services.cut_resolution import backend_half_cut_supported, resolve_half_cut
from app.services.layout_engine import LayoutEngine
from app.services.print_queue import queued_options
from app.services.print_service import PrintService

_PRINTER_ID = UUID("bbbbbbbb-0000-0000-0000-000000000002")


@pytest.mark.parametrize(
    ("requested", "default", "supports", "labels", "expected"),
    [
        # no explicit value: the printer's default decides, between labels only
        (None, False, True, 5, False),
        (None, True, True, 5, True),
        (None, True, True, 2, True),
        (None, True, True, 1, False),  # a lone label is cut off, not left on the roll
        # an explicit value wins over the default, both ways
        (True, False, True, 5, True),
        (False, True, True, 5, False),
        (True, False, True, 1, True),  # taken as asked
        # no half cutter: never, whatever the request or the default says
        (None, True, False, 5, False),
        (True, True, False, 5, False),
        (True, False, False, 1, False),
    ],
)
def test_resolve_half_cut(
    requested: bool | None, default: bool, supports: bool, labels: int, expected: bool
) -> None:
    got = resolve_half_cut(
        requested, printer_default=default, backend_supports=supports, labels=labels
    )
    assert got is expected


@pytest.mark.parametrize(
    ("backend", "expected"),
    [
        (type("Pt", (), {"half_cut_supported": True})(), True),
        (type("Ql", (), {"half_cut_supported": False})(), False),
        (object(), False),  # a backend that says nothing has no half cutter
    ],
)
def test_backend_half_cut_supported(backend: Any, expected: bool) -> None:
    assert backend_half_cut_supported(backend) is expected


def _service(*, default: bool, supports: bool = True) -> tuple[PrintService, MagicMock, MagicMock]:
    backend = AsyncMock()
    backend.half_cut_supported = supports
    backend.preflight_check = AsyncMock(
        return_value=PreflightStatus(hr_printer_status="idle", loaded_tape_mm=12, error_flags=[])
    )
    queue = MagicMock()
    queue.submit_with_id = AsyncMock()
    store = MagicMock()
    store.save_queued = AsyncMock()
    svc = PrintService(
        printer_id=_PRINTER_ID,
        backend=backend,
        queue=queue,
        store=store,
        engine=LayoutEngine(),
        half_cut_default=default,
    )
    return svc, queue, store


def _request(half_cut: bool | None = None) -> PrintRequest:
    return PrintRequest(
        content_type=ContentType.QR_TWO_LINES,
        data=RawLabelData(primary_id="K02", title="Workshop", qr_payload="https://example.com/x"),
        options=PrintOptions(half_cut=half_cut),
    )


def test_half_cut_is_unset_by_default() -> None:
    """``None`` is "the caller did not say"; ``False`` would be a decision."""
    assert PrintOptions().half_cut is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("default", "supports", "requested", "expected"),
    [
        (True, True, None, False),  # one label: nothing to cut between
        (False, True, None, False),
        (False, True, True, True),  # explicit wins
        (True, True, False, False),
        (True, False, True, False),  # no half cutter
    ],
)
async def test_single_print_resolves_the_cut(
    default: bool, supports: bool, requested: bool | None, expected: bool
) -> None:
    svc, queue, store = _service(default=default, supports=supports)
    await svc.submit_print_job(_request(requested))
    assert queue.submit_with_id.await_args.kwargs["half_cut"] is expected
    # the job stores the resolved value, never ``None``
    assert store.save_queued.await_args.args[0].payload["options"]["half_cut"] is expected


@pytest.mark.asyncio
async def test_a_stored_job_is_not_decided_again_from_the_current_setting() -> None:
    """A retry, a reprint and a recovery replay ``queued_options(payload)``: the stored cut."""
    svc, _queue, store = _service(default=False)
    await svc.submit_print_job(_request(True))  # explicit half cut, stored as true
    payload = store.save_queued.await_args.args[0].payload
    svc.set_half_cut_default(False)
    assert queued_options(payload)["half_cut"] is True
    # the other way round: a job stored with a full cut keeps it when the setting is turned on
    svc2, _q2, store2 = _service(default=False)
    await svc2.submit_print_job(_request())
    stored = store2.save_queued.await_args.args[0].payload
    svc2.set_half_cut_default(True)
    assert queued_options(stored)["half_cut"] is False


@pytest.mark.asyncio
async def test_an_admin_edit_of_the_default_applies_to_the_next_job() -> None:
    svc, queue, _store = _service(default=False)
    svc.set_half_cut_default(True)
    await svc.submit_print_job(_request(None))
    # still one label: the default cuts between labels
    assert queue.submit_with_id.await_args.kwargs["half_cut"] is False


@pytest.mark.asyncio
async def test_the_test_label_is_cut_fully() -> None:
    svc, queue, _store = _service(default=True)
    from app.services.test_label import TapeTestText
    from app.services.test_label import test_label_band as band_of

    await svc.submit_test_label(
        lambda w: TapeTestText(
            printer="Workshop",
            width_mm=w,
            printed_at="2026-11-17 14:03",
            version="1.8.0",
            qr_payload="https://hub.example.invalid/printers/x",
        ),
        lambda w: band_of("ptouch", "PT-E550W", w),
    )
    assert queue.submit_with_id.await_args.kwargs["half_cut"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("supports", [True, False])
async def test_a_deferred_label_stores_a_resolved_cut(supports: bool) -> None:
    """The Grocy label (and its retry) decides at completion, and stores a bool, never ``None``."""
    svc, queue, store = _service(default=True, supports=supports)
    store.set_queued_payload = AsyncMock(return_value=True)
    await svc.accept_deferred_job(
        RawLabelData(title="Oat milk", primary_id="1", qr_payload="grcy:p:1"),
        content_type=ContentType.QR_TWO_LINES,
        source_app="grocy",
        api_key_id=None,
        source_ip=None,
    )
    for task in list(svc._deferred):
        await task
    assert queue.submit_with_id.await_args.kwargs["half_cut"] is False  # one label
    assert store.set_queued_payload.await_args.args[1]["options"]["half_cut"] is False
