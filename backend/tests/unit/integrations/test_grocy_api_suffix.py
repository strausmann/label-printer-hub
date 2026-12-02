# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A Grocy address copied with ``/api`` still works (newcomer walkthrough, 1.8.0-rc.1).

Grocy's own API page shows ``https://grocy.example.invalid/api``. The hub appends ``/api/...``
itself, so that address became ``/api/api/...`` and the connection test failed. A trailing
``/api`` segment is now dropped for Grocy, in the lookups and in the connection test.
"""

from __future__ import annotations

import httpx
import pytest
import respx
from app.integrations.grocy.plugin import GrocyPlugin
from app.settings_store.probes import probe_integration

from tests.unit.integrations._bound import bound


@pytest.fixture(autouse=True)
def _stub_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_GROCY_URL", "https://grocy.example.invalid/api/")
    monkeypatch.setenv("LABELYARD_GROCY_API_KEY", "grocy-key")
    monkeypatch.setenv("LABELYARD_GROCY_TIMEOUT", "5.0")
    from app.config import get_settings

    get_settings.cache_clear()


@pytest.mark.asyncio
@respx.mock
async def test_lookup_drops_a_trailing_api_segment() -> None:
    route = respx.get("https://grocy.example.invalid/api/objects/products/42").mock(
        return_value=httpx.Response(200, json={"id": 42, "name": "Milk"})
    )
    data = await bound(GrocyPlugin).lookup("42")
    assert route.called
    assert data.qr_payload == "https://grocy.example.invalid/product/42"


@pytest.mark.asyncio
@respx.mock
async def test_connection_test_drops_a_trailing_api_segment() -> None:
    route = respx.get("https://grocy.example.invalid/api/system/info").mock(
        return_value=httpx.Response(200, json={})
    )
    ok, status, _ = await probe_integration(
        "grocy", url="https://grocy.example.invalid/api", secret="grocy-key", timeout=5
    )
    assert route.called
    assert (ok, status) == (True, 200)


def test_item_link_is_rebased_when_the_address_carries_api() -> None:
    """The lookup builds item URLs on the base without ``/api``; the web link must match it."""
    from app.integrations.links import web_link_for

    class _Settings:
        def get(self, key: str) -> str:
            return {
                "integrations.grocy.url": "https://grocy.example.invalid/api",
                "integrations.grocy.web_url": "https://grocy.public.example.invalid",
            }.get(key, "")

    link = web_link_for("grocy", "https://grocy.example.invalid/product/42", _Settings())
    assert link == "https://grocy.public.example.invalid/product/42"
