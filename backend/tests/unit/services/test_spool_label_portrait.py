# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Classic on portrait sheet cells: the QR box is bounded by the width as well (#493).

Without the bound the box was sized from the cell height only, so on a cell taller than wide
(bundled Avery 7164: 63.5 x 71.98 mm) the symbol was wider than the cell and was clipped.
"""

from __future__ import annotations

import pytest
from app.services.spool_label.draw import render_spool_label, symbol_fits
from app.services.spool_label.geometry import CLASSIC_MIN_TEXT_MM, classic_geometry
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
