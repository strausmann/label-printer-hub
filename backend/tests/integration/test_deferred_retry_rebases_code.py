# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Release audit of 1.8.0, run 1, R1-3 (the deferred path): the retry of a deferred label.

A deferred job (a Grocy label that ended before its render) is accepted again from its stored
``label_data``. Like every retry it prints the code a first print would print now: a code stored
under the internal base moves onto the web address set since (``rebased_job_payload``).
"""

from __future__ import annotations

from uuid import UUID

import pytest
from app.models.job import Job as DbJob
from app.printer_backends.exceptions import PrinterOfflineError
from sqlalchemy.orm.attributes import flag_modified

from tests.integration.test_grocy_label_webhook import (
    PRINT_KEY,
    Hub,
    _ends,
    _post,
    hub,
)

pytestmark = pytest.mark.asyncio
__all__ = ["hub"]

_BASE = "http://grocy.internal.example.invalid:9283"
_WEB = "https://pantry.example.invalid"


async def test_a_deferred_retry_prints_the_web_address_set_after_the_first_try(hub: Hub) -> None:
    import app.db.engine as eng

    original = hub.backend.preflight_check
    hub.slow_preflight(0.0, error=PrinterOfflineError("offline"))
    settings = {"integrations.grocy.url": _BASE, "integrations.grocy.web_url": _WEB}
    async with hub.running(settings) as (client, _app):
        r = await _post(client)
        assert r.status_code == 202, r.text
        failed_id = r.json()["job_id"]
        await _ends(failed_id, "failed")
        async with eng.async_session() as s:  # the label was stored under the internal base
            row = await s.get(DbJob, UUID(failed_id))
            assert row is not None
            payload = dict(row.payload)
            payload["label_data"] = {
                **payload["label_data"],
                "qr_payload": f"{_BASE}/product/12",
            }
            row.payload = payload
            flag_modified(row, "payload")
            await s.commit()
        hub.backend.preflight_check = original  # type: ignore[method-assign]
        retry = await client.post(
            f"/api/v1/jobs/{failed_id}/retry", headers={"X-Label-Hub-Key": PRINT_KEY}
        )
        assert retry.status_code == 201, retry.text
        done = await _ends(retry.json()["id"], "done")
    assert done.payload["label_data"]["qr_payload"] == f"{_WEB}/product/12"
