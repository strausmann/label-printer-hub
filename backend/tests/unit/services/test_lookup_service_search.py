# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""AppLookupService.search: dispatch, unsupported plugins, error mapping and text caps (#242)."""

from __future__ import annotations

import asyncio
from collections.abc import Generator

import pytest
from app.integrations.base import SearchHits
from app.integrations.registry import IntegrationRegistry
from app.schemas.label_data import LabelData
from app.schemas.lookup import LookupHit
from app.schemas.print_request import RAW_TEXT_MAX
from app.services import lookup_service
from app.services.errors import IntegrationNotConfiguredError
from app.services.lookup_service import (
    AppLookupService,
    LookupFailedError,
    SearchUnsupportedError,
    UnknownAppError,
)


class _LookupOnly:
    name = "snipeit"
    display_name = "Snipe-IT"

    async def lookup(self, identifier: str) -> LabelData:
        raise AssertionError("not called")


class _Searchable:
    name = "spoolman"
    display_name = "Spoolman"

    def __init__(self, hits: SearchHits | None = None, error: Exception | None = None) -> None:
        self.hits = hits or SearchHits(hits=(LookupHit(id="7", name="PLA"),), total=1)
        self.error = error
        self.calls: list[tuple[str, int, int]] = []

    async def lookup(self, identifier: str) -> LabelData:
        raise AssertionError("not called")

    async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
        self.calls.append((query, offset, limit))
        if self.error:
            raise self.error
        return self.hits


@pytest.fixture(autouse=True)
def _registry() -> Generator[None, None, None]:
    IntegrationRegistry._plugins.clear()
    IntegrationRegistry.register(_LookupOnly())  # type: ignore[arg-type]
    yield
    IntegrationRegistry._plugins.clear()


def _use(plugin: _Searchable) -> _Searchable:
    IntegrationRegistry.register(plugin)  # type: ignore[arg-type]
    return plugin


async def test_search_passes_the_query_and_slice_to_the_plugin() -> None:
    plugin = _use(_Searchable())
    found = await AppLookupService().search("spoolman", "pla", offset=50, limit=25)
    assert plugin.calls == [("pla", 50, 25)]
    assert [h.id for h in found.hits] == ["7"]
    assert found.total == 1


async def test_a_plugin_without_search_is_unsupported() -> None:
    with pytest.raises(SearchUnsupportedError):
        await AppLookupService().search("snipeit", "dell", offset=0, limit=10)


async def test_an_unknown_app_is_unknown() -> None:
    with pytest.raises(UnknownAppError):
        await AppLookupService().search("kept", "box", offset=0, limit=10)


async def test_not_configured_propagates() -> None:
    _use(_Searchable(error=IntegrationNotConfiguredError("Spoolman is not configured")))
    with pytest.raises(IntegrationNotConfiguredError):
        await AppLookupService().search("spoolman", "", offset=0, limit=10)


async def test_a_plugin_failure_becomes_lookup_failed() -> None:
    _use(_Searchable(error=RuntimeError("upstream HTTP 500")))
    with pytest.raises(LookupFailedError):
        await AppLookupService().search("spoolman", "", offset=0, limit=10)


async def test_a_slow_search_hits_the_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Slow(_Searchable):
        async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
            await asyncio.sleep(1)
            return self.hits

    monkeypatch.setattr(lookup_service, "LOOKUP_DEADLINE_S", 0.01)
    _use(_Slow())
    with pytest.raises(LookupFailedError, match="deadline"):
        await AppLookupService().search("spoolman", "", offset=0, limit=10)


async def test_the_texts_are_cut_like_a_label() -> None:
    long = "x" * (RAW_TEXT_MAX + 50)
    hit = LookupHit(id="7", name=long, detail=long, location=long)
    _use(_Searchable(SearchHits(hits=(hit,), total=1)))
    found = (await AppLookupService().search("spoolman", "", offset=0, limit=10)).hits[0]
    assert len(found.name) == RAW_TEXT_MAX
    assert found.name.endswith("\N{HORIZONTAL ELLIPSIS}")
    assert found.detail is not None and len(found.detail) == RAW_TEXT_MAX
    assert found.location is not None and len(found.location) == RAW_TEXT_MAX
