# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A sheet page job is printed again only by a key that may read its codes (ADR 0033).

``POST /api/v1/jobs/{id}/retry`` prints the stored cells as they are. When a cell's code names an
address the hub keeps from a key that is no admin (its read gives ``qr_payload: null``), only an
admin key may print it again: the cell panel offers it to admins alone, and the route enforces
the same. The cells the job holds are changed by hand in the stored payload to a Snipe-IT item
whose code is under no current address, which is what makes the code withheld.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx
import pytest
from app.models.job import Job
from sqlalchemy.orm.attributes import flag_modified

from tests.integration.api.test_page_job_retry import (
    _fail_cleanly,
    _job_count,
    _retry,
)
from tests.integration.api.test_sheet_print_api import Rig, _body, _err, _sheet, running
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio

_INTERNAL = "http://snipe.internal.invalid/hardware/7"


async def _withhold(job_id: str, *, in_id_cell: bool = False) -> None:
    """Make the first cell of the stored job a Snipe-IT label whose code is withheld."""
    async with _factory()() as s:
        row = await s.get(Job, UUID(job_id))
        assert row is not None
        payload = dict(row.payload)
        detail = payload["detail"]
        target = detail["id_cell"] if in_id_cell else detail["cells"][0]
        target["label_data"]["source_app"] = "snipeit"
        target["label_data"]["qr_payload"] = _INTERNAL
        row.payload = payload
        flag_modified(row, "payload")
        await s.commit()


async def _admin() -> dict[str, str]:
    return {"X-Label-Hub-Key": await _insert_key(["admin"])}


async def _failed_job(rig: Rig) -> str:
    code = await _sheet()
    job_id, _ = await _fail_cleanly(rig, _body(code, 2))
    return job_id


def _refused(resp: httpx.Response) -> None:
    assert resp.status_code == 403, resp.text
    err = _err(resp)
    assert err["error_code"] == "insufficient_scope"
    assert err["error_detail"] == {"reason": "qr_withheld"}
    assert _INTERNAL not in resp.text  # the refusal never repeats the address


async def test_a_print_key_cannot_print_a_withheld_code_again() -> None:
    async with running() as rig:
        job_id = await _failed_job(rig)
        await _withhold(job_id)
        jobs_before = await _job_count()

        resp = await _retry(rig, job_id)

        _refused(resp)
        assert await _job_count() == jobs_before  # nothing was queued, nothing reserved


async def test_an_admin_key_prints_a_withheld_code_again() -> None:
    async with running() as rig:
        job_id = await _failed_job(rig)
        await _withhold(job_id)

        resp = await _retry(rig, job_id, headers=await _admin())

        assert resp.status_code == 201, resp.text
        detail = (await rig.job_payload(resp.json()["id"]))["detail"]
        assert detail["cells"][0]["label_data"]["qr_payload"] == _INTERNAL  # printed as stored


async def test_a_page_without_a_withheld_code_is_retried_by_a_print_key() -> None:
    async with running() as rig:
        job_id = await _failed_job(rig)

        resp = await _retry(rig, job_id)

        assert resp.status_code == 201, resp.text


async def test_a_withheld_code_in_a_later_cell_counts_too() -> None:
    async with running() as rig:
        job_id = await _failed_job(rig)
        async with _factory()() as s:
            row = await s.get(Job, UUID(job_id))
            assert row is not None
            payload = dict(row.payload)
            last: dict[str, Any] = payload["detail"]["cells"][-1]["label_data"]
            last["source_app"] = "snipeit"
            last["qr_payload"] = _INTERNAL
            row.payload = payload
            flag_modified(row, "payload")
            await s.commit()

        _refused(await _retry(rig, job_id))
