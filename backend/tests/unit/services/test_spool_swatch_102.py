# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Swatch label on 102 mm DK endless (#503).

It keeps the proportions of the 62 mm label (#346): the same layout, every length scaled by the
width ratio, not a 62 mm label stretched or surrounded by white. Nothing outside the label, the
QR code decodes, the texts wrap and shrink the way they do on 62 mm.
"""

from __future__ import annotations

import pytest
from app.schemas.label_layout import LabelOrientation
from app.services.spool_label.font import to_px
from app.services.spool_swatch import (
    SWATCH_TAPE_MARGIN_PX,
    SWATCH_TAPES,
    SwatchTier,
    place_swatch,
    render_tape_swatch,
    swatch_for_batch,
    tape_swatch_layout,
)
from PIL import Image

from tests.helpers.spool_label import decode, qr_bbox
from tests.helpers.spool_swatch import SAMPLE_URL, every_row, ink_bbox, swatch

DPI = 300
WIDE = 102
SPOOLS = {
    "every_row": every_row,
    "sparse": swatch,
    "long": lambda: every_row(
        vendor="Polymaker Industrial Filaments",
        color_name="Galaxy Black with Silver Glitter",
        color_hexes=("101010", "C0C0C0", "303030"),
        location="Shelf B, AMS slot 4, top row",
    ),
}


def test_102_mm_is_an_across_width_of_1164_dots() -> None:
    assert SWATCH_TAPES[WIDE].dots == 1164
    assert SWATCH_TAPES[WIDE].orientation is LabelOrientation.ACROSS


def test_102_mm_carries_the_full_tier() -> None:
    layout, _, _ = tape_swatch_layout(every_row(), WIDE)
    assert layout.tier is SwatchTier.FULL


@pytest.mark.parametrize("spool", SPOOLS)
def test_the_image_spans_the_tape_and_is_62_mm_scaled(spool: str) -> None:
    image = render_tape_swatch(SPOOLS[spool](), SAMPLE_URL, WIDE)
    assert image.mode == "1"
    assert image.width == 1164
    narrow = render_tape_swatch(SPOOLS[spool](), SAMPLE_URL, 62)
    # the same proportions: the content, without the fixed margins, is the 62 mm content scaled
    margins = 2 * SWATCH_TAPE_MARGIN_PX
    scale = (image.width - margins) / (narrow.width - margins)
    assert abs((image.height - margins) - (narrow.height - margins) * scale) <= 1


@pytest.mark.parametrize("spool", SPOOLS)
def test_nothing_is_drawn_outside_the_label(spool: str) -> None:
    image = render_tape_swatch(SPOOLS[spool](), SAMPLE_URL, WIDE)
    left, top, right, bottom = ink_bbox(image)  # type: ignore[misc]
    margin = SWATCH_TAPE_MARGIN_PX
    assert left >= margin and top >= margin
    assert right <= image.width - margin and bottom <= image.height - margin


@pytest.mark.parametrize("spool", SPOOLS)
def test_the_qr_code_decodes_and_is_scaled_with_the_label(spool: str) -> None:
    image = render_tape_swatch(SPOOLS[spool](), SAMPLE_URL, WIDE)
    assert decode(image) == [SAMPLE_URL]
    narrow = render_tape_swatch(SPOOLS[spool](), SAMPLE_URL, 62)
    x0, _, x1, _ = qr_bbox(image)
    nx0, _, nx1, _ = qr_bbox(narrow)
    ratio = (x1 - x0) / (nx1 - nx0)
    assert 1.6 <= ratio <= 1.8  # 1164 / 696 = 1.67, modules are whole pixels


@pytest.mark.parametrize("spool", SPOOLS)
def test_the_texts_wrap_and_shrink_as_on_62_mm(spool: str) -> None:
    sw = SPOOLS[spool]()
    wide_layout, wide_metrics, _ = tape_swatch_layout(sw, WIDE)
    narrow_layout, narrow_metrics, _ = tape_swatch_layout(sw, 62)
    wide = place_swatch(sw, wide_layout, wide_metrics)
    narrow = place_swatch(sw, narrow_layout, narrow_metrics)
    assert [r.text for r in wide.runs] == [r.text for r in narrow.runs]
    assert wide.truncated == narrow.truncated
    scale = 1164 / 696
    for a, b in zip(wide.runs, narrow.runs, strict=True):
        assert abs(a.cap_mm / b.cap_mm - scale) < 0.05, (a.text, a.cap_mm, b.cap_mm)


def test_the_text_is_larger_than_on_62_mm_not_more_of_it() -> None:
    wide_layout, wide_metrics, _ = tape_swatch_layout(every_row(), WIDE)
    _, narrow_metrics, _ = tape_swatch_layout(every_row(), 62)
    assert wide_metrics.row_cap_mm > 1.6 * narrow_metrics.row_cap_mm
    assert wide_layout.qr_box[2] > 1.6 * tape_swatch_layout(every_row(), 62)[0].qr_box[2]


@pytest.mark.parametrize("batch", [LabelOrientation.ACROSS, LabelOrientation.ALONG, None])
def test_the_batch_hands_over_what_prints_upright(batch: LabelOrientation | None) -> None:
    image = render_tape_swatch(every_row(), SAMPLE_URL, WIDE)
    handed = swatch_for_batch(image, WIDE, batch)
    printed = (
        handed.transpose(Image.Transpose.ROTATE_270) if batch is LabelOrientation.ALONG else handed
    )
    assert printed.tobytes() == image.tobytes()


def test_the_content_box_is_the_scaled_62_mm_box() -> None:
    layout, _, (w, h) = tape_swatch_layout(every_row(), WIDE)
    assert (w, to_px(layout.box_w, DPI)) == (1164, 1164 - 2 * SWATCH_TAPE_MARGIN_PX)
    assert to_px(layout.box_h, DPI) == h - 2 * SWATCH_TAPE_MARGIN_PX
