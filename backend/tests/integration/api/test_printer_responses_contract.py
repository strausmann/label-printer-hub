# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Moving the model metadata into the drivers changes no printer response (#413).

The fixture was recorded on the code before Task 20b (``tests/fixtures/record_printer_responses.py``
says how); every response of it must come back byte for byte. The new
``GET /api/v1/printer-models`` is the only addition of the task.
"""

from __future__ import annotations

import os
from uuid import uuid4

import app.models  # noqa: F401
import bcrypt
import pytest
from app.models.api_key import ApiKey
from app.models.printer import Printer
from httpx import ASGITransport, AsyncClient

from tests.fixtures import record_printer_responses as contract

pytestmark = pytest.mark.asyncio


def _factory():
    import app.db.engine as _engine_module

    return _engine_module.async_session


async def _admin_headers() -> dict[str, str]:
    plaintext = f"lh_pat_{uuid4().hex}"
    hashed = bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode()
    async with _factory()() as s:
        s.add(
            ApiKey(
                name="contract-admin",
                key_hash=hashed,
                key_prefix=plaintext[:16],
                scopes=["admin"],
                allowed_printer_ids=[],
                enabled=True,
                rate_limit_per_minute=600,
            )
        )
        await s.commit()
    return {"X-Label-Hub-Key": plaintext}


async def _collect() -> dict[str, dict[str, object]]:
    import app.db.engine as _engine_module
    import app.db.session as _session_module
    from app.integrations import (  # type: ignore[attr-defined]
        IntegrationRegistry,
        _discover_plugins,
    )
    from app.main import create_app

    _session_module.async_session = _engine_module.async_session
    if not IntegrationRegistry.names():
        _discover_plugins()
    async with _factory()() as s:
        for row in contract.printer_rows():
            s.add(Printer(**row))
        await s.commit()
    headers = await _admin_headers()
    app = create_app()
    out: dict[str, dict[str, object]] = {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        for label, path in contract.requests():
            resp = await c.get(path, headers=headers)
            out[label] = {"status": resp.status_code, "body": resp.text}
    return out


async def test_printer_responses_byte_identical_to_the_fixture() -> None:
    responses = await _collect()
    if os.environ.get(contract.RECORD_ENV) == "1":
        contract.write(responses)
        pytest.skip(f"recorded {contract.FIXTURE.name}")
    expected = contract.read()
    assert list(responses) == list(expected)
    for label, got in responses.items():
        assert got == expected[label], label
