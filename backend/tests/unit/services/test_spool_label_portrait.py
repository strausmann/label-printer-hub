# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Classic on portrait sheet cells: the QR box is bounded by the width as well (#493).

Without the bound the box was sized from the cell height only, so on a cell taller than wide
(bundled Avery 7164: 63.5 x 71.98 mm) the symbol was wider than the cell and was clipped.
"""

from __future__ import annotations

import pytest
from app.services.spool_label.draw import render_spool_label, symbol_fits, text_fits
from app.services.spool_label.geometry import (
    CLASSIC_MIN_TEXT_MM,
    TOWER_MIN_SIZE_MM,
    classic_geometry,
    tower_geometry,
)
from app.services.spool_label.lines import LINE_HEIGHT
from app.sheets.cell_render import QrDoesNotFitError, box_px, sheet_min_module_px

from tests.helpers.spool_label import SAMPLE_URL, decode, qr_bbox, spool

DPI = 300
MM_PER_PX = 25.4 / DPI
CELLS = [
    pytest.param(63.5, 71.98, id="avery-7164"),
    pytest.param(40.0, 60.0, id="narrow-portrait"),
    pytest.param(50.0, 90.0, id="tall-portrait"),
]


@pytest.mark.parametrize(("w_mm", "h_mm"), CELLS)
def test_symbol_lies_inside_the_canvas_and_decodes(w_mm: float, h_mm: float) -> None:
    w_px, h_px = box_px(w_mm, h_mm, DPI)
    image, _ = render_spool_label(
        spool(),
        SAMPLE_URL,
        "classic",
        w_px,
        h_px,
        DPI,
        min_module_px=sheet_min_module_px(DPI),
        sheet=True,
    )
    assert image.size == (w_px, h_px)
    assert decode(image) == [SAMPLE_URL]
    x0, y0, x1, y1 = qr_bbox(image)
    assert x0 >= 0 and y0 >= 0 and x1 <= w_px and y1 <= h_px
    # the text column keeps its room: the symbol stops before it
    assert (w_px - x1) * MM_PER_PX >= CLASSIC_MIN_TEXT_MM


@pytest.mark.parametrize(("w_mm", "h_mm"), CELLS)
def test_geometry_leaves_the_text_column(w_mm: float, h_mm: float) -> None:
    geo = classic_geometry(w_mm, h_mm)
    assert geo.qr_box.x + geo.qr_box.edge <= w_mm
    assert geo.text_box.w >= CLASSIC_MIN_TEXT_MM - 1e-9
    # a landscape cell is untouched, a width-less tape label ignores the bound
    assert classic_geometry(100, 20).qr_box.edge == pytest.approx(20 - 2 * max(0.8, 0.07 * 20))
    unbounded = classic_geometry(h_mm, h_mm, bound_width=False)
    assert unbounded.qr_box.edge == pytest.approx(h_mm - 2 * max(0.8, 0.07 * h_mm))


def test_a_cell_too_narrow_for_a_symbol_and_a_text_column_is_refused() -> None:
    w_px, h_px = box_px(30.0, 90.0, DPI)
    minimum = sheet_min_module_px(DPI)
    assert not symbol_fits("classic", 29, w_px, h_px, DPI, minimum)
    with pytest.raises(QrDoesNotFitError):
        render_spool_label(
            spool(), SAMPLE_URL, "classic", w_px, h_px, DPI, min_module_px=minimum, sheet=True
        )


def test_the_fit_check_uses_the_bounded_box() -> None:
    """On 7164 the height-only box would hold 29 modules at 4 px+; the bounded one holds fewer."""
    w_px, h_px = box_px(63.5, 71.98, DPI)
    minimum = sheet_min_module_px(DPI)
    assert symbol_fits("classic", 29, w_px, h_px, DPI, minimum)
    assert not symbol_fits("classic", 177, w_px, h_px, DPI, minimum)


TOWER_CELLS = [
    pytest.param(40.0, 90.0, id="tall-narrow"),
    pytest.param(63.5, 71.98, id="avery-7164"),
    pytest.param(45.0, 100.0, id="tall-narrow-100"),
]


def _tower_upright(w_mm: float, h_mm: float) -> tuple[int, int]:
    """The upright box a sheet cell of ``w_mm`` x ``h_mm`` gives Tower: turned, so it is
    as wide as the cell is tall."""
    w_px, h_px = box_px(w_mm, h_mm, DPI)
    return h_px, w_px


@pytest.mark.parametrize(("w_mm", "h_mm"), TOWER_CELLS)
def test_tower_symbol_lies_inside_the_canvas_and_decodes(w_mm: float, h_mm: float) -> None:
    """Codex #494: a wide, short upright box sized the QR from the width only and clipped it."""
    box_w, box_h = _tower_upright(w_mm, h_mm)
    minimum = sheet_min_module_px(DPI)
    assert symbol_fits("tower", 29, box_w, box_h, DPI, minimum)
    image, _ = render_spool_label(
        spool(), SAMPLE_URL, "tower", box_w, box_h, DPI, min_module_px=minimum, sheet=True
    )
    assert image.size == (box_w, box_h)
    assert decode(image) == [SAMPLE_URL]
    x0, y0, x1, y1 = qr_bbox(image)
    assert x0 >= 0 and y0 >= 0 and x1 <= box_w and y1 <= box_h


def test_tower_geometry_keeps_room_for_the_first_line() -> None:
    geo = tower_geometry(90.0, 40.0)
    assert geo.qr_box.y + geo.qr_box.edge <= 40.0
    assert geo.text_box.h >= TOWER_MIN_SIZE_MM * LINE_HEIGHT - 1e-9
    # an upright box that is tall enough keeps the QR share of the width
    assert tower_geometry(40.0, 90.0).qr_box.edge == pytest.approx(28.0)


def test_a_tower_cell_too_short_for_a_symbol_and_a_line_is_refused() -> None:
    box_w, box_h = box_px(90.0, 12.0, DPI)
    minimum = sheet_min_module_px(DPI)
    assert not symbol_fits("tower", 29, box_w, box_h, DPI, minimum)
    with pytest.raises(QrDoesNotFitError):
        render_spool_label(
            spool(), SAMPLE_URL, "tower", box_w, box_h, DPI, min_module_px=minimum, sheet=True
        )


def test_a_tower_cell_whose_text_would_fall_under_the_minimum_is_refused() -> None:
    """40 x 12 mm turned upright: the symbol fits, but the largest line size (11 % of the 12 mm
    width) is under the 1.5 mm minimum, so no line would be drawn (#494 review)."""
    w_px, h_px = _tower_upright(40.0, 12.0)
    minimum = sheet_min_module_px(DPI)
    assert symbol_fits("tower", 29, w_px, h_px, DPI, minimum)
    assert not text_fits("tower", 29, w_px, h_px, DPI)


@pytest.mark.parametrize(("w_mm", "h_mm"), TOWER_CELLS)
def test_tower_cells_that_print_keep_a_text_line(w_mm: float, h_mm: float) -> None:
    w_px, h_px = _tower_upright(w_mm, h_mm)
    assert text_fits("tower", 29, w_px, h_px, DPI)
