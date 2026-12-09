# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Font, text extent and glyph-wise drawing of the spool labels (moved from the swatch tests)."""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from app.services.spool_label.font import (
    SWATCH_FONT_PATH,
    _glyph_units,
    draw_glyphs,
    font_size,
    run_span_px,
    swatch_font,
    text_mm,
    to_px,
)
from app.services.spool_label.text import SOFT_HYPHEN, clean_text, drawable
from PIL import Image, ImageDraw, ImageFont, features

from tests.helpers.spool_label import ink_bbox

_DEJAVU = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
CAP_MM = 1.6


def _advance_units(ch: str, weight: int) -> float:
    return _glyph_units(ch, weight)[0]  # type: ignore[arg-type]


def _draw(text: str, weight: int, dpi: int, x_hmm: float) -> Image.Image:
    canvas = Image.new("L", (to_px(4000, dpi), to_px(800, dpi)), 255)
    draw_glyphs(
        ImageDraw.Draw(canvas),
        x_hmm,
        500,
        text,
        weight=weight,  # type: ignore[arg-type]
        cap_mm=CAP_MM,
        dpi=dpi,
        fill=0,
    )
    return canvas


def test_font_size_from_the_design_cap_height() -> None:
    assert font_size(1.6, 300) == pytest.approx(28.290, abs=1e-3)
    assert font_size(1.6, 600) == pytest.approx(56.580, abs=1e-3)
    assert font_size(1.25, 300) == pytest.approx(22.101, abs=1e-3)
    assert font_size(1.6, 300) != round(font_size(1.6, 300))


def test_font_size_does_not_measure_glyph_bboxes() -> None:
    with patch.object(ImageFont.FreeTypeFont, "getbbox", side_effect=AssertionError):
        assert font_size(1.6, 300) == pytest.approx(28.290, abs=1e-3)


def test_text_mm_is_resolution_independent() -> None:
    assert "dpi" not in inspect.signature(text_mm).parameters
    assert text_mm("Nozzle", 700, 1.6) == pytest.approx(7.631, abs=0.005)
    assert text_mm("210\u2013230 °C", 400, 1.6) == pytest.approx(12.350, abs=0.005)


def test_text_mm_counts_ink_past_the_advance() -> None:
    advance = _advance_units("q", 700) * 1.6 / 0.668 / 1000
    assert text_mm("q", 700, 1.6) > advance


def test_no_kerning_in_measure_and_draw() -> None:
    a = _advance_units("A", 700) * 1.6 / 0.668 / 1000
    assert text_mm("AV", 700, 1.6) == pytest.approx(a + text_mm("V", 700, 1.6), abs=1e-9)
    calls: list[tuple[int, int]] = []
    original = ImageDraw.ImageDraw.text

    def spy(self: ImageDraw.ImageDraw, xy: Any, text: str, *args: Any, **kw: Any) -> None:
        calls.append(xy)
        original(self, xy, text, *args, **kw)

    with patch.object(ImageDraw.ImageDraw, "text", spy):
        _draw("AV", 700, 600, 0)
    assert [x for x, _ in calls] == [0, to_px(a * 100, 600)]


@pytest.mark.parametrize("dpi", [180, 300])
@pytest.mark.parametrize("offset", [0.0, 0.5, 3.5, 8.5])
def test_glyphwise_text_stays_within_design_plus_one_px(dpi: int, offset: float) -> None:
    for text, weight in (("Bambu Lab", 700), ("ET: 270 °C", 400), ("Indigo Blue (31600)", 700)):
        box = ink_bbox(_draw(text, weight, dpi, offset))
        assert box is not None
        _, end = run_span_px(offset, text_mm(text, weight, CAP_MM), dpi)  # type: ignore[arg-type]
        assert box[2] <= end, (text, offset, box[2], end)


@pytest.mark.skipif(not _DEJAVU.exists(), reason="DejaVu Sans not installed")
def test_swatch_font_is_atkinson_whatever_the_pdf_font(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_PDF_FONT", str(_DEJAVU))
    swatch_font.cache_clear()
    assert swatch_font(700, 28.29).getname()[0].startswith("Atkinson")
    assert swatch_font(400, 28.29).getlength("Nozzle") != swatch_font(700, 28.29).getlength(
        "Nozzle"
    )


def test_swatch_font_uses_the_basic_engine() -> None:
    swatch_font.cache_clear()
    assert swatch_font(400, 28.29).layout_engine == ImageFont.Layout.BASIC
    if features.check("raqm"):
        default = ImageFont.truetype(str(SWATCH_FONT_PATH), 28)
        assert default.layout_engine != ImageFont.Layout.BASIC
    assert swatch_font(700, 28.29).layout_engine == ImageFont.Layout.BASIC


def test_clean_text_drops_ignorable_code_points_and_keeps_the_soft_hyphen() -> None:
    assert clean_text("a\u200bb") == "ab"
    assert clean_text("Fluss" + SOFT_HYPHEN + "rate") == "Fluss" + SOFT_HYPHEN + "rate"
    assert drawable("Fluss" + SOFT_HYPHEN + "rate") == "Flussrate"
    assert drawable("\u200b\u2060") == ""
