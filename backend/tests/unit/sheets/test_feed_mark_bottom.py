# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The feed mark in the bottom band, between the preprint blocks of a sheet (#246, 1.8.0).

On L4736REV and L4731REV the top band has no free end (the logo at the left, the size text at
the right), so the mark moves to the bottom band: into a gap between the three preprinted
blocks of the footer, never on top of one. The top band stays the first choice.
"""

from __future__ import annotations

import io
import uuid
from typing import Any

import pytest
from app.catalog import loader
from app.page_render.transform import Deviation
from app.services.page_jobs import PagePayload
from app.sheets import preprint_service as pps
from app.sheets.exchange import geometry_from_doc
from app.sheets.free_rects import Rect
from app.sheets.geometry import Geometry, mm_to_hmm
from app.sheets.planner import (
    FEED_MARK_MIN_PT,
    FEED_MARK_TEXTS,
    SAFETY_HMM,
    MarginContext,
    MarginRule,
    SheetView,
    choose_feed_mark,
    decide_margin_and_mark,
    grown_zones,
    margin_id_text,
    margin_placement_beside_mark,
    printed_boxes,
)
from app.sheets.sheet_page import (
    PREVIEW_DPI,
    SheetPageDetail,
    feed_mark_payload,
    printed_mark_rect,
    render_preview_png,
    render_sheet_page,
)
from PIL import Image

from tests.helpers import pdf_inspect as pi

EN = FEED_MARK_TEXTS["en"]
KEYS = ["avery-zweckform-l4731rev", "avery-zweckform-l4736rev"]
# The margin ID as it is placed today (hmm): the footer mark must not move it.
ID_RECT = {
    ("avery-zweckform-l4731rev", 0): Rect(15180, 500, 2040, 654),
    ("avery-zweckform-l4731rev", 1): Rect(15280, 600, 1940, 554),
    ("avery-zweckform-l4736rev", 0): Rect(14750, 850, 2530, 1180),
    ("avery-zweckform-l4736rev", 1): Rect(14850, 950, 2430, 1080),
}


def _dev(shift_mm: int) -> Deviation:
    return Deviation(offset_x_hmm=shift_mm * 100, offset_y_hmm=-shift_mm * 100)


def _sheet(key: str):  # type: ignore[no-untyped-def]
    doc = loader.load_entry(key)
    t = doc.type
    assert t.preprint_preset is not None
    zones = tuple(
        Rect(int(z["x"]), int(z["y"]), int(z["w"]), int(z["h"]))
        for z in pps.zones_from_mm(t.preprint_preset.zones, field="zones")
    )
    return t, geometry_from_doc(doc.version.geometry), zones


def _id_and_mark(key: str, shift_mm: int):  # type: ignore[no-untyped-def]
    t, g, zones = _sheet(key)
    code = f"{t.prefix}-0001"
    placement, _ = margin_placement_beside_mark(
        g,
        mark_text=EN,
        hw=None,
        dev=_dev(shift_mm),
        payload=f"https://hub.example.invalid/sheet/{code}",
        dpi=600,
        zones=zones,
        band_rule=t.id_margin_band,
        align=t.id_margin_align,
        offset_hmm=mm_to_hmm(t.id_margin_offset_mm, field="t"),
        text=margin_id_text(code, t.prefix),
        code_text=code,
    )
    assert placement is not None
    mark = choose_feed_mark(
        g, hw=None, dev=_dev(shift_mm), text=EN, zones=zones, taken=(placement.rect,)
    )
    return g, zones, placement, mark


@pytest.fixture(autouse=True)
def _fresh_catalog_caches():  # type: ignore[no-untyped-def]
    loader.clear_caches()
    yield
    loader.clear_caches()


def _box_of(g: Geometry, mark) -> Rect:  # type: ignore[no-untyped-def]
    detail = {"feed_mark": feed_mark_payload(mark).model_dump(), "feed_mark_end": mark.end}
    detail["geometry"] = g.__dict__
    rect = printed_mark_rect(detail)
    assert rect is not None
    return Rect(rect["x"], rect["y"], rect["w"], rect["h"])


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("shift_mm", [0, 1])
def test_the_mark_goes_into_a_footer_gap_when_the_top_band_has_no_end(
    key: str, shift_mm: int
) -> None:
    g, zones, placement, (mark, reason) = _id_and_mark(key, shift_mm)

    assert placement.rect == ID_RECT[(key, shift_mm)]  # the margin ID is where it was
    assert reason is None and mark is not None
    assert mark.end == "bottom"
    assert mark.size_pt >= FEED_MARK_MIN_PT
    box = _box_of(g, mark)
    grid_bottom = g.margin_top + (g.rows - 1) * g.pitch_y + g.label_h
    footer = [z for z in zones if z.y > g.page_h // 2]
    assert len(footer) == 3
    # in the bottom band: below the grid, inside the printable area
    assert box.y >= grid_bottom + SAFETY_HMM
    assert box.y2 <= g.page_h - 500 - shift_mm * 100 - SAFETY_HMM
    # clear of every grown zone
    grown = grown_zones(zones, _dev(shift_mm))
    assert not any(box.overlaps(z) for z in grown)
    if key == "avery-zweckform-l4731rev":  # its footer rows leave only the gaps between blocks
        web, software = footer[1], footer[2]
        assert web.x2 <= box.x and box.x2 <= software.x
    assert not box.overlaps(placement.rect.grown(200, 200))


@pytest.mark.parametrize("key", KEYS)
def test_a_sheet_with_a_free_top_end_keeps_the_mark_in_the_top_band(key: str) -> None:
    """(regression) without the type's zones the top band's right end is free: no change."""
    _t, g, _zones = _sheet(key)

    mark, reason = choose_feed_mark(g, hw=None, dev=Deviation(), text=EN, zones=())

    assert reason is None and mark is not None and mark.end == "top_right"
    assert mark.baseline_y_hmm < g.margin_top


@pytest.mark.parametrize("key", KEYS)
def test_without_room_in_either_band_the_mark_is_not_printed(key: str) -> None:
    """The footer is blocked over its whole length as well: ``no_free_place``, as before."""
    _t, g, zones = _sheet(key)
    wall = Rect(0, g.page_h // 2, g.page_w, g.page_h // 2)

    assert choose_feed_mark(g, hw=None, dev=Deviation(), text=EN, zones=(*zones, wall)) == (
        None,
        "no_free_place",
    )


@pytest.mark.parametrize("key", KEYS)
def test_a_top_band_taken_by_the_id_alone_still_does_not_use_the_footer(key: str) -> None:
    """Only zones that block both top ends send the mark to the footer; a margin ID that takes the
    top ends (the shortening rule of M5) keeps its old outcome."""
    _t, g, _zones = _sheet(key)
    everything = Rect(0, 0, g.page_w, g.margin_top)

    assert choose_feed_mark(
        g, hw=None, dev=Deviation(), text=EN, zones=(), taken=(everything,)
    ) == (None, "no_free_place")


def _view(key: str, **kw: Any) -> SheetView:
    t, g, zones = _sheet(key)
    return SheetView(
        code=f"{t.prefix}-0001",
        type_key=key,
        type_version_id=uuid.UUID(int=2),
        geometry=g,
        allow_qr=True,
        non_free={},
        id_placement="margin",
        id_printed=False,
        has_hub_cell=False,
        margin_id_in_flight=False,
        state="active",
        margin_rule=MarginRule(
            zones, t.id_margin_band, t.id_margin_align, mm_to_hmm(t.id_margin_offset_mm, field="t")
        ),
        type_label=t.prefix,
        **kw,
    )


def _ctx(shift_mm: int) -> MarginContext:
    return MarginContext(
        deviation=_dev(shift_mm),
        scan_payload=lambda c: f"https://hub.example.invalid/sheet/{c}",
        render_dpi=600,
        language="en",
    )


@pytest.mark.parametrize("key", KEYS)
def test_the_plan_decides_id_first_and_stores_the_footer_mark(key: str) -> None:
    decision = decide_margin_and_mark(_view(key), _ctx(0), None)

    assert decision.placement is not None and decision.placement.rect == ID_RECT[(key, 0)]
    assert decision.feed_mark is not None and decision.feed_mark.end == "bottom"
    assert decision.feed_mark_reason is None


@pytest.mark.parametrize("key", KEYS)
def test_preview_and_pdf_draw_the_mark_where_it_was_planned(key: str) -> None:
    g, _zones, _placement, (mark, _) = _id_and_mark(key, 0)
    assert mark is not None
    payload = feed_mark_payload(mark)

    png = render_preview_png(g, [], None, render_dpi=600, feed_mark=payload)
    ink = Image.open(io.BytesIO(png)).convert("L").point(lambda v: 255 - v)
    k = PREVIEW_DPI / 2540
    bbox = ink.getbbox()
    assert bbox is not None
    box = _box_of(g, mark)
    assert abs(bbox[0] - mark.x_hmm * k) <= 2  # starts at the planned x
    assert abs(bbox[2] - (mark.x_hmm + mark.width_hmm) * k) <= 3  # ends one text width later
    assert box.y * k - 2 <= bbox[1] and bbox[3] <= box.y2 * k + 2  # inside the planned box

    detail = {
        "sheet_id": str(uuid.UUID(int=1)),
        "sheet_code": "X-0001",
        "type_key": key,
        "type_version_id": str(uuid.UUID(int=2)),
        "geometry": g.__dict__,
        "allow_qr": True,
        "cells": [],
        "feed_mark": payload.model_dump(),
        "feed_mark_end": "bottom",
        "job_summary": {},
    }
    SheetPageDetail.model_validate(detail)
    pdf = render_sheet_page(
        PagePayload(
            kind="sheet_page",
            media="A4",
            tray="auto",
            render_dpi=600,
            job_name="t",
            calibration=None,
            detail=detail,
        ),
        compress=False,
    )
    (x, y), *_ = pi.text_positions(pdf)
    assert round(x / (72 / 25.4) * 100) == mark.x_hmm
    assert round(842 - y, 0) > 0  # drawn on the page


@pytest.mark.parametrize("key", KEYS)
def test_a_reprinted_code_keeps_the_printed_footer_mark_free(key: str) -> None:
    """The reprint path: the box the page stored, whichever end the mark took, is kept free."""
    g, _zones, _placement, (mark, _) = _id_and_mark(key, 0)
    assert mark is not None
    box = _box_of(g, mark)
    assert box.y > g.page_h // 2  # a footer box, not the top band's full-height strip
    view = _view(key, feed_mark_printed=True, printed_mark_rect=box)

    assert box in printed_boxes(view, _ctx(0), None)
    decision = decide_margin_and_mark(view, _ctx(0), None)
    assert decision.placement is not None
    assert not decision.placement.rect.overlaps(box)
    assert decision.feed_mark is None  # printed already


def test_no_catalog_type_loses_its_feed_mark() -> None:
    """Sweep: with its own preprint zones, every catalog type still gets a mark on the assumed
    5 mm printer, at a top end or (the two measured Avery sheets) in the footer."""
    bottom: list[str] = []
    missing: list[str] = []
    for entry in loader.load_index():
        doc = loader.load_entry(entry.key)
        g = geometry_from_doc(doc.version.geometry)
        preset = doc.type.preprint_preset
        zones = (
            ()
            if preset is None
            else tuple(
                Rect(int(z["x"]), int(z["y"]), int(z["w"]), int(z["h"]))
                for z in pps.zones_from_mm(preset.zones, field="zones")
            )
        )
        mark, _ = choose_feed_mark(g, hw=None, dev=Deviation(), text=EN, zones=zones)
        if mark is None:
            missing.append(entry.key)
        elif mark.end == "bottom":
            bottom.append(entry.key)
    assert missing == [] or all(_top_too_thin(k) for k in missing), missing
    assert sorted(bottom) == sorted(KEYS)  # only the sheets whose preprint fills the top band


def _top_too_thin(key: str) -> bool:
    """A type whose top band is below 4 mm never had a mark (unchanged)."""
    from app.sheets.planner import MIN_MARGIN_TEXT_HMM, margin_bands_hmm

    g = geometry_from_doc(loader.load_entry(key).version.geometry)
    return margin_bands_hmm(g, hw=None, dev=Deviation())["top"] < MIN_MARGIN_TEXT_HMM
