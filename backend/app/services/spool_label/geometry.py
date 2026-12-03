# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Where things sit on the spool labels Classic and Tower, in mm (#493).

Pure functions of the label box: the drawing and the sheet planner's fit check call the same
ones. The numbers are the mockup's (``docs/designs/1.8.0/spool-label-layouts/mockups.html``,
``LAND[0]`` and ``PORT[0]``).
"""

from __future__ import annotations

from typing import Final, NamedTuple

from app.services.spool_label.lines import LINE_HEIGHT

MIN_MARGIN_MM: Final = 0.8
MARGIN_FACTOR: Final = 0.07
CLASSIC_GAP: Final = 1.4
"""Gap between the QR code and the text, in margins."""
CLASSIC_MAX_SIZE: Final = 0.17
CLASSIC_MIN_SIZE_MM: Final = 1.6
CLASSIC_MIN_TEXT_MM: Final = 8.0
"""The least width the text column keeps on a label of fixed width (a portrait sheet cell): the
QR code gives way before the first line has no room at all."""
TOWER_QR_SHARE: Final = 0.7
TOWER_MAX_SIZE: Final = 0.11
TOWER_MIN_SIZE_MM: Final = 1.5
TOWER_LINES: Final = 5


class Box(NamedTuple):
    """A rectangle in mm: left, top, width, height."""

    x: float
    y: float
    w: float
    h: float


class QrBox(NamedTuple):
    """The square the QR code sits in: left, top, edge."""

    x: float
    y: float
    edge: float


class ClassicGeometry(NamedTuple):
    margin: float
    qr_box: QrBox
    text_box: Box
    max_size: float
    min_size: float


class TowerGeometry(NamedTuple):
    margin: float
    qr_box: QrBox
    text_box: Box
    max_size: float
    min_size: float


def classic_geometry(
    box_w_mm: float,
    box_h_mm: float,
    margin_mm: float | None = None,
    *,
    bound_width: bool = True,
) -> ClassicGeometry:
    """Classic: the QR code on the left at full height, the text block right of it.

    ``margin_mm`` replaces the margin ``max(0.8 mm, 7 % of the height)`` (the drawing enlarges it
    where two QR modules would not fit into it). On a label of fixed width (``bound_width``) the
    QR box is also bounded by the width, so that ``CLASSIC_MIN_TEXT_MM`` of text column remain:
    a portrait cell gets a smaller symbol instead of one that is clipped. ``bound_width=False``
    is the tape label that is as wide as its text needs (its width is not known yet).
    """
    p = margin_mm if margin_mm is not None else max(MIN_MARGIN_MM, MARGIN_FACTOR * box_h_mm)
    q = box_h_mm - 2 * p
    if bound_width:
        q = min(q, box_w_mm - 2 * p - CLASSIC_GAP * p - CLASSIC_MIN_TEXT_MM)
    q = max(0.0, q)
    x = p + q + CLASSIC_GAP * p
    return ClassicGeometry(
        margin=p,
        qr_box=QrBox(p, p, q),
        text_box=Box(x, p, max(0.0, box_w_mm - x - p), box_h_mm - 2 * p),
        max_size=CLASSIC_MAX_SIZE * box_h_mm,
        min_size=CLASSIC_MIN_SIZE_MM,
    )


def tower_geometry(
    box_w_mm: float,
    box_h_mm: float,
    margin_mm: float | None = None,
) -> TowerGeometry:
    """Tower: the QR code on top, centred, the text block centred below it.

    The QR box is also bounded by the height, so that room for the first line at the smallest
    size remains: a sheet cell turned upright can be wide and short, and the symbol would otherwise
    be clipped. The tape Tower is as long as its lines need, so the bound never binds there.
    """
    p = margin_mm if margin_mm is not None else max(MIN_MARGIN_MM, MARGIN_FACTOR * box_w_mm)
    q = min(box_w_mm - 2 * p, TOWER_QR_SHARE * box_w_mm)
    q = min(q, box_h_mm - 3 * p - TOWER_MIN_SIZE_MM * LINE_HEIGHT)
    q = max(0.0, q)
    return TowerGeometry(
        margin=p,
        qr_box=QrBox((box_w_mm - q) / 2, p, q),
        text_box=Box(p, 2 * p + q, box_w_mm - 2 * p, box_h_mm - q - 3 * p),
        max_size=TOWER_MAX_SIZE * box_w_mm,
        min_size=TOWER_MIN_SIZE_MM,
    )


def tower_length_mm(w_mm: float, n_lines: int = TOWER_LINES) -> float:
    """The length of a Tower of width ``w_mm`` with ``n_lines`` lines at the largest size:
    margin, QR code, margin, the lines, margin (``3p + q + n x 0.11 w x 1.25``)."""
    p = max(MIN_MARGIN_MM, MARGIN_FACTOR * w_mm)
    q = min(w_mm - 2 * p, TOWER_QR_SHARE * w_mm)
    return 3 * p + q + n_lines * TOWER_MAX_SIZE * w_mm * LINE_HEIGHT


def tower_width_for_height_mm(h_mm: float, n_lines: int = TOWER_LINES) -> float:
    """The width a Tower needs to be exactly ``h_mm`` long: the inverse of ``tower_length_mm``
    (bisection as ``mockups.html``: from 0.2 H to H, 30 steps). On wide QL tape the printable
    tape width is the label's height, so the width follows from it."""
    low, high = 0.2 * h_mm, h_mm
    for _ in range(30):
        mid = (low + high) / 2
        if tower_length_mm(mid, n_lines) <= h_mm:
            low = mid
        else:
            high = mid
    return low
