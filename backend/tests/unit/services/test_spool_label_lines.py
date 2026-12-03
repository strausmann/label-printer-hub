# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The lines of the spool labels (#493): order, missing values, ranges, one block size."""

from __future__ import annotations

import pytest
from app.services.spool_label.lines import SpoolLine, fit_block, spool_lines

from tests.helpers.spool_label import spool, spool_indigo


def _texts(swatch: object) -> list[str]:
    return [line.text for line in spool_lines(swatch)]  # type: ignore[arg-type]


def test_spool_lines_order_and_bold() -> None:
    lines = spool_lines(spool())
    assert [(ln.text, ln.bold) for ln in lines] == [
        ("Bambu Lab", True),
        ("Black", True),
        ("#49 - PETG-CF", True),
        ("ET: 270 °C", False),
        ("BT: 75 °C", False),
    ]


@pytest.mark.parametrize(
    ("missing", "expected"),
    [
        ("vendor", ["Black", "#49 - PETG-CF", "ET: 270 °C", "BT: 75 °C"]),
        ("color_name", ["Bambu Lab", "#49 - PETG-CF", "ET: 270 °C", "BT: 75 °C"]),
        ("nozzle_c", ["Bambu Lab", "Black", "#49 - PETG-CF", "BT: 75 °C"]),
        ("bed_c", ["Bambu Lab", "Black", "#49 - PETG-CF", "ET: 270 °C"]),
    ],
)
def test_spool_lines_missing_values_drop_their_line(missing: str, expected: list[str]) -> None:
    assert _texts(spool(**{missing: None})) == expected


def test_spool_lines_material_falls_back_to_title_then_to_the_bare_id() -> None:
    assert _texts(spool(material=None, title="PLA+"))[2] == "#49 - PLA+"
    assert _texts(spool(material="ABS", title="PLA+"))[2] == "#49 - ABS"  # material wins
    assert _texts(spool(material=None))[2] == "#49"  # no material: the " - " goes with it


def test_spool_lines_range_prints_as_a_range_with_an_en_dash() -> None:
    assert _texts(spool(nozzle_c=(260, 280)))[3] == "ET: 260\u2013280 °C"
    assert _texts(spool(nozzle_c=(235, 235)))[3] == "ET: 235 °C"


def test_spool_lines_bracket_in_the_name_prints_as_it_is() -> None:
    assert _texts(spool_indigo())[1] == "Indigo Blue (31600)"
    assert _texts(spool(color_name="Orange"))[1] == "Orange"  # none is added


def test_spool_lines_text_that_draws_nothing_counts_as_missing() -> None:
    assert _texts(spool(vendor="\u200b\u200b"))[0] == "Black"


def test_fit_block_one_size_below_the_maximum() -> None:
    lines = spool_lines(spool())
    kept, size = fit_block(lines, height_mm=10.0, max_size_mm=3.0, min_size_mm=1.6)
    assert kept == lines
    assert size == pytest.approx(10.0 / (5 * 1.25))  # 1.6 mm: exactly the minimum


def test_fit_block_caps_at_the_maximum() -> None:
    kept, size = fit_block(spool_lines(spool()), height_mm=100.0, max_size_mm=3.0, min_size_mm=1.6)
    assert len(kept) == 5 and size == 3.0


def test_fit_block_drops_lines_from_the_bottom_below_the_minimum() -> None:
    lines = spool_lines(spool())
    # 8.9 mm: five lines would be 1.424 mm (< 1.6), four are 1.78 mm
    kept, size = fit_block(lines, height_mm=8.9, max_size_mm=3.0, min_size_mm=1.6)
    assert kept == lines[:4]  # BT goes first
    assert size == pytest.approx(8.9 / (4 * 1.25))
    kept, _ = fit_block(lines, height_mm=7.4, max_size_mm=3.0, min_size_mm=1.6)
    assert kept == lines[:3]  # then ET, the vendor stays last
    kept, _ = fit_block(lines, height_mm=1.9, max_size_mm=3.0, min_size_mm=1.6)
    assert kept == ()  # not even one line


def test_fit_block_never_returns_a_size_below_the_minimum_with_lines() -> None:
    for height in (1.0, 2.0, 3.7, 5.0, 6.2, 9.0, 20.0):
        kept, size = fit_block(spool_lines(spool()), height, 3.0, 1.6)
        assert not kept or size >= 1.6
        assert isinstance(kept, tuple) and all(isinstance(ln, SpoolLine) for ln in kept)


def test_fit_block_keeps_a_line_that_misses_the_minimum_only_by_rounding() -> None:
    """One minimum-size line survives a height that misses it only by float error (#494)."""
    one = (SpoolLine("#47", True),)
    height = 1.8749999999999964  # the Tower sheet case from the review: 1.5 mm minus 3e-15
    kept, size = fit_block(one, height, max_size_mm=5.0, min_size_mm=1.5)
    assert kept == one
    assert size == 1.5
