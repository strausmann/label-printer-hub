# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Listing and searching Spoolman spools (#242, #383).

A blank query is passed to Spoolman's own paging (newest first); a query is matched in the hub
over the spools Spoolman lists, word by word. All hosts are fake.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
import pytest
import respx
from app.integrations.base import SearchablePlugin
from app.integrations.spoolman import plugin as spoolman_plugin
from app.integrations.spoolman.plugin import SpoolmanPlugin

from tests.unit.integrations._bound import bound

LIST_URL = "https://spoolman.example/api/v1/spool"


@pytest.fixture(autouse=True)
def _stub_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_SPOOLMAN_URL", "https://spoolman.example")
    monkeypatch.setenv("LABELYARD_SPOOLMAN_TIMEOUT", "5.0")
    from app.config import get_settings

    get_settings.cache_clear()


def spool(
    spool_id: int,
    vendor: str = "ELEGOO",
    name: str = "PETG-CF Black",
    material: str = "PETG-CF",
    **over: Any,
) -> dict[str, Any]:
    filament: dict[str, Any] = {
        "id": spool_id,
        "name": name,
        "vendor": {"id": 1, "name": vendor},
        "material": material,
        "color_hex": "000000",
    }
    filament.update(over.pop("filament", {}))
    return {"id": spool_id, "filament": filament, "remaining_weight": 1000.0, **over}


#: Newest first, the order Spoolman answers ``sort=id:desc`` in.
SPOOLS = [
    spool(13),
    spool(12, "Bambu Lab", "PLA Basic Red", "PLA", location="Shelf A", lot_nr="LOT-77"),
    spool(11, "Bambu Lab", "PLA Matte Charcoal", "PLA", comment="for the printer enclosure"),
    spool(10, "Polymaker", "PolyTerra Cotton White", "PLA"),
    spool(3, "Sunlu", "ABS 113 Grey", "ABS"),
]


def serve(spools: list[dict[str, Any]]) -> respx.Route:
    """Answers the spool listing like Spoolman: honours limit and offset, counts all."""

    def answer(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        assert params["sort"] == "id:desc"
        offset, limit = int(params.get("offset", 0)), int(params["limit"])
        page = spools[offset : offset + limit]
        return httpx.Response(200, json=page, headers={"x-total-count": str(len(spools))})

    return respx.get(LIST_URL).mock(side_effect=answer)


def ids(found: Any) -> list[str]:
    return [hit.id for hit in found.hits]


def test_spoolman_is_searchable() -> None:
    assert isinstance(SpoolmanPlugin(), SearchablePlugin)


@respx.mock
async def test_a_blank_query_lists_spoolman_page_by_page_newest_first() -> None:
    route = serve(SPOOLS)
    found = await bound(SpoolmanPlugin).search("  ", offset=2, limit=2)
    assert ids(found) == ["11", "10"]
    assert found.total == 5
    assert found.truncated is False
    # One request: the paging is Spoolman's own.
    assert route.call_count == 1
    assert route.calls.last.request.url.params["offset"] == "2"
    assert route.calls.last.request.url.params["limit"] == "2"


@respx.mock
async def test_a_hit_has_the_label_title_material_weight_location_and_colours() -> None:
    serve(
        [
            spool(
                12,
                "Bambu Lab",
                "PLA Basic Red",
                "PLA",
                location="Shelf A",
                remaining_weight=850.5,
                filament={"multi_color_hexes": "ff0000,#00FF00"},
            )
        ]
    )
    hit = (await bound(SpoolmanPlugin).search("", offset=0, limit=50)).hits[0]
    assert hit.id == "12"
    assert hit.name == "Bambu Lab PLA Basic Red"  # the title the spool's label carries
    assert hit.detail == "PLA"
    assert hit.location == "Shelf A"
    assert hit.remaining_g == 851  # rounded half up, like the label
    assert hit.colors == ["FF0000", "00FF00"]


@respx.mock
async def test_a_spool_without_vendor_weight_or_colour_still_lists() -> None:
    serve([{"id": 4, "filament": {"name": "Mystery"}}])
    hit = (await bound(SpoolmanPlugin).search("", offset=0, limit=50)).hits[0]
    assert (hit.name, hit.detail, hit.location, hit.remaining_g, hit.colors) == (
        "Unknown Mystery",
        None,
        None,
        None,
        [],
    )


@respx.mock
@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("bambu", ["12", "11"]),  # vendor
        ("BAMBU pla red", ["12"]),  # every word must match, case does not matter
        ("matte", ["11"]),  # filament name
        ("abs", ["3"]),  # material
        ("shelf a", ["12"]),  # location
        ("lot-77", ["12"]),  # lot number
        # The comment is not matched: the item lookup does not return it.
        ("enclosure", []),
        ("polymaker", ["10"]),
        ("nylon", []),
    ],
)
async def test_a_query_matches_every_word_over_the_spool_texts(
    query: str, expected: list[str]
) -> None:
    serve(SPOOLS)
    found = await bound(SpoolmanPlugin).search(query, offset=0, limit=50)
    assert ids(found) == expected
    assert found.total == len(expected)


@respx.mock
async def test_a_number_matches_the_spool_id_first_then_the_texts() -> None:
    serve(SPOOLS)
    # An id is matched whole (spool 13 is not a hit for "3"), a text as a part.
    found = await bound(SpoolmanPlugin).search("3", offset=0, limit=50)
    assert ids(found) == ["3"]
    # Spool 13 by its id leads, spool 3 follows by its name "ABS 113 Grey".
    found = await bound(SpoolmanPlugin).search("13", offset=0, limit=50)
    assert ids(found) == ["13", "3"]
    # With a # it is an id only.
    found = await bound(SpoolmanPlugin).search("#13", offset=0, limit=50)
    assert ids(found) == ["13"]


@respx.mock
@pytest.mark.parametrize(
    "query", ["10-12", "10 - 12", "#10-#12", "10\N{EN DASH}12", "10..12", "12-10"]
)
async def test_an_id_range_lists_those_spools(query: str) -> None:
    serve(SPOOLS)
    found = await bound(SpoolmanPlugin).search(query, offset=0, limit=50)
    assert ids(found) == ["12", "11", "10"]


@respx.mock
async def test_a_dashed_number_inside_a_word_is_text() -> None:
    serve([spool(5, lot_nr="LOT-2024-11"), spool(4)])
    found = await bound(SpoolmanPlugin).search("lot-2024-11", offset=0, limit=50)
    assert ids(found) == ["5"]


@respx.mock
async def test_a_range_combines_with_words() -> None:
    serve(SPOOLS)
    found = await bound(SpoolmanPlugin).search("10-13 bambu", offset=0, limit=50)
    assert ids(found) == ["12", "11"]


@respx.mock
async def test_the_matches_are_paged_in_the_hub() -> None:
    serve(SPOOLS)
    found = await bound(SpoolmanPlugin).search("pla", offset=1, limit=1)
    assert ids(found) == ["11"]
    assert found.total == 3


@respx.mock
async def test_a_query_reads_every_listing_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spoolman_plugin, "SCAN_PAGE", 2)
    route = serve(SPOOLS)
    found = await bound(SpoolmanPlugin).search("abs", offset=0, limit=50)
    assert ids(found) == ["3"]  # on the third page
    assert route.call_count == 3


@respx.mock
async def test_a_very_large_collection_is_read_up_to_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(spoolman_plugin, "SCAN_PAGE", 2)
    monkeypatch.setattr(spoolman_plugin, "SCAN_MAX", 4)
    route = serve(SPOOLS)
    found = await bound(SpoolmanPlugin).search("abs", offset=0, limit=50)
    assert ids(found) == []  # spool 3 is the fifth, past the cap
    assert found.truncated is True
    assert route.call_count == 2


@respx.mock
async def test_a_listing_that_is_not_a_list_fails() -> None:
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json={"items": []}))
    with pytest.raises(ValueError, match="not a list"):
        await bound(SpoolmanPlugin).search("", offset=0, limit=50)


@respx.mock
async def test_entries_without_an_integer_id_are_skipped() -> None:
    serve([spool(5), {"id": "x", "filament": {}}, {"filament": {}}, "junk"])  # type: ignore[list-item]
    found = await bound(SpoolmanPlugin).search("", offset=0, limit=50)
    assert ids(found) == ["5"]


@respx.mock
async def test_an_upstream_error_is_raised() -> None:
    respx.get(LIST_URL).mock(return_value=httpx.Response(500))
    with pytest.raises(httpx.HTTPStatusError):
        await bound(SpoolmanPlugin).search("pla", offset=0, limit=50)


@respx.mock
async def test_without_a_total_header_the_blank_listing_counts_what_it_has() -> None:
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=[spool(2), spool(1)]))
    found = await bound(SpoolmanPlugin).search("", offset=10, limit=50)
    assert found.total == 12


def serve_without_total(spools: list[dict[str, Any]]) -> respx.Route:
    """Like :func:`serve`, but the answer carries no ``x-total-count`` (a proxy stripped it)."""

    def answer(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        offset, limit = int(params.get("offset", 0)), int(params["limit"])
        return httpx.Response(200, json=spools[offset : offset + limit])

    return respx.get(LIST_URL).mock(side_effect=answer)


@respx.mock
async def test_without_a_total_header_a_full_page_is_not_the_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(spoolman_plugin, "SCAN_PAGE", 2)
    route = serve_without_total(SPOOLS)
    found = await bound(SpoolmanPlugin).search("abs", offset=0, limit=50)
    assert ids(found) == ["3"]  # the fifth spool, on the third page
    assert found.truncated is False
    assert route.call_count == 3  # the short third page ends the scan


@respx.mock
async def test_without_a_total_header_the_cap_still_marks_the_search_truncated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(spoolman_plugin, "SCAN_PAGE", 2)
    monkeypatch.setattr(spoolman_plugin, "SCAN_MAX", 4)
    route = serve_without_total(SPOOLS)
    found = await bound(SpoolmanPlugin).search("abs", offset=0, limit=50)
    assert ids(found) == []
    assert found.truncated is True
    assert route.call_count == 2


@respx.mock
async def test_without_a_total_header_a_short_page_is_the_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(spoolman_plugin, "SCAN_PAGE", 2)
    monkeypatch.setattr(spoolman_plugin, "SCAN_MAX", 4)
    route = serve_without_total(SPOOLS[:3])
    found = await bound(SpoolmanPlugin).search("pla", offset=0, limit=50)
    assert ids(found) == ["12", "11"]
    assert found.truncated is False  # the cap was not what stopped it
    assert route.call_count == 2


class Clock:
    """A settable clock for the scan cache."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()
    monkeypatch.setattr(spoolman_plugin, "_clock", fake)
    return fake


@respx.mock
async def test_repeated_searches_and_show_more_reuse_one_scan(clock: Clock) -> None:
    route = serve(SPOOLS)
    plugin = bound(SpoolmanPlugin)
    first = await plugin.search("pla", offset=0, limit=1)
    assert route.call_count == 1
    # "Show more", a longer query and another query within the lifetime read nothing again.
    more = await plugin.search("pla", offset=1, limit=1)
    other = await plugin.search("abs", offset=0, limit=50)
    assert (ids(first), ids(more), ids(other)) == (["12"], ["11"], ["3"])
    assert route.call_count == 1


@respx.mock
async def test_a_scan_is_read_again_after_its_lifetime(clock: Clock) -> None:
    route = serve(SPOOLS)
    plugin = bound(SpoolmanPlugin)
    await plugin.search("pla", offset=0, limit=50)
    clock.now += spoolman_plugin.SCAN_TTL_S - 1
    await plugin.search("pla", offset=0, limit=50)
    assert route.call_count == 1
    clock.now += 2
    await plugin.search("pla", offset=0, limit=50)
    assert route.call_count == 2


@respx.mock
async def test_a_scan_is_not_shared_between_spoolman_addresses(clock: Clock) -> None:
    route = serve(SPOOLS)
    plugin = bound(SpoolmanPlugin)
    await plugin.search("pla", offset=0, limit=50)
    plugin._base_url = "https://other-spoolman.example"  # the configuration changed
    other = respx.get("https://other-spoolman.example/api/v1/spool").mock(
        return_value=httpx.Response(
            200, json=[spool(99, "Other", "Elsewhere", "PLA")], headers={"x-total-count": "1"}
        )
    )
    found = await plugin.search("pla", offset=0, limit=50)
    assert ids(found) == ["99"]
    assert other.call_count == 1
    assert route.call_count == 1


@respx.mock
async def test_a_failed_scan_is_not_cached(clock: Clock) -> None:
    route = respx.get(LIST_URL).mock(
        side_effect=[
            httpx.Response(500),
            httpx.Response(200, json=SPOOLS, headers={"x-total-count": str(len(SPOOLS))}),
        ]
    )
    plugin = bound(SpoolmanPlugin)
    with pytest.raises(httpx.HTTPStatusError):
        await plugin.search("pla", offset=0, limit=50)
    assert ids(await plugin.search("pla", offset=0, limit=50)) == ["12", "11", "10"]
    assert route.call_count == 2


@respx.mock
async def test_searches_at_the_same_time_share_one_scan(clock: Clock) -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.01)  # the other searches arrive while this one reads
        return httpx.Response(200, json=SPOOLS, headers={"x-total-count": str(len(SPOOLS))})

    route = respx.get(LIST_URL).mock(side_effect=slow)
    plugin = bound(SpoolmanPlugin)
    found = await asyncio.gather(
        *(plugin.search(word, offset=0, limit=50) for word in ("pla", "abs", "bambu"))
    )
    assert [ids(f) for f in found] == [["12", "11", "10"], ["3"], ["12", "11"]]
    assert route.call_count == 1


@respx.mock
async def test_a_scan_never_mixes_two_spoolman_addresses(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spoolman_plugin, "SCAN_PAGE", 2)
    plugin = bound(SpoolmanPlugin)
    old_pages = [spool(13), spool(12, "Bambu Lab", "PLA Old")]
    new_all = [spool(99, "Other", "PLA New A", "PLA"), spool(98, "Other", "PLA New B", "PLA")]

    # Page 1 of the old address is read, then the address changes; the second request goes to the
    # new one. The old page must not be kept next to the new ones.
    first_page = httpx.Response(200, json=old_pages, headers={"x-total-count": "6"})
    calls = {"n": 0}

    def old(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        plugin._base_url = "https://other-spoolman.example"  # changes after the first page
        return first_page

    respx.get(LIST_URL).mock(side_effect=old)
    other = respx.get("https://other-spoolman.example/api/v1/spool").mock(
        return_value=httpx.Response(200, json=new_all, headers={"x-total-count": "2"})
    )
    found = await plugin.search("pla", offset=0, limit=50)
    assert ids(found) == ["99", "98"]  # only what the new address answered
    assert other.call_count >= 1
    assert calls["n"] == 1


class Slow:
    """A listing that answers its first pages and then hangs."""

    def __init__(self, spools: list[dict[str, Any]], answers: int) -> None:
        self.spools, self.answers, self.calls = spools, answers, 0

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.calls > self.answers:
            await asyncio.sleep(30)
        params = request.url.params
        offset, limit = int(params["offset"]), int(params["limit"])
        return httpx.Response(
            200,
            json=self.spools[offset : offset + limit],
            headers={"x-total-count": str(len(self.spools))},
        )


@respx.mock
async def test_a_slow_spoolman_answers_with_the_pages_read_so_far(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spoolman_plugin, "SCAN_PAGE", 2)
    monkeypatch.setattr(spoolman_plugin, "SCAN_BUDGET_S", 0.05)
    slow = Slow(SPOOLS, answers=2)
    respx.get(LIST_URL).mock(side_effect=slow)
    found = await bound(SpoolmanPlugin).search("pla", offset=0, limit=50)
    assert ids(found) == ["12", "11", "10"]  # the first two pages (spools 13, 12, 11, 10)
    assert found.truncated is True
    assert slow.calls == 3


@respx.mock
async def test_a_partial_scan_is_kept_like_a_whole_one(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Kept, so a slow Spoolman is not asked again by every keystroke; the answer says truncated.
    monkeypatch.setattr(spoolman_plugin, "SCAN_PAGE", 2)
    monkeypatch.setattr(spoolman_plugin, "SCAN_BUDGET_S", 0.05)
    slow = Slow(SPOOLS, answers=2)
    respx.get(LIST_URL).mock(side_effect=slow)
    plugin = bound(SpoolmanPlugin)
    await plugin.search("pla", offset=0, limit=50)
    again = await plugin.search("bambu", offset=0, limit=50)
    assert ids(again) == ["12", "11"]
    assert again.truncated is True
    assert slow.calls == 3


@respx.mock
async def test_a_deadline_before_the_first_page_is_an_error(
    clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spoolman_plugin, "SCAN_BUDGET_S", 0.05)
    respx.get(LIST_URL).mock(side_effect=Slow(SPOOLS, answers=0))
    with pytest.raises(TimeoutError):
        await bound(SpoolmanPlugin).search("pla", offset=0, limit=50)


@respx.mock
async def test_the_callers_own_cancellation_is_not_swallowed(clock: Clock) -> None:
    respx.get(LIST_URL).mock(side_effect=Slow(SPOOLS, answers=0))
    task = asyncio.create_task(bound(SpoolmanPlugin).search("pla", offset=0, limit=50))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@respx.mock
async def test_a_full_blank_page_without_a_total_offers_more() -> None:
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=[spool(2), spool(1)]))
    found = await bound(SpoolmanPlugin).search("", offset=10, limit=2)
    assert found.total == 13  # the full page may be followed by more: one beyond what is read
    short = await bound(SpoolmanPlugin).search("", offset=10, limit=3)
    assert short.total == 12  # a short page is the end


# -- audit 1.8.0 run 1, R1-4: the text of a spool is folded once, and bounded ------------------


def _count_texts(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Spool ids whose search text was built, in order."""
    built: list[int] = []
    real = spoolman_plugin._texts

    def counting(spool_data: Any) -> str:
        built.append(spool_data["id"])
        return real(spool_data)

    monkeypatch.setattr(spoolman_plugin, "_texts", counting)
    return built


@respx.mock
async def test_the_text_of_a_spool_is_built_once_however_many_words_the_query_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It was built again for every word (and a hostile Spoolman made each build slow)."""
    serve(SPOOLS)
    built = _count_texts(monkeypatch)
    found = await bound(SpoolmanPlugin).search("bambu pla red basic", offset=0, limit=50)
    assert ids(found) == ["12"]  # the answer is the one it always was
    assert sorted(built) == sorted(s["id"] for s in SPOOLS)  # one build per spool, not per word


@respx.mock
async def test_a_query_of_ids_never_builds_the_text(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(SPOOLS)
    built = _count_texts(monkeypatch)
    plugin = bound(SpoolmanPlugin)
    assert ids(await plugin.search("10-12", offset=0, limit=50)) == ["12", "11", "10"]
    assert ids(await plugin.search("#13", offset=0, limit=50)) == ["13"]
    assert built == []  # ranges and ``#id`` words do not look at the text


def test_the_text_of_a_spool_is_bounded_per_field_before_it_is_folded() -> None:
    huge = "Zebra " + "a" * 1_000_000
    texts = spoolman_plugin._texts(
        spool(1, vendor=huge, name=huge, material=huge, location=huge, lot_nr=huge)
    )
    # Five fields, each cut to the cap, plus the four separators.
    assert len(texts) == 5 * spoolman_plugin.SEARCH_FIELD_CHARS + 4
    assert texts.startswith("zebra ")  # the part kept is the start, folded


@respx.mock
async def test_an_oversized_text_still_matches_a_word_in_its_first_part() -> None:
    big = spool(7, "Acme", "Zebra " + "a" * 100_000 + " needle", "PLA")
    serve([big, spool(6)])
    plugin = bound(SpoolmanPlugin)
    assert ids(await plugin.search("zebra", offset=0, limit=50)) == ["7"]
    # What lies beyond the cap is not searched: the price of bounding the work.
    assert ids(await plugin.search("needle", offset=0, limit=50)) == []


# -- audit 1.8.0 run 2, R2-4: the text is folded once per scan, off the event loop --------------


@respx.mock
async def test_the_text_of_a_spool_is_built_once_per_scan_not_once_per_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every search folded the 2000 spools of the scan again: with a hostile Spoolman 0.15 to
    0.65 s each. Counted by builds, not by time: three searches on one scan build N texts."""
    serve(SPOOLS)
    built = _count_texts(monkeypatch)
    plugin = bound(SpoolmanPlugin)
    for query in ("bambu", "pla red", "zzz-no-match"):
        await plugin.search(query, offset=0, limit=50)
    assert sorted(built) == sorted(s["id"] for s in SPOOLS)


@respx.mock
async def test_a_new_scan_folds_its_own_spools(monkeypatch: pytest.MonkeyPatch) -> None:
    """The folded text belongs to the scan: a scan read again (TTL) builds from its own spools."""
    serve(SPOOLS)
    built = _count_texts(monkeypatch)
    plugin = bound(SpoolmanPlugin)
    await plugin.search("bambu", offset=0, limit=50)
    monkeypatch.setattr(spoolman_plugin, "_clock", lambda: time.monotonic() + 3600)
    await plugin.search("bambu", offset=0, limit=50)
    assert len(built) == 2 * len(SPOOLS)


@respx.mock
async def test_the_text_is_folded_off_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    serve(SPOOLS)
    main = threading.get_ident()
    where: list[int] = []
    real = spoolman_plugin._texts

    def noting(spool_data: Any) -> str:
        where.append(threading.get_ident())
        return real(spool_data)

    monkeypatch.setattr(spoolman_plugin, "_texts", noting)
    await bound(SpoolmanPlugin).search("bambu", offset=0, limit=50)
    assert where
    assert main not in where
