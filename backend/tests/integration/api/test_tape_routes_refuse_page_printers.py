# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every tape route answers 409 ``media_kind_mismatch`` for a page printer (IPP).

A page printer prints sheets, never tape labels. ``POST /api/v1/print/{printer}/batch`` always
said so; the other routes that hand a tape label to a printer say it too, whichever way they
reach it: the default printer of ``POST /api/v1/print``, a batch's run (``continue`` and
``reprint``) and the retry of a tape job whose printer was re-wired to a page printer. The rig has
one IPP printer and no tape printer, so a route that reached the printer would not fail with 409.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from app.models.job import Job, JobState
from app.models.print_batch import PrintBatch

from tests.integration.api.test_page_job_retry import _key_id
from tests.integration.api.test_sheet_print_api import Rig, running
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio

_LABEL = {"title": "T", "primary_id": "ID-1", "qr_payload": "https://e.invalid"}


def _mismatch(resp: httpx.Response) -> None:
    assert resp.status_code == 409, resp.text
    body = resp.json()
    error = body.get("detail", body)
    assert error["error_code"] == "media_kind_mismatch", body


class _MustNotPrint:
    """Stands in for the tape service: a route that reaches it has not refused the page printer."""

    async def submit_print_job(self, *_a: Any, **_k: Any) -> UUID:
        raise AssertionError("a tape label reached the print service of a page printer")


async def _jobs() -> int:
    from sqlalchemy import func, select

    async with _factory()() as s:
        return int((await s.execute(select(func.count()).select_from(Job))).scalar_one())


async def test_the_batch_route_refuses_a_page_printer() -> None:
    async with running() as rig:
        resp = await rig.client.post(
            f"/api/v1/print/{rig.printer}/batch",
            json={"items": [{"content_type": "qr_two_lines", "data": _LABEL}]},
            headers=rig.key,
        )

        _mismatch(resp)


async def test_the_single_print_route_refuses_a_default_printer_that_is_a_page_printer() -> None:
    async with running() as rig:
        rig.app.state.printer_id = rig.printer_id  # a default that is no tape printer
        rig.app.state.print_service = _MustNotPrint()
        before = await _jobs()

        resp = await rig.client.post(
            "/api/v1/print",
            json={"content_type": "qr_two_lines", "data": _LABEL},
            headers=rig.key,
        )

        _mismatch(resp)
        assert await _jobs() == before


async def _held_batch(rig: Rig) -> str:
    batch_id = uuid4()
    async with _factory()() as s:
        s.add(
            PrintBatch(
                id=batch_id,
                printer_id=rig.printer_id,
                job_ids=[],
                created_by=str(await _key_id(rig)),
            )
        )
        await s.commit()
    return str(batch_id)


async def test_continue_refuses_a_batch_of_a_page_printer() -> None:
    async with running() as rig:
        batch_id = await _held_batch(rig)

        _mismatch(await rig.client.post(f"/api/v1/batches/{batch_id}/continue", headers=rig.key))


async def test_reprint_refuses_a_batch_of_a_page_printer() -> None:
    async with running() as rig:
        batch_id = await _held_batch(rig)

        resp = await rig.client.post(
            f"/api/v1/batches/{batch_id}/reprint", json={"from_label": 1}, headers=rig.key
        )

        _mismatch(resp)


async def test_retry_refuses_a_finished_tape_job_of_a_page_printer() -> None:
    async with running() as rig:
        async with _factory()() as s:
            row = Job(
                printer_id=rig.printer_id,
                api_key_id=await _key_id(rig),
                payload={"content_type": "qr_two_lines", "label_data": {}, "rendered_tape_mm": 24},
                state=JobState.FAILED.value,
            )
            s.add(row)
            await s.commit()
            job_id = row.id

        _mismatch(await rig.client.post(f"/api/v1/jobs/{job_id}/retry", headers=rig.key))


async def test_retry_refuses_a_tape_job_that_ended_before_its_render_on_a_page_printer() -> None:
    async with running() as rig:
        async with _factory()() as s:
            row = Job(
                printer_id=rig.printer_id,
                api_key_id=await _key_id(rig),
                payload={
                    "deferred": True,
                    "content_type": "qr_two_lines",
                    "label_data": {"source_app": "grocy", **_LABEL},
                },
                state=JobState.FAILED.value,
            )
            s.add(row)
            await s.commit()
            job_id = row.id
        before = await _jobs()

        resp = await rig.client.post(f"/api/v1/jobs/{job_id}/retry", headers=rig.key)

        _mismatch(resp)
        assert await _jobs() == before
