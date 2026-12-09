# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Drawing the spool labels Classic and Tower (#493).

``render_spool_label`` is the one function behind the tape job, the tape preview, the sheet job
and the sheet preview, so they cannot drift apart. The QR code is the bare symbol (no quiet zone
inside its box) with whole-pixel modules, never resampled; the quiet ring of at least two
modules comes from the label margin and the gap to the text. All sizes come from the design
units of the font (``font``) and the pure geometry of ``geometry``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import lru_cache, partial
from typing import Final, Literal, NamedTuple

import qrcode
import qrcode.constants
import qrcode.exceptions
import qrcode.util
from PIL import Image, ImageDraw

from app.printer_backends.exceptions import QrPayloadTooLongError
from app.schemas.content_type import LineSpoolKind
from app.schemas.spool_swatch import SpoolSwatch
from app.services.spool_label import font
from app.services.spool_label.font import ATKINSON_CAP_RATIO, Weight, text_mm
from app.services.spool_label.geometry import (
    ClassicGeometry,
    TowerGeometry,
    classic_geometry,
    tower_geometry,
)
from app.services.spool_label.lines import LINE_HEIGHT, SpoolLine, fit_block, spool_lines

Ecc = Literal["L", "M"]
"""The QR error correction. M everywhere; L on the P-touch 12 mm spool label only, where it is
the difference between a ~43-53 byte Spoolman link fitting at 2 px modules and not."""
_ECC: Final = {"L": qrcode.constants.ERROR_CORRECT_L, "M": qrcode.constants.ERROR_CORRECT_M}

INK_THRESHOLD: Final = 115  # as the tape layouts (``ql_layout.INK_THRESHOLD``)
ELLIPSIS: Final = "…"
QUIET_RING_MODULES: Final = 2
"""The ink-free ring around the symbol, in modules; it lies in the margin and the gap."""
BASELINE_RISE: Final = 0.3
"""A line's baseline lies this many font sizes above the bottom of its line box."""
QR_MIN_MODULE_PX_PTOUCH: Final = 2
QR_MIN_MODULE_PX_QL: Final = 4

_Geometry = ClassicGeometry | TowerGeometry


class BareQr(NamedTuple):
    """The QR symbol without a quiet zone, 1-bit, ``modules x module_px`` pixels square."""

    image: Image.Image
    module_px: int
    modules: int


def _byte_capacity(version: int, ecc: Ecc) -> int:
    bits = qrcode.util.BIT_LIMIT_TABLE[_ECC[ecc]][version]
    count_bits = qrcode.util.length_in_bits(qrcode.util.MODE_8BIT_BYTE, version)
    return int((bits - 4 - count_bits) // 8)


@lru_cache(maxsize=512)
def _version(payload: str, ecc: Ecc) -> int | None:
    """The smallest QR version holding ``payload`` at ``ecc`` (M: the sheets' cached search)."""
    if ecc == "M":
        from app.sheets.cell_render import qr_version

        return qr_version(payload)
    qr = qrcode.QRCode(error_correction=_ECC[ecc], border=0)
    try:
        qr.add_data(payload)
        return int(qr.best_fit())
    except (qrcode.exceptions.DataOverflowError, ValueError):
        return None


def max_payload_bytes(edge_px: int, min_module_px: int, ecc: Ecc = "M") -> int:
    """The longest payload (error correction ``ecc``, byte mode) whose symbol fits an ``edge_px``
    square with modules of at least ``min_module_px``; 0 if no symbol does."""
    floor = max(1, min_module_px)
    for version in range(40, 0, -1):
        if edge_px // (17 + 4 * version) >= floor:
            return _byte_capacity(version, ecc)
    return 0


def build_bare_qr(
    payload: str, edge_px: int, min_module_px: int, mask: int | None = None, ecc: Ecc = "M"
) -> BareQr | None:
    """The QR symbol for an ``edge_px`` square, or ``None`` if it cannot be drawn.

    Error correction ``ecc`` (M unless said otherwise), the smallest version that holds
    ``payload``; the module is ``edge_px // modules`` whole pixels (the symbol is drawn once at
    that size and centred by the caller, never resampled) and must reach ``min_module_px``.
    There is no quiet zone in the image: the label's margin and gap provide it. ``mask`` fixes
    the mask pattern (the preview's ``PREVIEW_QR_MASK``); ``None`` searches the best of eight.
    """
    version = _version(payload, ecc)
    if version is None:
        return None
    modules = 17 + 4 * version
    module = edge_px // modules
    if module < max(1, min_module_px):
        return None
    qr = qrcode.QRCode(
        version=version,
        error_correction=_ECC[ecc],
        border=0,
        mask_pattern=mask,
    )
    try:
        qr.add_data(payload)
        qr.make(fit=False)
    except (qrcode.exceptions.DataOverflowError, ValueError):
        return None
    matrix = qr.get_matrix()
    flat = bytes(0 if dark else 255 for row in matrix for dark in row)
    side = len(matrix)
    image = Image.frombytes("L", (side, side), flat).resize(
        (side * module, side * module), Image.Resampling.NEAREST
    )
    return BareQr(image.convert("1"), module, side)


def _geometry_fn(kind: LineSpoolKind, *, bound_width: bool = True) -> Callable[..., _Geometry]:
    """The geometry function of ``kind``; ``bound_width`` only concerns Classic (see there)."""
    if kind == "tower":
        return tower_geometry
    return partial(classic_geometry, bound_width=bound_width)


def symbol_edge_px(kind: LineSpoolKind, box_w_px: int, box_h_px: int, dpi: int) -> int:
    """The edge of the square the QR code gets in a box (before any margin enlargement)."""
    k = 25.4 / dpi
    geo = _geometry_fn(kind)(box_w_px * k, box_h_px * k)
    return round(geo.qr_box.edge / k)


def symbol_fits(
    kind: LineSpoolKind, modules: int, box_w_px: int, box_h_px: int, dpi: int, min_module_px: int
) -> bool:  # a box of fixed width: the sheet cells
    """Whether a symbol of ``modules`` x ``modules`` can be drawn into a box: the arithmetic of
    ``_placed_symbol`` without building the symbol (the sheet planner asks before it reserves)."""
    k = 25.4 / dpi
    geo_fn = _geometry_fn(kind)
    geo = geo_fn(box_w_px * k, box_h_px * k)
    module = round(geo.qr_box.edge / k) // modules
    if module < max(1, min_module_px):
        return False
    need = QUIET_RING_MODULES * module * k
    if need > geo.margin + 1e-9:
        geo = geo_fn(box_w_px * k, box_h_px * k, need)
        module = round(geo.qr_box.edge / k) // modules
    return module >= max(1, min_module_px)


def text_fits(kind: LineSpoolKind, modules: int, box_w_px: int, box_h_px: int, dpi: int) -> bool:
    """Whether at least the first text line keeps the minimum size next to the symbol: the
    geometry of ``symbol_fits`` (margin enlarged for the quiet ring) and the rule of ``fit_block``.
    The sheet planner asks this too, so a cell never prints a QR code without any text (#494)."""
    k = 25.4 / dpi
    geo_fn = _geometry_fn(kind)
    geo = geo_fn(box_w_px * k, box_h_px * k)
    module = round(geo.qr_box.edge / k) // modules if modules else 0
    need = QUIET_RING_MODULES * module * k
    if need > geo.margin + 1e-9:
        geo = geo_fn(box_w_px * k, box_h_px * k, need)
    if geo.text_box.w <= 0:
        return False
    kept, _ = fit_block((SpoolLine("#0", True),), geo.text_box.h, geo.max_size, geo.min_size)
    return bool(kept)


def _refusal(
    payload: str, edge_px: int, min_module_px: int, *, kind: LineSpoolKind, sheet: bool, ecc: Ecc
) -> Exception:
    if sheet:
        from app.sheets.cell_render import QrDoesNotFitError

        return QrDoesNotFitError(content_type=f"spool_{kind}")
    return QrPayloadTooLongError(
        length=len(payload.encode("utf-8")),
        max_bytes=max_payload_bytes(edge_px, min_module_px, ecc),
    )


def _placed_symbol(
    kind: LineSpoolKind,
    w_mm: float,
    h_mm: float,
    payload: str,
    dpi: int,
    min_module_px: int,
    mask: int | None,
    sheet: bool,
    ecc: Ecc,
    bound_width: bool,
) -> tuple[_Geometry, BareQr]:
    """The geometry and the symbol, with the margin enlarged where two modules do not fit it.

    One pass is enough: a larger margin makes the symbol's box smaller, so its module cannot
    grow, and two modules of the smaller symbol fit the margin that was made for the larger one.
    """
    k = 25.4 / dpi
    geo_fn = _geometry_fn(kind, bound_width=bound_width)
    geo = geo_fn(w_mm, h_mm)
    edge = round(geo.qr_box.edge / k)
    symbol = build_bare_qr(payload, edge, min_module_px, mask, ecc)
    if symbol is None:
        raise _refusal(payload, edge, min_module_px, kind=kind, sheet=sheet, ecc=ecc)
    need = QUIET_RING_MODULES * symbol.module_px * k
    if need > geo.margin + 1e-9:
        geo = geo_fn(w_mm, h_mm, need)
        edge = round(geo.qr_box.edge / k)
        symbol = build_bare_qr(payload, edge, min_module_px, mask, ecc)
        if symbol is None:
            raise _refusal(payload, edge, min_module_px, kind=kind, sheet=sheet, ecc=ecc)
    return geo, symbol


def _weight(line: SpoolLine) -> Weight:
    return 700 if line.bold else 400


def _ellipsize(line: SpoolLine, cap_mm: float, width_mm: float) -> SpoolLine:
    """``line`` cut to ``width_mm`` with an ellipsis (as it is if it fits)."""
    weight = _weight(line)
    if text_mm(line.text, weight, cap_mm) <= width_mm:
        return line
    # The longest prefix that fits with the ellipsis, by bisection: a prefix is never wider than a
    # longer one, so "fits" is monotone and O(log n) measurements find the cut. A character-by-
    # character loop measured the whole shrinking line each time, O(n^2) (audit 1.8.0 run 2, R2-1).
    text = line.text
    low, high = 0, len(text) - 1  # prefix lengths; low is known to fit as a bare ellipsis
    while low < high:
        mid = (low + high + 1) // 2
        if text_mm(text[:mid].rstrip() + ELLIPSIS, weight, cap_mm) <= width_mm:
            low = mid
        else:
            high = mid - 1
    cut = text[:low].rstrip()
    return SpoolLine(cut + ELLIPSIS, line.bold)


def render_spool_label(
    swatch: SpoolSwatch,
    qr_payload: str,
    kind: LineSpoolKind,
    box_w_px: int | None,
    box_h_px: int,
    dpi: int,
    *,
    min_module_px: int,
    qr_mask: int | None = None,
    sheet: bool = False,
    min_w_px: int = 0,
    ecc: Ecc = "M",
) -> tuple[Image.Image, bool]:
    """The label as a 1-bit image ``box_w_px`` x ``box_h_px``; second value: not everything shows.

    ``ecc`` is the QR error correction (M; L only for the P-touch 12 mm label).
    ``box_w_px=None`` (Classic only) makes the label as wide as its text needs, but at least
    ``min_w_px``. Text that is too wide for a fixed box is shrunk to fit, down to the layout's
    minimum size, then cut with an ellipsis; lines without room are dropped from the bottom
    (``truncated`` is true in both cases).

    Raises:
        QrPayloadTooLongError: tape, the payload does not fit at ``min_module_px``.
        QrDoesNotFitError: ``sheet``, the same condition.
    """
    k = 25.4 / dpi
    h_mm = box_h_px * k
    if box_w_px is None:
        if kind != "classic":
            raise ValueError("only Classic can be as wide as its text")
        w_mm = h_mm  # the symbol's box and the text's left edge do not depend on the width
    else:
        w_mm = box_w_px * k
    geo, symbol = _placed_symbol(
        kind, w_mm, h_mm, qr_payload, dpi, min_module_px, qr_mask, sheet, ecc, box_w_px is not None
    )

    lines = spool_lines(swatch)
    box = geo.text_box
    kept, size = fit_block(lines, box.h, geo.max_size, geo.min_size)
    truncated = len(kept) < len(lines)

    def widest(at: float) -> float:
        return max(
            (text_mm(ln.text, _weight(ln), at * ATKINSON_CAP_RATIO) for ln in kept), default=0
        )

    if box_w_px is None:
        width_px = max(min_w_px, math.ceil((box.x + widest(size)) / k) + 1 + round(geo.margin / k))
        w_mm = width_px * k
    else:
        width_px = box_w_px
        avail = box.w - k  # one pixel of slack
        if kept and avail > 0 and widest(size) > avail:
            size = max(geo.min_size, size * avail / widest(size))
        if avail <= 0:
            kept, truncated = (), truncated or bool(kept)
        else:
            cut = tuple(_ellipsize(ln, size * ATKINSON_CAP_RATIO, avail) for ln in kept)
            truncated = truncated or cut != kept
            kept = cut

    canvas = Image.new("L", (width_px, box_h_px), 255)
    qx = round(geo.qr_box.x / k) + (round(geo.qr_box.edge / k) - symbol.image.width) // 2
    qy = round(geo.qr_box.y / k) + (round(geo.qr_box.edge / k) - symbol.image.height) // 2
    canvas.paste(symbol.image.convert("L"), (qx, qy))

    draw = ImageDraw.Draw(canvas)
    block = len(kept) * LINE_HEIGHT * size
    top = box.y + (box.h - block) / 2
    cap = size * ATKINSON_CAP_RATIO
    for index, line in enumerate(kept):
        baseline = top + (index + 1) * LINE_HEIGHT * size - BASELINE_RISE * size
        x_mm = box.x if kind == "classic" else (w_mm - text_mm(line.text, _weight(line), cap)) / 2
        font.draw_glyphs(
            draw,
            x_mm * 100,
            round(baseline * 100),
            line.text,
            weight=_weight(line),
            cap_mm=cap,
            dpi=dpi,
            fill=0,
        )
    return canvas.point(lambda v: 0 if v < INK_THRESHOLD else 255, "1"), truncated
