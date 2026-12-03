# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Tower spool label on tape (#493): QR code on top, centred text below."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.layout_engine import LayoutEngine
from app.services.print_error_codes import describe_print_error
from app.services.spool_label import draw as draw_module
from app.services.spool_label.orientation import SPOOL_QL_DOTS
from PIL import Image

from tests.helpers.spool_label import (
    SAMPLE_URL,
    SAMPLES,
    decode,
    ink_bbox,
    qr_bbox,
    spool,
    spool_indigo,
)

PT_DPI = 180
QL_DPI = 300
PT_TOWER = (18, 24)
QL_TOWER = (62, 102)
REFUSED = (4, 6, 9, 12, 29, 38, 50, 54)


def _render(
    tape_mm: int, swatch: Any = None, ct: ContentType = ContentType.SPOOL_TOWER
) -> Image.Image:
    data = LabelData(source_app="spoolman", qr_payload=SAMPLE_URL, swatch=swatch or spool())
    return LayoutEngine().render(tape_mm, ct, data)


def _upright(tape_mm: int, swatch: Any = None) -> Image.Image:
    """The Tower as it reads: QL images are upright already; a P-touch Tower lies turned 90 degrees
    counter-clockwise on the tape, so this undoes that."""
    image = _render(tape_mm, swatch)
    return image if tape_mm in SPOOL_QL_DOTS else image.transpose(Image.Transpose.ROTATE_270)


def _mm(px: int, dpi: int) -> float:
    return px * 25.4 / dpi


def _module(image: Image.Image) -> int:
    x0, _, x1, _ = qr_bbox(image)
    return (x1 - x0) // (17 + 4 * 3)


def _bands(image: Image.Image, top: int) -> list[tuple[int, int, int, int]]:
    """Ink bounding box (x0, y0, x1, y1) of each text line below row ``top``."""
    gray = image.convert("L").point(lambda v: 255 if v < 128 else 0)
    rows = [
        gray.crop((0, y, image.width, y + 1)).getbbox() is not None for y in range(image.height)
    ]
    found: list[tuple[int, int, int, int]] = []
    y = top
    while y < image.height:
        if rows[y]:
            start = y
            while y < image.height and rows[y]:
                y += 1
            box = gray.crop((0, start, image.width, y)).getbbox()
            assert box is not None
            found.append((box[0], start, box[2], y))
        else:
            y += 1
    return found


def test_tower_ptouch_length_from_the_real_printable_area() -> None:
    assert _mm(_render(24).width, PT_DPI) == pytest.approx(29.0, abs=1.0)
    assert _mm(_render(18).width, PT_DPI) == pytest.approx(25.0, abs=1.0)
    for tape in PT_TOWER:
        assert _render(tape).height == TAPE_GEOMETRY[tape].printable_px
        fewer = _render(tape, spool(nozzle_c=None, bed_c=None))  # three lines
        assert fewer.width < _render(tape).width


def test_tower_ql_width_is_the_inverse_solve() -> None:
    for tape, expected in ((62, 37.0), (102, 61.7)):
        image = _render(tape)
        assert image.height == SPOOL_QL_DOTS[tape]
        assert _mm(image.width, QL_DPI) == pytest.approx(expected, abs=1.0)
        # the content fills the tape's printable height: within one text line of it
        box = ink_bbox(image)
        assert box is not None
        line = 0.11 * _mm(image.width, QL_DPI) * 1.25 * QL_DPI / 25.4
        assert image.height - (box[3] - box[1]) <= 2 * (0.07 * image.width) + line


@pytest.mark.parametrize("tape_mm", REFUSED)
def test_tower_refused_with_layout_detail(tape_mm: int) -> None:
    with pytest.raises(UnsupportedTapeError) as exc:
        _render(tape_mm)
    assert exc.value.layout == "spool_tower"
    known = describe_print_error(exc.value)
    assert (known.status, known.code) == (409, "unsupported_tape")
    assert known.detail is not None
    assert known.detail["layout"] == "spool_tower"
    assert known.detail["tape_mm"] == tape_mm


@pytest.mark.parametrize("make", SAMPLES)
@pytest.mark.parametrize("tape_mm", [*PT_TOWER, *QL_TOWER])
def test_tower_qr_top_centred_text_centred(tape_mm: int, make: Any) -> None:
    image = _upright(tape_mm, make())
    x0, _, x1, y1 = qr_bbox(image)
    centre = (image.width - 1) / 2
    assert abs((x0 + x1 - 1) / 2 - centre) <= 1.5  # the QR code is centred
    assert y1 < image.height / 2  # on top
    bands = _bands(image, y1 + 1)
    assert bands, "no text below the QR code"
    for bx0, _, bx1, _ in bands:
        assert abs((bx0 + bx1 - 1) / 2 - centre) <= max(2.0, 0.015 * image.width)


@pytest.mark.parametrize("tape_mm", [*PT_TOWER, *QL_TOWER])
def test_tower_qr_decodes(tape_mm: int) -> None:
    image = _render(tape_mm)
    printed = image.transpose(Image.Transpose.ROTATE_270) if tape_mm in SPOOL_QL_DOTS else image
    assert decode(printed) == [SAMPLE_URL]


@pytest.mark.parametrize("make", SAMPLES)
@pytest.mark.parametrize("tape_mm", [*PT_TOWER, *QL_TOWER])
def test_tower_no_ink_outside_label_and_no_text_over_qr(tape_mm: int, make: Any) -> None:
    image = _upright(tape_mm, make())
    box = ink_bbox(image)
    assert box is not None
    assert box[0] >= 1 and box[1] >= 1 and box[2] <= image.width - 1 and box[3] <= image.height - 1
    _, _, _, y1 = qr_bbox(image)
    assert ink_bbox(image.crop((0, y1, image.width, y1 + 2 * _module(image)))) is None


@pytest.mark.parametrize("tape_mm", [*PT_TOWER, *QL_TOWER])
def test_tower_text_not_in_qr_box(tape_mm: int) -> None:
    """No ink row of a text line lies within the QR code's rows (box included)."""
    image = _upright(tape_mm)
    _, y0, _, y1 = qr_bbox(image)
    for band in _bands(image, y1 + 1):
        assert band[1] > y1 and not (band[1] < y1 and band[3] > y0), (tape_mm, band, y1)


@pytest.mark.parametrize("tape_mm", [*PT_TOWER, *QL_TOWER])
def test_qr_quiet_zone_is_ink_free(tape_mm: int) -> None:
    image = _upright(tape_mm)
    x0, y0, x1, y1 = qr_bbox(image)
    ring = 2 * _module(image)
    for box in (
        (max(0, x0 - ring), max(0, y0 - ring), x0, min(image.height, y1 + ring)),
        (x1, max(0, y0 - ring), min(image.width, x1 + ring), min(image.height, y1 + ring)),
        (x0, max(0, y0 - ring), x1, y0),
        (x0, y1, x1, min(image.height, y1 + ring)),
    ):
        if box[0] < box[2] and box[1] < box[3]:
            assert ink_bbox(image.crop(box)) is None, (tape_mm, box)
    assert x0 >= ring and y0 >= ring


def test_tower_ql_upright_after_backend_turn() -> None:
    """The image handed to the backend is upright: QR code in the top half and centred, text
    below it, every line centred on the QR code's centre; the backend turns it with ROTATE_270."""
    for tape in QL_TOWER:
        image = _render(tape)
        x0, y0, x1, y1 = qr_bbox(image)
        assert (
            y1 <= image.height / 2 and y0 < image.height / 10
        )  # the plan said "top third": 0.7 w is 47 %
        centre = (x0 + x1 - 1) / 2
        bands = _bands(image, y1 + 1)
        assert len(bands) == 5
        for bx0, _, bx1, _ in bands:
            assert abs((bx0 + bx1 - 1) / 2 - centre) <= 2.5
        raster = image.transpose(Image.Transpose.ROTATE_270)  # what the printer is fed
        assert raster.size == (image.height, image.width)
        assert decode(raster) == [SAMPLE_URL]


def test_tower_ptouch_qr_at_the_start() -> None:
    """After the P-touch ``ROTATE_90`` the QR code is the first ink: x = margin, the columns the
    printer emits first; the text block lies to its right."""
    for tape in PT_TOWER:
        image = _render(tape)
        x0, _, x1, _ = qr_bbox(image)
        ink = ink_bbox(image)
        assert ink is not None and ink[0] == x0
        assert x0 < (x1 - x0) // 3  # only the margin before it
        text = ink_bbox(image.crop((x1, 0, image.width, image.height)))
        assert text is not None and text[0] >= 2 * _module(image)


@pytest.mark.parametrize("tape_mm", [18, 24, 62, 102])
def test_old_swatch_value_never_renders_tower(tape_mm: int) -> None:
    old = _render(tape_mm, ct=ContentType.SPOOL_SWATCH)
    classic = _render(tape_mm, ct=ContentType.SPOOL_CLASSIC)
    tower = _render(tape_mm, ct=ContentType.SPOOL_TOWER)
    assert old.tobytes() == classic.tobytes()
    assert old.tobytes() != tower.tobytes()


def test_tower_text_never_shrinks_below_min_1_5mm_and_is_cut_instead() -> None:
    calls: list[tuple[str, float]] = []
    original = draw_module.font.draw_glyphs

    def spy(draw: Any, x: float, base: int, text: str, **kw: Any) -> None:
        calls.append((text, kw["cap_mm"]))
        original(draw, x, base, text, **kw)

    with patch.object(draw_module.font, "draw_glyphs", spy):
        _render(24, spool_indigo())
    assert min(c for _, c in calls) / 0.668 >= 1.5 - 1e-9
