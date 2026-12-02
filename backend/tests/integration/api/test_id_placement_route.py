# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The per-printer view of the margin sheet code, the margin check's rectangle and the write
checks of the code position and the keep-out zones (#246 with #326's criteria).

The full app with its lifespan (``test_sheet_print_api``'s rig): page printer ``page-1`` with
the fake IPP printer, the type ``acme-t1`` (4 x 12 cells of 45.7 x 21.2 mm, margins 21.3 mm top
and bottom, 9.85 mm left and right).
"""

from __future__ import annotations

import threading
import time
from typing import Any

import httpx
import pytest
from app.models.printer import Printer
from app.models.printer_status_cache import PrinterStatusCache
from app.models.printer_tray import PrinterTray
from app.printer_backends.ipp.attributes import Margins
from app.sheets import type_service as ts
from app.sheets.geometry import Geometry
from sqlalchemy import select
from sqlmodel import col

from tests.integration.api.test_sheet_print_api import Rig, _err, _printer, _type, running
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio

# Covers every margin band of acme-t1 and touches no cell.
ALL_BANDS = [
    {"x_mm": 0, "y_mm": 0, "w_mm": 210, "h_mm": 21.3},
    {"x_mm": 0, "y_mm": 275.7, "w_mm": 210, "h_mm": 21.3},
    {"x_mm": 0, "y_mm": 21.3, "w_mm": 9.85, "h_mm": 254.4},
    {"x_mm": 200.15, "y_mm": 21.3, "w_mm": 9.85, "h_mm": 254.4},
]
# 6 mm top margin: the code's 4 mm box, from the printer's 5 mm edge, reaches the first row.
TIGHT = Geometry("A4", 21000, 29700, 4570, 2120, 4, 12, 4820, 2120, 600, 985, None, "rectangle")


async def _admin() -> dict[str, str]:
    return {"X-Label-Hub-Key": await _insert_key(["admin"])}


async def _patch(rig: Rig, key: str, body: dict[str, Any], admin: dict[str, str]) -> httpx.Response:
    return await rig.client.patch(f"/api/v1/sheet-types/{key}", json=body, headers=admin)


async def _rows(rig: Rig, key: str = "acme-t1", **kw: Any) -> httpx.Response:
    return await rig.client.get(
        f"/api/v1/sheet-types/{key}/id-placement",
        params=kw.pop("params", {}),
        headers=kw.pop("headers", rig.reader),
    )


async def test_id_placement_route_fits_does_not_fit_overlaps() -> None:
    # 6 mm unprintable on the right: the right band (9.85 mm) is 2.85 mm deep.
    async with running(margins=Margins(top=423, left=423, bottom=423, right=600)) as rig:
        admin = await _admin()
        fits = await _rows(rig)
        assert fits.status_code == 200, fits.text
        (row,) = fits.json()
        assert row["printer_name"] == "P page-1" and row["tray"] == "auto"
        assert row["fits"] is True and row["band"] == "top" and row["reason"] is None
        assert row["content"] == "qr_code_type" and row["offset_mm"] == 0
        assert row["h_mm"] == round(21.3 - 4.23 - 1, 2)
        # The rectangle's corner, so the type page can draw it: the grid's start, below the edge.
        assert row["x_mm"] == 9.85 and 4.23 <= row["y_mm"] <= 21.3 - row["h_mm"]

        offset = await _patch(rig, "acme-t1", {"id_margin_offset_mm": 12.5}, admin)
        assert offset.status_code == 200, offset.text
        (moved,) = (await _rows(rig)).json()
        assert moved["fits"] is True and moved["offset_mm"] == 12.5
        assert moved["x_mm"] == round(9.85 + 12.5, 2)

        right = await _patch(rig, "acme-t1", {"id_margin_band": "right"}, admin)
        assert right.status_code == 200, right.text
        (small,) = (await _rows(rig)).json()
        assert small["fits"] is False and small["reason"] == "too_small"
        assert small["band"] is None and small["w_mm"] is None
        assert small["x_mm"] is None and small["y_mm"] is None

        await _patch(rig, "acme-t1", {"id_margin_band": "auto", "id_margin_offset_mm": 0}, admin)
        zoned = await _patch(rig, "acme-t1", {"preprint_zones": ALL_BANDS}, admin)
        assert zoned.status_code == 200, zoned.text
        (blocked,) = (await _rows(rig)).json()
        assert blocked["fits"] is False and blocked["reason"] == "overlaps_preprint"

        missing = await _rows(rig, "no-such-type")
        assert missing.status_code == 404
        anonymous = await rig.client.get("/api/v1/sheet-types/acme-t1/id-placement")
        assert anonymous.status_code in (401, 403)


async def test_id_placement_lists_only_the_keys_printers() -> None:
    async with running() as rig:
        other = await _printer("page-2")
        await _printer("page-off", enabled=False)
        await _printer("tape-1", backend="ptouch")
        restricted = {"X-Label-Hub-Key": await _insert_key(["read"], [str(other)])}

        everyone = await _rows(rig)
        only = await _rows(rig, headers=restricted)
        # a tray the printer cannot use (disabled here): evaluated on its default tray
        on_tray = await _rows(rig, params={"tray": "off"})

        assert everyone.status_code == 200 and only.status_code == 200
        assert [r["printer_name"] for r in everyone.json()] == ["P page-1", "P page-2"]
        assert [r["printer_id"] for r in only.json()] == [str(other)]
        assert on_tray.status_code == 200 and {r["tray"] for r in on_tray.json()} == {"auto"}


async def test_id_position_overlapping_a_cell_is_422() -> None:
    async with running() as rig:
        admin = await _admin()
        await _type("acme-tight", "TGT", TIGHT)

        cell = await _patch(rig, "acme-tight", {"id_margin_band": "top"}, admin)
        assert cell.status_code == 422 and _err(cell)["error_code"] == "id_position_overlaps_cell"
        off = await _patch(
            rig, "acme-t1", {"id_margin_band": "top", "id_margin_offset_mm": 300}, admin
        )
        assert off.status_code == 422 and _err(off)["error_code"] == "id_position_off_page"
        comma = await _patch(rig, "acme-t1", {"id_margin_offset_mm": 12.555}, admin)
        assert comma.status_code == 422  # three decimals
        for name in ("id_margin_offset_mm", "id_margin_band", "preprint_zones"):
            null = await _patch(rig, "acme-t1", {name: None}, admin)
            assert null.status_code == 422, name
        async with _factory()() as s:
            t = await ts.get_type(s, "acme-tight")
        assert t.id_margin_band == "auto"  # nothing was written
        ok = await _patch(
            rig, "acme-t1", {"id_margin_band": "top", "id_margin_align": "end"}, admin
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["id_margin_band"] == "top" and ok.json()["id_margin_align"] == "end"
        reader = await _patch(rig, "acme-t1", {"id_margin_band": "left"}, rig.reader)
        assert reader.status_code == 403


async def test_zone_over_a_cell_is_422() -> None:
    async with running() as rig:
        admin = await _admin()
        over = {"x_mm": 20, "y_mm": 30, "w_mm": 5, "h_mm": 5}
        cell = await _patch(rig, "acme-t1", {"preprint_zones": [over]}, admin)
        assert cell.status_code == 422
        assert _err(cell)["error_code"] == "preprint_zone_overlaps_cell"
        assert _err(cell)["error_detail"] == {"field": "preprint_zones.0"}
        outside = {"x_mm": 205, "y_mm": 5, "w_mm": 10, "h_mm": 5}
        off = await _patch(rig, "acme-t1", {"preprint_zones": [outside]}, admin)
        assert off.status_code == 422 and _err(off)["error_code"] == "preprint_zone_off_page"
        logo = {"x_mm": 9.85, "y_mm": 6, "w_mm": 40, "h_mm": 10, "note": "Logo​ of the vendor"}
        too_many = await _patch(rig, "acme-t1", {"preprint_zones": [logo] * 17}, admin)
        assert too_many.status_code == 422
        long_note = await _patch(
            rig, "acme-t1", {"preprint_zones": [{**logo, "note": "x" * 121}]}, admin
        )
        assert long_note.status_code == 422

        ok = await _patch(rig, "acme-t1", {"preprint_zones": [logo]}, admin)

        assert ok.status_code == 200, ok.text
        (zone,) = ok.json()["preprint_zones"]
        assert zone == {
            "x_mm": 9.85,
            "y_mm": 6.0,
            "w_mm": 40.0,
            "h_mm": 10.0,
            "note": "Logo of the vendor",
        }
        cleared = await _patch(rig, "acme-t1", {"preprint_zones": []}, admin)
        assert cleared.status_code == 200 and cleared.json()["preprint_zones"] == []


async def test_margin_check_reports_the_rectangle() -> None:
    async with running(margins=Margins(top=423, left=423, bottom=423, right=423)) as rig:
        admin = await _admin()
        params = {"type": "acme-t1", "printer": "page-1"}
        plain = await rig.client.get(
            "/api/v1/sheets/margin-check", params=params, headers=rig.reader
        )
        assert plain.status_code == 200, plain.text
        rect = plain.json()["rect"]
        assert rect["x_mm"] == 9.85 and rect["content"] == "qr_code_type"
        assert plain.json()["feed_mark_end"] == "top_right"
        assert plain.json()["feed_mark_reason"] is None

        logo = {"x_mm": 9.85, "y_mm": 6, "w_mm": 40, "h_mm": 10}
        await _patch(rig, "acme-t1", {"preprint_zones": [logo]}, admin)
        zoned = await rig.client.get(
            "/api/v1/sheets/margin-check", params=params, headers=rig.reader
        )

        assert zoned.json()["rect"]["x_mm"] == 50.85
        assert zoned.json()["band"] == "top" and zoned.json()["printable"] is True
        async with _factory()() as s:
            ids = list((await s.execute(select(Printer.slug))).scalars())
        assert "page-1" in ids


async def test_id_placement_on_a_chosen_tray_and_without_a_read_status() -> None:
    """The type page's tray picker asks for one tray: the row names it (#246 fix round 1).

    Unknown or disabled trays fall back to the default (tested above). A printer whose status was
    never read (no cached margins, the IPP query failed) still gets its row instead of failing the
    list: the hub assumes its default edge, as the print path does.
    """
    async with running() as rig:
        async with _factory()() as s:
            page_1 = (
                await s.execute(select(Printer).where(col(Printer.slug) == "page-1"))
            ).scalar_one()
            s.add(PrinterTray(printer_id=page_1.id, tray_key="manual", label="Manual feed"))
            await s.commit()
        silent = await _printer("page-silent")
        async with _factory()() as s:
            cached = (
                await s.execute(
                    select(PrinterStatusCache).where(col(PrinterStatusCache.printer_id) == silent)
                )
            ).scalar_one()
            await s.delete(cached)
            await s.commit()

        default = await _rows(rig)
        manual = await _rows(rig, params={"tray": "manual"})

        assert default.status_code == 200, default.text
        assert manual.status_code == 200, manual.text
        by_name = {r["printer_name"]: r for r in manual.json()}
        assert by_name["P page-1"]["tray"] == "manual" and by_name["P page-1"]["fits"] is True
        # page-silent has no "manual" tray: its row is evaluated on its default tray.
        assert by_name["P page-silent"]["tray"] == "auto"
        assert {r["printer_name"] for r in default.json()} == {"P page-1", "P page-silent"}


# ------------------------------------------------- every route that adds a version (review M9)

# On the top band of acme-t1, off every cell while the top margin is 21.3 mm.
TOP_ZONE = {"x_mm": 9.85, "y_mm": 6, "w_mm": 40, "h_mm": 10}


def _refused_for_the_zone(resp: httpx.Response) -> None:
    assert resp.status_code == 422, resp.text
    assert _err(resp)["error_code"] == "preprint_zone_overlaps_cell"
    assert _err(resp)["error_detail"] == {"field": "preprint_zones.0"}


async def test_every_version_route_answers_the_zone_refusal() -> None:
    """Whole-branch review 1.8.0, M9: adding a version, restoring an older one and importing a
    new version all refuse a geometry whose first row would lie under a keep-out zone, with the
    code and field PATCH answers (the routes document it in their 422 description)."""
    async with running() as rig:
        admin = await _admin()
        base = "/api/v1/sheet-types/acme-t1"
        doc = (await rig.client.get(f"{base}/export", headers=admin)).json()
        low = {**doc["version"]["geometry"], "margin_top": 10.0}  # the first row from 10 mm
        added = await rig.client.post(
            f"{base}/versions", json={"geometry": low, "change_note": "Lower"}, headers=admin
        )
        assert added.status_code == 201, added.text  # no zone yet: version 2
        back = {**low, "margin_top": doc["version"]["geometry"]["margin_top"]}
        again = await rig.client.post(
            f"{base}/versions", json={"geometry": back, "change_note": "Back"}, headers=admin
        )
        assert again.status_code == 201, again.text  # version 3, the first row at 21.3 mm
        assert (await _patch(rig, "acme-t1", {"preprint_zones": [TOP_ZONE]}, admin)).is_success

        _refused_for_the_zone(
            await rig.client.post(
                f"{base}/versions", json={"geometry": low, "change_note": "Lower"}, headers=admin
            )
        )
        _refused_for_the_zone(await rig.client.post(f"{base}/versions/2/restore", headers=admin))
        doc["version"]["geometry"] = {**low, "margin_top": 10.5}  # no version has it yet
        _refused_for_the_zone(
            await rig.client.post(
                "/api/v1/sheet-types/import",
                params={"mode": "new_version"},
                json=doc,
                headers=admin,
            )
        )
        async with _factory()() as s:
            assert (await ts.current_version(s, (await ts.get_type(s, "acme-t1")).id)).version == 3


async def test_the_version_routes_document_the_zone_and_position_refusals() -> None:
    async with running() as rig:
        spec = (await rig.client.get("/openapi.json")).json()
    paths = {
        ("/api/v1/sheet-types/{key}/versions", "post"),
        ("/api/v1/sheet-types/{key}/versions/{n}/restore", "post"),
        ("/api/v1/sheet-types/{key}/versions/from-suggestion", "post"),
        ("/api/v1/sheet-types/import", "post"),
        ("/api/v1/sheet-types/{key}/catalog-update", "post"),
        ("/api/v1/sheet-types/{key}", "patch"),
    }
    for path, method in paths:
        text = spec["paths"][path][method]["responses"]["422"]["description"]
        for code in (
            "preprint_zone_off_page",
            "preprint_zone_overlaps_cell",
            "id_position_off_page",
            "id_position_overlaps_cell",
        ):
            assert code in text, (path, code)


# ---------------------------------------- the routes decide beside the feed mark (re-review N1)

# Two columns on A4: a top band of about 94 mm, which the code and the feed mark share.
NARROW = Geometry("A4", 21000, 29700, 4570, 2120, 2, 12, 4820, 2120, 2130, 985, None, "rectangle")


async def test_margin_check_and_id_placement_match_the_probe_beside_the_mark() -> None:
    """Re-review of #469, N1: a realistic code (prefix of ten) and type on a two-column sheet.
    The margin check and the per-printer view decide the code beside the feed mark, as the
    print and the probe do: the mark is placed and the code's rectangle is the probe's."""
    from app.calibration import probe

    async with running() as rig:
        admin = await _admin()
        async with _factory()() as s:
            await ts.create_type(
                s,
                ts.TypeFields(
                    "avery-narrow", "ABCDEFGHIJ", "Avery Zweckform", ["L4736REV"], None, None
                ),
                NARROW,
                actor="t",
            )
        assert (await _patch(rig, "avery-narrow", {"id_margin_band": "top"}, admin)).is_success

        check = await rig.client.get(
            "/api/v1/sheets/margin-check",
            params={"type": "avery-narrow", "printer": "page-1"},
            headers=rig.reader,
        )
        rows = await _rows(rig, "avery-narrow")
        async with _factory()() as s:
            payload = await probe.build_probe_payload(
                s, rig.printer_id, "auto", type_key="avery-narrow", version=None, grid=False,
                time_zone="UTC", language="en",
            )  # fmt: skip

        assert check.status_code == 200, check.text
        body = check.json()
        assert body["feed_mark"] is True and body["feed_mark_reason"] is None
        r = payload.detail["id_rect"]
        want = {"x_mm": r["x"] / 100, "y_mm": r["y"] / 100, "w_mm": r["w"] / 100}
        assert {k: body["rect"][k] for k in want} == want
        (row,) = [x for x in rows.json() if x["printer_id"] == str(rig.printer_id)]
        assert {k: row[k] for k in want} == want


def _staircase_mm(first: int, count: int) -> list[dict[str, float]]:
    """Keep-out zones of audit run 31 (R31-1): 120 x 1 mm, each 2.5 mm right of and 8.12 mm below
    the one before."""
    return [
        {"x_mm": 5 + 2.5 * i, "y_mm": round(6 + 8.12 * i, 2), "w_mm": 120, "h_mm": 1}
        for i in range(first, first + count)
    ]


async def _import_staircase(rig: Rig, admin: dict[str, str]) -> None:
    doc = (await rig.client.get("/api/v1/sheet-types/acme-t1/export", headers=admin)).json()
    doc["format_version"] = 3
    doc["type"].update(
        key="acme-strip-1",
        prefix="STR",
        preprint_zones=_staircase_mm(0, 16),
        preprint_preset={
            "key": "acme-pre",
            "name": "Staircase",
            "page_size": "A4",
            "zones": _staircase_mm(16, 16),
        },
    )
    doc["version"]["geometry"] = {
        "page_size": "A4",
        "label_w": 190,
        "label_h": 10,
        "cols": 1,
        "rows": 1,
        "pitch_x": 190,
        "pitch_y": 10,
        "margin_top": 280,
        "margin_left": 10,
        "shape": "rectangle",
    }
    imported = await rig.client.post("/api/v1/sheet-types/import", json=doc, headers=admin)
    assert imported.status_code == 201, imported.text


async def test_the_imported_staircase_of_the_audit_answers_in_bounded_time() -> None:
    """R31-1: 16 zones of a type plus 16 of its preset held the event loop for about 100 s per
    page printer on id-placement and margin-check. Both now answer within seconds."""
    async with running() as rig:
        admin = await _admin()
        await _import_staircase(rig, admin)

        started = time.perf_counter()
        rows = await _rows(rig, "acme-strip-1")
        check = await rig.client.get(
            "/api/v1/sheets/margin-check",
            params={"type": "acme-strip-1", "printer": "page-1"},
            headers=rig.reader,
        )
        elapsed = time.perf_counter() - started

        assert rows.status_code == 200, rows.text
        assert check.status_code == 200, check.text
        assert elapsed < 10.0, f"{elapsed:.1f} s"


async def test_the_margin_planning_of_the_read_routes_runs_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R31-1: id-placement and margin-check plan in a worker thread, as the print paths do, so a
    slow planning never stalls other requests."""
    from app.sheets import print_service

    loop_thread = threading.get_ident()
    seen: list[int] = []
    real = print_service._place_new_id_with_reason

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(threading.get_ident())
        return real(*args, **kwargs)

    monkeypatch.setattr(print_service, "_place_new_id_with_reason", spy)
    async with running() as rig:
        rows = await _rows(rig)
        check = await rig.client.get(
            "/api/v1/sheets/margin-check",
            params={"type": "acme-t1", "printer": "page-1"},
            headers=rig.reader,
        )
    assert rows.status_code == 200 and check.status_code == 200
    assert len(seen) == 2
    assert loop_thread not in seen
