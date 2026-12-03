# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""GET /api/v1/lookup/{app}: list and search an integration's items (#242, #383).

The service is patched; its own tests cover dispatch and error mapping. All keys are fake.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import app.models  # noqa: F401
import pytest
from app.integrations.base import SearchHits
from app.schemas.lookup import LookupHit
from app.services.errors import IntegrationNotConfiguredError
from app.services.lookup_service import LookupFailedError, SearchUnsupportedError

from tests.integration.api.test_lookup_auth import _insert_key

pytestmark = pytest.mark.asyncio

SEARCH = "app.api.routes.lookup._lookup_service.search"
_HITS = SearchHits(
    hits=(
        LookupHit(
            id="12",
            name="Bambu Lab PLA Basic Red",
            detail="PLA",
            location="Shelf A",
            remaining_g=851,
            colors=["FF0000"],
        ),
    ),
    total=31,
)


async def _get(client, path: str, key: str | None = None):
    headers = {"X-Label-Hub-Key": key} if key else {}
    return await client.get(path, headers=headers)


async def test_listing_needs_credentials(api_client_with_seed) -> None:
    with patch(SEARCH, new=AsyncMock(return_value=_HITS)) as svc:
        resp = await _get(api_client_with_seed, "/api/v1/lookup/spoolman")
    assert resp.status_code == 401
    svc.assert_not_called()


async def test_a_page_of_hits_with_defaults(api_client_with_seed) -> None:
    key = await _insert_key(["read"])
    with patch(SEARCH, new=AsyncMock(return_value=_HITS)) as svc:
        resp = await _get(api_client_with_seed, "/api/v1/lookup/spoolman", key)
    assert resp.status_code == 200, resp.text
    svc.assert_awaited_once_with("spoolman", "", offset=0, limit=50)
    assert resp.json() == {
        "app": "spoolman",
        "items": [
            {
                "id": "12",
                "name": "Bambu Lab PLA Basic Red",
                "detail": "PLA",
                "location": "Shelf A",
                "remaining_g": 851,
                "colors": ["FF0000"],
            }
        ],
        "page": 1,
        "page_size": 50,
        "total": 31,
        "truncated": False,
    }


async def test_query_and_page_become_the_slice(api_client_with_seed) -> None:
    key = await _insert_key(["read"])
    with patch(SEARCH, new=AsyncMock(return_value=_HITS)) as svc:
        resp = await _get(
            api_client_with_seed, "/api/v1/lookup/spoolman?q=bambu%20red&page=3&page_size=10", key
        )
    assert resp.status_code == 200, resp.text
    svc.assert_awaited_once_with("spoolman", "bambu red", offset=20, limit=10)
    assert (resp.json()["page"], resp.json()["page_size"]) == (3, 10)


@pytest.mark.parametrize(
    "query",
    ["page=0", "page_size=0", "page_size=101", "page=10001", f"q={'x' * 201}"],
)
async def test_out_of_bounds_parameters_are_422(api_client_with_seed, query: str) -> None:
    key = await _insert_key(["read"])
    with patch(SEARCH, new=AsyncMock(return_value=_HITS)) as svc:
        resp = await _get(api_client_with_seed, f"/api/v1/lookup/spoolman?{query}", key)
    assert resp.status_code == 422
    svc.assert_not_called()


async def test_an_unknown_app_is_422(api_client_with_seed) -> None:
    key = await _insert_key(["read"])
    resp = await _get(api_client_with_seed, "/api/v1/lookup/kept", key)
    assert resp.status_code == 422


async def test_an_app_without_search_is_404_with_a_stable_code(api_client_with_seed) -> None:
    key = await _insert_key(["read"])
    with patch(SEARCH, new=AsyncMock(side_effect=SearchUnsupportedError("snipeit"))):
        resp = await _get(api_client_with_seed, "/api/v1/lookup/snipeit?q=dell", key)
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_code"] == "integration_search_unsupported"


async def test_a_failed_search_is_502_and_does_not_echo_the_query(api_client_with_seed) -> None:
    key = await _insert_key(["read"])
    failure = LookupFailedError("spoolman search failed: secret-query http://192.0.2.1")
    with patch(SEARCH, new=AsyncMock(side_effect=failure)):
        resp = await _get(api_client_with_seed, "/api/v1/lookup/spoolman?q=secret-query", key)
    assert resp.status_code == 502
    assert resp.json()["detail"]["error_code"] == "integration_lookup_failed"
    assert "secret-query" not in resp.text
    assert "192.0.2.1" not in resp.text


async def test_not_configured_is_503(api_client_with_seed) -> None:
    key = await _insert_key(["read"])
    with patch(SEARCH, new=AsyncMock(side_effect=IntegrationNotConfiguredError("Spoolman"))):
        resp = await _get(api_client_with_seed, "/api/v1/lookup/spoolman", key)
    assert resp.status_code == 503
