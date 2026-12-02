# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Avery Zweckform preprint presets of the measured sheets L4736REV and L4731REV (#246).

The zones are the vendor print measured on real sheets (L4731REV from a scan, L4736REV from
photos), padded for the measuring error, in the catalog's die-cut frame. Each measured type
links its own preset and asks for the sheet code at the end of the top band, in the gap before
the size text. These tests pin that the placement planner puts it there.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.catalog import loader
from app.page_render.transform import Deviation
from app.sheets import preprint_service as pps
from app.sheets.exchange import PreprintPresetDoc, geometry_from_doc
from app.sheets.free_rects import Rect
from app.sheets.geometry import mm_to_hmm
from app.sheets.planner import (
    DEFAULT_HW_HMM,
    FEED_MARK_TEXTS,
    SAFETY_HMM,
    margin_id_text,
    margin_placement_beside_mark,
    margin_placement_with_reason,
)

MEASURED = {
    "avery-zweckform-l4731rev": "scan of measured sheet 2026-11-15",
    "avery-zweckform-l4736rev": "photo of sheet 2026-11-09",
}


@pytest.fixture(autouse=True)
def _fresh_catalog_caches() -> Iterator[None]:
    loader.clear_caches()
    yield
    loader.clear_caches()


def _zone(preset: PreprintPresetDoc, note: str) -> Rect:
    z = next(z for z in preset.zones if z.note == note)
    return Rect(
        mm_to_hmm(z.x_mm, field="t"),
        mm_to_hmm(z.y_mm, field="t"),
        mm_to_hmm(z.w_mm, field="t"),
        mm_to_hmm(z.h_mm, field="t"),
    )


def _place(key: str, dev: Deviation, *, beside_mark: bool = False):  # type: ignore[no-untyped-def]
    doc = loader.load_entry(key)
    t = doc.type
    assert t.preprint_preset is not None
    zones = [
        Rect(int(z["x"]), int(z["y"]), int(z["w"]), int(z["h"]))
        for z in pps.zones_from_mm(t.preprint_preset.zones, field="zones")
    ]
    code = f"{t.prefix}-0001"
    common = {
        "hw": None,  # the printer reports no margins: the assumed 5 mm
        "dev": dev,
        "payload": f"https://hub.example.invalid/sheet/{code}",
        "dpi": 600,
        "zones": zones,
        "band_rule": t.id_margin_band,
        "align": t.id_margin_align,
        "offset_hmm": mm_to_hmm(t.id_margin_offset_mm, field="t"),
        "text": margin_id_text(code, t.prefix),
        "code_text": code,
    }
    g = geometry_from_doc(doc.version.geometry)
    if beside_mark:
        return (
            g,
            t.preprint_preset,
            margin_placement_beside_mark(g, mark_text=FEED_MARK_TEXTS["en"], **common),
        )
    return g, t.preprint_preset, margin_placement_with_reason(g, **common)


@pytest.mark.parametrize("key", sorted(MEASURED))
@pytest.mark.parametrize("shift_mm", [0, 1])
@pytest.mark.parametrize("beside_mark", [False, True])
def test_measured_types_place_the_id_top_right_before_the_size_text(
    key: str, shift_mm: int, beside_mark: bool
) -> None:
    """5 mm printer: the rectangle lies between the description zone and the size-text zone, in
    the top band; also with a calibration shift of 1 mm on both axes."""
    dev = Deviation(offset_x_hmm=shift_mm * 100, offset_y_hmm=-shift_mm * 100)
    g, preset, (placement, reason) = _place(key, dev, beside_mark=beside_mark)
    assert reason is None
    assert placement is not None
    assert placement.band == "top"
    box = placement.rect
    keep = SAFETY_HMM + shift_mm * 100  # the planner grows every zone by this much
    description = _zone(preset, "Product description")
    size_text = _zone(preset, "Size text")
    assert box.x >= description.x2 + keep
    assert box.x2 <= size_text.x - keep
    assert box.y >= DEFAULT_HW_HMM + shift_mm * 100
    assert box.y2 <= g.margin_top - SAFETY_HMM  # clear of the first label row
    assert box.x2 > description.x2 + (size_text.x - description.x2) // 2  # at the gap's end


@pytest.mark.parametrize("key", sorted(MEASURED))
def test_the_id_ends_at_the_requested_point(key: str) -> None:
    """``align = end`` with the offset: the ID ends 1 mm before the grown size-text zone, so a
    calibration shift up to 1 mm keeps the point outside the zone."""
    _g, preset, (placement, _) = _place(key, Deviation())
    assert placement is not None
    size_text = _zone(preset, "Size text")
    assert placement.rect.x2 == size_text.x - SAFETY_HMM - 100


def test_unmeasured_av_types_have_no_preset() -> None:
    for entry in loader.load_index():
        if entry.key in MEASURED:
            continue
        t = loader.load_entry(entry.key).type
        assert t.preprint_preset is None, entry.key
        assert t.preprint_zones == [], entry.key
        assert (t.id_margin_band, t.id_margin_align, t.id_margin_offset_mm) == (
            "auto",
            "start",
            0.0,
        ), entry.key


@pytest.mark.parametrize("key", sorted(MEASURED))
def test_each_measured_type_ships_its_own_preset(key: str) -> None:
    """One preset per sheet: the L4736 print is about 0.9 x the size of the L4731 print."""
    t = loader.load_entry(key).type
    assert t.preprint_preset is not None
    assert t.preprint_preset.key == key
    assert t.preprint_preset == loader.load_preset(key)  # the preset file and the embedded copy
    assert len(t.preprint_preset.zones) == 7
    assert (t.id_margin_band, t.id_margin_align) == ("top", "end")


def test_preset_files_belong_to_a_measured_type() -> None:
    shipped = {
        p.stem
        for p in loader.CATALOG_ROOT.joinpath("presets").iterdir()
        if p.name.endswith(".json")
    }  # type: ignore[attr-defined]
    assert shipped == set(MEASURED)


@pytest.mark.parametrize("key", sorted(MEASURED))
def test_meta_cites_the_measurement(key: str) -> None:
    meta = loader.load_meta(key)
    assert meta.revision == 2
    assert meta.evidence is not None and MEASURED[key] in meta.evidence
    # the baseline stays the revision-1 hash: an upgraded installation is offered the update
    assert meta.baseline_fields_hash != loader.fields_hash(loader.load_entry(key).type)
