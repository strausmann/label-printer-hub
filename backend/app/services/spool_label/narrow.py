# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The spool labels for P-touch tape below 12 mm (#503): ``spool_line`` and ``spool_two_lines``.

The Classic and Tower block of five lines needs more height than a 3.5, 6 or 9 mm tape has. These
two layouts put the spool on one or two lines next to the QR code:

* ``line`` (3.5, 6 and 9 mm)::

      [QR]  #12 PETG-CF Black  Bambu Lab 270 / 75 °C        (the first part bold)

* ``two_lines`` (9 mm only)::

      [QR]  #12  PETG-CF Black                              (bold)
            Bambu Lab · Nozzle 270 °C · Bed 75 °C

A part without a value drops out. The QR code is drawn as the general ``qr_*`` layouts draw it on
the same tape (``LayoutEngine._build_qr_image`` at ``TapeGeometry.qr_max_px``, its padding, error
correction M); what it holds follows the tape: the payload on 9 mm, Spoolman's short code
``WEB+SPOOLMAN:S-<id>`` on 6 mm (version 1 in alphanumeric mode), none on 3.5 mm, where the text
starts at the front. The length follows the content.
"""

from __future__ import annotations

import math
from typing import Final, Literal

from PIL import Image, ImageDraw

from app.printer_backends.exceptions import UnsupportedTapeError
from app.schemas.spool_swatch import SpoolSwatch
from app.schemas.tape_geometry import GEOMETRY_DPI, TAPE_GEOMETRY, TapeGeometry
from app.services.spool_label.font import ATKINSON_CAP_RATIO, draw_glyphs, text_mm
from app.services.spool_label.text import drawable
from app.services.spool_swatch.text import SWATCH_TEXTS

NarrowKind = Literal["line", "two_lines"]

NO_QR_TAPES_MM: Final = (4,)
"""3.5 mm tape: no QR code, only text (#503): the symbol has fewer pixels than modules there."""
SHORT_CODE_TAPES_MM: Final = (6,)
"""6 mm tape: the QR code holds Spoolman's short code instead of the link (#503)."""

NARROW_TAPES_MM: Final = {"line": (4, 6, 9), "two_lines": (9,)}
"""The P-touch widths that carry each narrow layout; 4 is the 3.5 mm tape."""

INK_THRESHOLD: Final = 128
_GAP_FACTOR: Final = 0.7
"""Space between two parts of a line: this many times the font size."""


def spool_short_code(spool_id: int) -> str:
    """Spoolman's short spool code ``WEB+SPOOLMAN:S-<id>`` (upstream ``spoolCode.ts``).

    In capitals, so the QR encoder takes its alphanumeric mode and a code of up to five digits
    fits version 1 (21 modules). Spoolman's own scanner and Mainsail read it; a phone camera
    sees no link in it.
    """
    return f"WEB+SPOOLMAN:S-{spool_id}"


def tape_qr_payload(payload: str, spool_id: int | None, tape_mm: int) -> str | None:
    """What the QR code of a spool label on P-touch ``tape_mm`` holds; ``None``: no QR code.

    3.5 mm tape has none, 6 mm tape the short code (when the spool number is known), every wider
    tape the payload as it is.
    """
    if tape_mm in NO_QR_TAPES_MM:
        return None
    if tape_mm in SHORT_CODE_TAPES_MM and spool_id is not None:
        return spool_short_code(spool_id)
    return payload


def _shows(text: str | None) -> str | None:
    return text if text is not None and drawable(text).strip() else None


def _nozzle(swatch: SpoolSwatch) -> str | None:
    if swatch.nozzle_c is None:
        return None
    low, high = swatch.nozzle_c
    return f"{low}" if low == high else f"{low}\u2013{high}"


def _identity(swatch: SpoolSwatch, separator: str) -> str:
    """``#<id>`` and the material and colour, whatever of them there is."""
    material = _shows(swatch.material) or _shows(swatch.title)
    parts = [f"#{swatch.spool_id}", material, _shows(swatch.color_name)]
    return separator.join(p for p in parts if p)


def _settings_one_line(swatch: SpoolSwatch) -> str:
    """``<vendor> <nozzle> / <bed> °C``; a missing value drops out."""
    nozzle = _nozzle(swatch)
    temperatures = " / ".join(
        v for v in (nozzle, None if swatch.bed_c is None else str(swatch.bed_c)) if v
    )
    parts = [_shows(swatch.vendor), f"{temperatures} °C" if temperatures else None]
    return " ".join(p for p in parts if p)


def _settings_two_lines(swatch: SpoolSwatch) -> str:
    """``<vendor> · <Nozzle> <t> °C · <Bed> <t> °C`` in the label's language."""
    texts = SWATCH_TEXTS[swatch.language]
    nozzle = _nozzle(swatch)
    parts = [
        _shows(swatch.vendor),
        f"{texts['nozzle']} {nozzle} °C" if nozzle else None,
        f"{texts['bed']} {swatch.bed_c} °C" if swatch.bed_c is not None else None,
    ]
    return " · ".join(p for p in parts if p)


def _cap_mm(px: int) -> float:
    """The cap height in mm of a font of ``px`` pixels at the tape's resolution."""
    return px * ATKINSON_CAP_RATIO * 25.4 / GEOMETRY_DPI


def _width(text: str, weight: Literal[400, 700], px: int) -> int:
    """The pixels ``text`` takes, from the design units like the other spool labels (no hinting)."""
    if not text:
        return 0
    return math.ceil(text_mm(text, weight, _cap_mm(px)) * GEOMETRY_DPI / 25.4) + 1


def _draw(
    draw: ImageDraw.ImageDraw, x: int, baseline: int, text: str, weight: Literal[400, 700], px: int
) -> None:
    draw_glyphs(
        draw,
        x * 2540 / GEOMETRY_DPI,
        round(baseline * 2540 / GEOMETRY_DPI),
        text,
        weight=weight,
        cap_mm=_cap_mm(px),
        dpi=GEOMETRY_DPI,
        fill=0,
    )


def _cap(px: int) -> int:
    return round(px * 0.668)


def render_narrow(
    swatch: SpoolSwatch, qr_payload: str, tape_mm: int, kind: NarrowKind
) -> Image.Image:
    """The narrow spool label ``kind`` on P-touch ``tape_mm``, as the backend takes it.

    Raises:
        UnsupportedTapeError: ``tape_mm`` does not carry ``kind`` (``layout`` names it).
    """
    if tape_mm not in NARROW_TAPES_MM[kind]:
        raise UnsupportedTapeError(tape_mm=tape_mm, layout=f"spool_{kind}")
    from app.services.layout_engine import LayoutEngine  # the engine imports this module

    geometry: TapeGeometry = TAPE_GEOMETRY[tape_mm]
    height = geometry.printable_px
    margin = geometry.qr_padding_px
    shown = tape_qr_payload(qr_payload, swatch.spool_id, tape_mm)
    qr = None if shown is None else LayoutEngine._build_qr_image(shown, geometry.qr_max_px)
    text_x = margin if qr is None else geometry.text_start_x

    if kind == "line":
        px = max(8, round(height * 0.42))
        bold, normal = _identity(swatch, " "), _settings_one_line(swatch)
        gap = round(px * _GAP_FACTOR) if bold and normal else 0
        width = text_x + _width(bold, 700, px) + gap + _width(normal, 400, px) + margin + 2
        canvas = Image.new("1", (width, height), 1)
        if qr is not None:
            canvas.paste(qr, (margin, margin))
        draw = ImageDraw.Draw(canvas)
        baseline = (height + _cap(px)) // 2
        _draw(draw, text_x, baseline, bold, 700, px)
        _draw(draw, text_x + _width(bold, 700, px) + gap, baseline, normal, 400, px)
        return canvas

    top_px, low_px = max(8, round(height * 0.34)), max(8, round(height * 0.28))
    top, low = _identity(swatch, "  "), _settings_two_lines(swatch)
    width = text_x + max(_width(top, 700, top_px), _width(low, 400, low_px)) + margin
    canvas = Image.new("1", (width, height), 1)
    if qr is not None:
        canvas.paste(qr, (margin, margin))
    draw = ImageDraw.Draw(canvas)
    block = _cap(top_px) + _cap(low_px) + max(2, round(height * 0.1))
    first = (height - block) // 2 + _cap(top_px)
    _draw(draw, text_x, first, top, 700, top_px)
    _draw(
        draw,
        text_x,
        first + max(2, round(height * 0.1)) + _cap(low_px),
        low,
        400,
        low_px,
    )
    return canvas
