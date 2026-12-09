# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Release audit of 1.8.0, run 1, R1-3: a retry prints the code a first print would print now.

A job stored before an integration's ``web_url`` was set holds the internal QR code. Its retry
used to print it unchanged; ADR 0033 says the printed code follows the web address once it is
set. The retry of a tape job and of a sheet page rebases the stored code with the rule of the
redaction (``rebased_job_payload``); a code already in web form, a manual label and an
integration without a web address stay as stored.
"""

from __future__ import annotations

import asyncio
from uuid import UUID

import httpx
import pytest
from app.models.job import Job
from sqlalchemy.orm.attributes import flag_modified

from tests.helpers.web_url_hub import ITEM, PATH, SNIPE, WEB, Hub, h, hub
from tests.integration.api.test_page_job_retry import _fail_cleanly, _retry
from tests.integration.api.test_sheet_print_api import _body, _sheet, running
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio
__all__ = ["hub"]

_INTERNAL_CODE = SNIPE + PATH["snipeit"]
_WEB_CODE = WEB["snipeit"] + PATH["snipeit"]


async def _set_web_url(client: httpx.AsyncClient, admin: dict[str, str]) -> None:
    r = await client.put(
        "/api/v1/settings",
        json={"values": {"integrations.snipeit.web_url": WEB["snipeit"]}},
        headers=admin,
    )
    assert r.status_code == 200, r.text


async def _until_terminal(client: httpx.AsyncClient, job_id: str, admin: dict[str, str]) -> None:
    async with asyncio.timeout(15):
        while True:
            state = (await client.get(f"/api/v1/jobs/{job_id}", headers=admin)).json()["state"]
            if state in ("done", "failed"):
                return
            await asyncio.sleep(0.05)


async def test_a_tape_retry_prints_the_web_address_set_after_the_first_print(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        printed = await client.post(
            "/api/v1/print",
            json={
                "content_type": "qr_two_lines",
                "lookup": {"app": "snipeit", "identifier": ITEM["snipeit"]},
            },
            headers=h(keys.admin),
        )
        assert printed.status_code == 202, printed.text
        first = printed.json()["job_id"]
        await _until_terminal(client, first, h(keys.admin))
        stored = (await client.get(f"/api/v1/jobs/{first}", headers=h(keys.admin))).json()
        assert stored["payload"]["label_data"]["qr_payload"] == _INTERNAL_CODE  # no web address yet

        await _set_web_url(client, h(keys.admin))
        retried = await client.post(f"/api/v1/jobs/{first}/retry", headers=h(keys.admin))
        assert retried.status_code == 201, retried.text
        again = (
            await client.get(f"/api/v1/jobs/{retried.json()['id']}", headers=h(keys.admin))
        ).json()
        assert again["payload"]["label_data"]["qr_payload"] == _WEB_CODE
        # The first job is history: its stored code is not rewritten.
        after = (await client.get(f"/api/v1/jobs/{first}", headers=h(keys.admin))).json()
        assert after["payload"]["label_data"]["qr_payload"] == _INTERNAL_CODE


async def test_a_tape_retry_of_a_manual_label_keeps_its_code(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        printed = await client.post(
            "/api/v1/print",
            json={
                "content_type": "qr_two_lines",
                "data": {"title": "Shelf", "primary_id": "S-1", "qr_payload": _INTERNAL_CODE},
            },
            headers=h(keys.admin),
        )
        assert printed.status_code == 202, printed.text
        first = printed.json()["job_id"]
        await _until_terminal(client, first, h(keys.admin))
        await _set_web_url(client, h(keys.admin))
        retried = await client.post(f"/api/v1/jobs/{first}/retry", headers=h(keys.admin))
        assert retried.status_code == 201, retried.text
        again = (
            await client.get(f"/api/v1/jobs/{retried.json()['id']}", headers=h(keys.admin))
        ).json()
        assert again["payload"]["label_data"]["qr_payload"] == _INTERNAL_CODE


async def test_a_sheet_page_retry_prints_the_web_address_set_after_the_first_print() -> None:
    async with running() as rig:
        code = await _sheet()
        job_id, _ = await _fail_cleanly(rig, _body(code, 2))
        async with _factory()() as s:  # the first cell was a Snipe-IT item printed under the base
            row = await s.get(Job, UUID(job_id))
            assert row is not None
            payload = dict(row.payload)
            label = payload["detail"]["cells"][0]["label_data"]
            label["source_app"], label["qr_payload"] = "snipeit", _INTERNAL_CODE
            row.payload = payload
            flag_modified(row, "payload")
            await s.commit()
        admin = {"X-Label-Hub-Key": await _insert_key(["admin"])}
        r = await rig.client.put(
            "/api/v1/settings",
            json={
                "values": {
                    "integrations.snipeit.url": SNIPE,
                    "integrations.snipeit.web_url": WEB["snipeit"],
                }
            },
            headers=admin,
        )
        assert r.status_code == 200, r.text

        resp = await _retry(rig, job_id, headers=admin)

        assert resp.status_code == 201, resp.text
        detail = (await rig.job_payload(resp.json()["id"]))["detail"]
        assert detail["cells"][0]["label_data"]["qr_payload"] == _WEB_CODE
        # The other cells are not a looked-up item and stay as they were.
        others = [c["label_data"]["qr_payload"] for c in detail["cells"][1:]]
        assert _WEB_CODE not in others
