# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The lines of the spool labels Classic and Tower (#493) and the one block size they share.

Five lines, a line without a value is left out::

    vendor                       (bold)
    filament name                (bold; a bracket in the name prints as it is)
    #<spool id> - <material>     (bold; the material, else the legacy title, else just #<id>)
    ET: <t> °C                   (a range prints as a range, with an en dash)
    BT: <t> °C
"""

from __future__ import annotations

from typing import Final, NamedTuple

from app.schemas.spool_swatch import SpoolSwatch
from app.services.spool_label.text import drawable

LINE_HEIGHT: Final = 1.25
"""One line takes this many times the font size (the mockup's line height)."""


class SpoolLine(NamedTuple):
    """One line of the block and whether it is bold."""

    text: str
    bold: bool


def _shows(text: str | None) -> str | None:
    """``text`` if it draws something, else ``None`` (a line that would be empty drops out)."""
    return text if text is not None and drawable(text).strip() else None


def _temperature(label: str, low: int, high: int) -> str:
    span = f"{low}" if low == high else f"{low}\u2013{high}"
    return f"{label}: {span} °C"


def spool_lines(swatch: SpoolSwatch) -> tuple[SpoolLine, ...]:
    """The lines ``swatch`` prints, in order; each missing value drops its own line."""
    lines: list[SpoolLine] = []
    vendor = _shows(swatch.vendor)
    if vendor is not None:
        lines.append(SpoolLine(vendor, True))
    colour = _shows(swatch.color_name)
    if colour is not None:
        lines.append(SpoolLine(colour, True))
    material = _shows(swatch.material) or _shows(swatch.title)
    lines.append(
        SpoolLine(f"#{swatch.spool_id} - {material}" if material else f"#{swatch.spool_id}", True)
    )
    if swatch.nozzle_c is not None:
        lines.append(SpoolLine(_temperature("ET", *swatch.nozzle_c), False))
    if swatch.bed_c is not None:
        lines.append(SpoolLine(f"BT: {swatch.bed_c} °C", False))
    return tuple(lines)


# Float tolerance for the minimum font size check (mm); far below one printer dot.
_SIZE_TOLERANCE_MM = 1e-9


def fit_block(
    lines: tuple[SpoolLine, ...], height_mm: float, max_size_mm: float, min_size_mm: float
) -> tuple[tuple[SpoolLine, ...], float]:
    """The lines that fit ``height_mm`` at one common font size, and that size (mm).

    The size is ``height / (lines x 1.25)``, at most ``max_size_mm``. While it is below
    ``min_size_mm`` the last line is dropped (BT goes first, the vendor stays), so a block that
    is returned with lines never has a size under the minimum. No line fits: ``((), min)``.
    """
    kept = lines
    while kept:
        size = min(max_size_mm, height_mm / (len(kept) * LINE_HEIGHT))
        # Geometry arrives as float sums: a size a few ulps under the minimum is the minimum.
        if size >= min_size_mm - _SIZE_TOLERANCE_MM:
            return kept, max(size, min_size_mm)
        kept = kept[:-1]
    return (), min_size_mm
