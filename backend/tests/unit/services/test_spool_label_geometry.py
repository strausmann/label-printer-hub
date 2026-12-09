# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Spool label geometry in mm (#493): Classic, Tower, lengths from the real printable area."""

from __future__ import annotations

import pytest
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.spool_label.geometry import (
    classic_geometry,
    tower_geometry,
    tower_length_mm,
    tower_width_for_height_mm,
)

PT_DPI = 180


def _mm(px: int, dpi: int) -> float:
    return px * 25.4 / dpi


def test_classic_geometry_follows_the_mockup() -> None:
    geo = classic_geometry(60.0, 20.0)
    p = max(0.8, 0.07 * 20.0)
    assert geo.margin == pytest.approx(p)
    assert geo.qr_box == pytest.approx((p, p, 20.0 - 2 * p))
    x = p + (20.0 - 2 * p) + 1.4 * p
    assert geo.text_box == pytest.approx((x, p, 60.0 - x - p, 20.0 - 2 * p))
    assert geo.max_size == pytest.approx(0.17 * 20.0)
    assert geo.min_size == 1.6


def test_classic_margin_has_a_floor_of_0_8_mm() -> None:
    assert classic_geometry(40.0, 9.877).margin == pytest.approx(0.8)  # 12 mm tape


def test_classic_margin_can_be_enlarged_for_the_quiet_ring() -> None:
    geo = classic_geometry(40.0, 10.0, margin_mm=1.5)
    assert geo.margin == 1.5
    assert geo.qr_box[2] == pytest.approx(10.0 - 3.0)


def test_tower_geometry_follows_the_mockup() -> None:
    geo = tower_geometry(18.0, 28.0)
    p = max(0.8, 0.07 * 18.0)
    q = min(18.0 - 2 * p, 0.7 * 18.0)
    assert geo.margin == pytest.approx(p)
    assert geo.qr_box == pytest.approx(((18.0 - q) / 2, p, q))
    assert geo.text_box == pytest.approx((p, 2 * p + q, 18.0 - 2 * p, 28.0 - q - 3 * p))
    assert geo.max_size == pytest.approx(0.11 * 18.0)
    assert geo.min_size == 1.5


def test_tower_length_matches_the_real_printable_area() -> None:
    # 24 mm tape prints 128 px at 180 dpi = 18.1 mm; 18 mm tape 112 px = 15.8 mm.
    assert tower_length_mm(_mm(TAPE_GEOMETRY[24].printable_px, PT_DPI), 5) == pytest.approx(
        29.0, abs=1.0
    )
    assert tower_length_mm(_mm(TAPE_GEOMETRY[18].printable_px, PT_DPI), 5) == pytest.approx(
        25.0, abs=1.0
    )
    w = _mm(TAPE_GEOMETRY[24].printable_px, PT_DPI)
    assert tower_length_mm(w, 5) == pytest.approx(1.5975 * w, rel=0.01)
    assert tower_length_mm(w, 3) < tower_length_mm(w, 5)  # fewer lines are shorter


def test_tower_width_inverse_solve() -> None:
    ql62 = _mm(696, 300)  # 58.9 mm printable
    ql102 = _mm(1164, 300)  # 98.6 mm
    assert tower_width_for_height_mm(ql62, 5) == pytest.approx(37.0, abs=1.0)
    assert tower_width_for_height_mm(ql102, 5) == pytest.approx(61.7, abs=1.0)
    for h in (ql62, ql102, 20.0):
        assert tower_length_mm(tower_width_for_height_mm(h, 5), 5) == pytest.approx(h, abs=0.1)
    # fewer lines are shorter at one width, so the same height needs a wider label
    assert tower_width_for_height_mm(ql62, 3) > tower_width_for_height_mm(ql62, 5)
