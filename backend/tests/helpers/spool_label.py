# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Shared pieces of the spool label tests (#493): fictitious spools and image probes."""

from __future__ import annotations

import io
from typing import Any

import zxingcpp
from app.schemas.spool_swatch import SpoolSwatch
from PIL import Image

from tests.helpers.qr_decode import decode_qr

SAMPLE_URL = "https://labels.example.org/spool/show/12"
"""A 40-character payload: fits QR version 3 at ECC M (42 bytes), the 12 mm P-touch limit."""


def spool(**kw: Any) -> SpoolSwatch:
    """Bambu Lab / Black, no bracket in the name: all five lines."""
    base: dict[str, Any] = {
        "spool_id": 49,
        "vendor": "Bambu Lab",
        "color_name": "Black",
        "material": "PETG-CF",
        "nozzle_c": (270, 270),
        "bed_c": 75,
    }
    base.update(kw)
    return SpoolSwatch.model_validate(base)


def spool_indigo(**kw: Any) -> SpoolSwatch:
    """A bracket in the filament name; it prints as it is."""
    return spool(spool_id=47, color_name="Indigo Blue (31600)", **kw)


def spool_prusament(**kw: Any) -> SpoolSwatch:
    """A three-digit id."""
    return spool(
        spool_id=112,
        vendor="Prusament",
        color_name="Galaxy Black",
        material="PLA",
        nozzle_c=(215, 215),
        bed_c=60,
        **kw,
    )


SAMPLES = (spool, spool_indigo, spool_prusament)


def ink_bbox(image: Image.Image) -> tuple[int, int, int, int] | None:
    """Bounding box of the black pixels of a ``1`` or ``L`` image (x1/y1 exclusive)."""
    gray = image.convert("L")
    return gray.point(lambda v: 255 if v < 128 else 0).getbbox()


def ink_in(image: Image.Image, box: tuple[int, int, int, int]) -> bool:
    """Whether any black pixel lies in ``box`` (x0, y0, x1, y1; x1/y1 exclusive)."""
    return ink_bbox(image.crop(box)) is not None


def decode(image: Image.Image) -> list[str]:
    """What a phone would read from ``image``."""
    out = io.BytesIO()
    image.convert("L").save(out, format="PNG")
    return decode_qr(out.getvalue())


def qr_bbox(image: Image.Image) -> tuple[int, int, int, int]:
    """Bounding box of the QR symbol as the reader found it (x1/y1 exclusive), in image pixels."""
    gray = image.convert("L")
    framed = Image.new("L", (gray.width + 40, gray.height + 40), 255)
    framed.paste(gray, (20, 20))
    found = zxingcpp.read_barcodes(framed, formats=zxingcpp.BarcodeFormat.QRCode)
    assert found, "no QR code found"
    pos = found[0].position
    xs = [p.x - 20 for p in (pos.top_left, pos.top_right, pos.bottom_left, pos.bottom_right)]
    ys = [p.y - 20 for p in (pos.top_left, pos.top_right, pos.bottom_left, pos.bottom_right)]
    return min(xs), min(ys), max(xs) + 1, max(ys) + 1
