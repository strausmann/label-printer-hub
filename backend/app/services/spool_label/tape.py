# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The spool labels Classic, Tower and Swatch on tape (#493, #503).

Which medium offers which layout:

* QL DK endless 29, 38, 50, 54, 62, 102 mm: Classic. Tower on 62 and 102 mm only. Swatch on
  every one of them (``spool_swatch.SWATCH_TAPES``), in its own direction per width.
* P-touch TZe 12, 18, 24 mm: Classic. Tower from 18 mm. No Swatch.
* P-touch TZe 3.5, 6 and 9 mm: ``spool_line``; 9 mm also ``spool_two_lines``
  (``spool_label.narrow``).
* ``spool_basic``, the spool without spool data, on every medium that has a layout of its own.

Every QL image is upright, its height the printable dots (the backend's ``along`` image, which
it turns). A P-touch Classic is drawn in the tape's direction with the QR code at the start of
the tape; a P-touch Tower is drawn upright and turned 90 degrees counter-clockwise, so its top
(the QR code) lies at x = 0, the column the printer emits first.
"""

from __future__ import annotations

import math
import unicodedata
from typing import Final

from PIL import Image

from app.printer_backends.exceptions import ContentTypeDataMismatchError, UnsupportedTapeError
from app.schemas.content_type import ContentType, SpoolKind
from app.schemas.label_data import LabelData
from app.schemas.spool_swatch import SPOOL_ID_MAX, SpoolSwatch
from app.schemas.tape_geometry import GEOMETRY_DPI, TAPE_GEOMETRY
from app.services.spool_label.draw import (
    QR_MIN_MODULE_PX_PTOUCH,
    QR_MIN_MODULE_PX_QL,
    render_spool_label,
)
from app.services.spool_label.geometry import tower_length_mm, tower_width_for_height_mm
from app.services.spool_label.lines import spool_lines
from app.services.spool_label.narrow import NARROW_TAPES_MM, render_narrow, tape_qr_payload
from app.services.spool_label.orientation import SPOOL_QL_DOTS
from app.services.spool_swatch import SWATCH_TAPES, render_tape_swatch

QL_DPI: Final = 300
CLASSIC_QL_MIN_LENGTH_MM: Final = 30.0
"""A QL Classic is as long as its text, but never shorter than this."""
PTOUCH_CLASSIC_MIN_MM: Final = 12
PTOUCH_TOWER_MIN_MM: Final = 18
QL_TOWER_TAPES_MM: Final = (62, 102)
PTOUCH_ECC_L_TAPE_MM: Final = 12
"""On this tape the QR code uses error correction L (M elsewhere): a typical Spoolman link
(~43-53 bytes) then fits at the same size with modules of 2 px (maintainer ruling, #493)."""


def _not_offered(tape_mm: int, kind: SpoolKind) -> UnsupportedTapeError:
    return UnsupportedTapeError(tape_mm=tape_mm, layout=f"spool_{kind}")


def offers_spool_label(tape_mm: int, kind: SpoolKind) -> bool:
    """Whether ``tape_mm`` (QL DK width or P-touch TZe width) carries the ``kind`` layout."""
    if kind == "swatch":
        return tape_mm in SWATCH_TAPES
    if kind in ("line", "two_lines"):
        return tape_mm in NARROW_TAPES_MM[kind]
    if kind == "basic":
        return tape_mm in SPOOL_QL_DOTS or tape_mm in TAPE_GEOMETRY
    if tape_mm in SPOOL_QL_DOTS:
        return kind == "classic" or tape_mm in QL_TOWER_TAPES_MM
    if tape_mm in TAPE_GEOMETRY:
        floor = PTOUCH_CLASSIC_MIN_MM if kind == "classic" else PTOUCH_TOWER_MIN_MM
        return tape_mm >= floor
    return False


def render_tape_spool_label(
    swatch: SpoolSwatch, qr_payload: str, tape_mm: int, kind: SpoolKind
) -> Image.Image:
    """The ``kind`` label on ``tape_mm``, ready for the backend.

    Raises:
        UnsupportedTapeError: ``tape_mm`` does not carry this layout (``layout`` names it).
        QrPayloadTooLongError: the payload needs finer modules than the tape prints.
    """
    if not offers_spool_label(tape_mm, kind):
        raise _not_offered(tape_mm, kind)
    if kind == "swatch":
        return render_tape_swatch(swatch, qr_payload, tape_mm)
    if kind == "line" or kind == "two_lines":
        return render_narrow(swatch, qr_payload, tape_mm, kind)
    if kind == "basic":
        raise _not_offered(tape_mm, kind)  # drawn from the label data: ``render_tape_spool_basic``
    if tape_mm in SPOOL_QL_DOTS:
        dots = SPOOL_QL_DOTS[tape_mm]
        if kind == "classic":
            minimum = math.ceil(CLASSIC_QL_MIN_LENGTH_MM * QL_DPI / 25.4)
            image, _ = render_spool_label(
                swatch,
                qr_payload,
                "classic",
                None,
                dots,
                QL_DPI,
                min_module_px=QR_MIN_MODULE_PX_QL,
                min_w_px=minimum,
            )
            return image
        width_mm = tower_width_for_height_mm(dots * 25.4 / QL_DPI, len(spool_lines(swatch)))
        image, _ = render_spool_label(
            swatch,
            qr_payload,
            "tower",
            round(width_mm * QL_DPI / 25.4),
            dots,
            QL_DPI,
            min_module_px=QR_MIN_MODULE_PX_QL,
        )
        return image
    printable = TAPE_GEOMETRY[tape_mm].printable_px
    if kind == "classic":
        image, _ = render_spool_label(
            swatch,
            qr_payload,
            "classic",
            None,
            printable,
            GEOMETRY_DPI,
            min_module_px=QR_MIN_MODULE_PX_PTOUCH,
            ecc="L" if tape_mm == PTOUCH_ECC_L_TAPE_MM else "M",
        )
        return image
    length_mm = tower_length_mm(printable * 25.4 / GEOMETRY_DPI, len(spool_lines(swatch)))
    upright, _ = render_spool_label(
        swatch,
        qr_payload,
        "tower",
        printable,
        round(length_mm * GEOMETRY_DPI / 25.4),
        GEOMETRY_DPI,
        min_module_px=QR_MIN_MODULE_PX_PTOUCH,
    )
    return upright.transpose(Image.Transpose.ROTATE_90)


def _spool_number(digits: str) -> int | None:
    """``digits`` as a spool id, or ``None`` if it is none: ASCII digits only (``"\u00b2"`` passes
    ``isdigit()`` and then breaks ``int()``), one or more, and no more than ``SPOOL_ID_MAX``."""
    if not (digits.isascii() and digits.isdigit()):
        return None
    number = int(digits)
    return number if 1 <= number <= SPOOL_ID_MAX else None


def render_tape_spool_basic(data: LabelData, tape_mm: int) -> Image.Image:
    """``spool_basic`` (#503): the QR code, ``#<id>`` and the spool's name on ``tape_mm``.

    Where the general ``qr_two_lines`` layout exists (P-touch, QL 62 and 102 mm) it draws it, the
    id line first; on QL 29, 38, 50 and 54 mm, where only spool labels print, Classic with the id
    and the name as its lines.

    Raises:
        UnsupportedTapeError: ``tape_mm`` has no layout at all.
        ContentTypeDataMismatchError: on 29 to 54 mm the id is not a spool number.
    """
    from app.services.layout_engine import LayoutEngine
    from app.services.ql_layout import ALONG_TAPES_MM, render_along

    if not offers_spool_label(tape_mm, "basic"):
        raise _not_offered(tape_mm, "basic")
    ident = (data.primary_id or "").strip()
    shown = ident if ident.startswith("#") else f"#{ident}"
    mapped = data.model_copy(update={"primary_id": shown})
    if tape_mm in ALONG_TAPES_MM:
        return render_along(ContentType.QR_TWO_LINES, mapped, tape_mm)
    digits = shown.lstrip("#")
    if tape_mm in TAPE_GEOMETRY:
        # P-touch: 3.5 mm without a QR code, 6 mm with Spoolman's short code (#503)
        spool_id = _spool_number(digits)
        wanted = tape_qr_payload(mapped.qr_payload or "", spool_id, tape_mm)
        if wanted is None:
            return LayoutEngine()._render_text_two_lines(TAPE_GEOMETRY[tape_mm], mapped)
        mapped = mapped.model_copy(update={"qr_payload": wanted})
        return LayoutEngine()._render_qr_two_lines(TAPE_GEOMETRY[tape_mm], mapped)
    number = _spool_number(digits)
    if number is None:
        raise ContentTypeDataMismatchError(
            content_type="spool_basic", missing_fields=("primary_id",)
        )
    # Normalised before it is cut: the swatch normalises last, and a character such as U+0344
    # grows by it, so a title cut at 64 first can be longer than 64 once the swatch has it.
    title = unicodedata.normalize("NFC", data.title or "")[:64]
    swatch = SpoolSwatch(spool_id=number, color_name=title or None)
    return render_tape_spool_label(swatch, data.qr_payload or "", tape_mm, "classic")
