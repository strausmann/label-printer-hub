# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Re-export of ``app.services.spool_label.font`` for the old swatch renderer, until it goes."""

from __future__ import annotations

from app.services.spool_label.font import (
    ATKINSON_CAP_RATIO,
    SWATCH_FONT_PATH,
    Weight,
    _glyph_units,
    draw_glyphs,
    font_size,
    glyph_advances_mm,
    run_span_px,
    swatch_font,
    text_mm,
    to_px,
)

__all__ = [
    "ATKINSON_CAP_RATIO",
    "SWATCH_FONT_PATH",
    "Weight",
    "_glyph_units",
    "draw_glyphs",
    "font_size",
    "glyph_advances_mm",
    "run_span_px",
    "swatch_font",
    "text_mm",
    "to_px",
]
