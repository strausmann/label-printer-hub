# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The direction the spool labels take on QL tape and in a batch (#493, #503).

Every Classic and Tower label on QL tape is an upright image whose height is the printable dots of
the tape; that is the backend's ``along`` image. The Swatch label has a direction per width
(``spool_swatch.SWATCH_TAPES``). The QL backend turns every image of an ``along`` batch with
``ROTATE_270`` and none of an ``across`` batch, so a spool label whose direction differs from the
batch's is turned first, as the backend would have.
"""

from __future__ import annotations

from typing import Final

from PIL import Image

from app.schemas.content_type import SpoolKind
from app.schemas.label_layout import LabelOrientation
from app.services.spool_swatch import swatch_for_batch, swatch_orientation

SPOOL_QL_DOTS: Final[dict[int, int]] = {29: 306, 38: 413, 50: 554, 54: 590, 62: 696, 102: 1164}
"""Printable dots across the DK endless widths at 300 dpi (``printer_models.ql``)."""


def spool_label_orientation(tape_mm: int, kind: SpoolKind = "classic") -> LabelOrientation | None:
    """The direction the ``kind`` spool label prints in on ``tape_mm``; ``None`` where it does not.

    Classic and Tower are ``ALONG`` on every QL width; Swatch has its own per width.
    """
    if kind == "swatch":
        return swatch_orientation(tape_mm)
    return LabelOrientation.ALONG if tape_mm in SPOOL_QL_DOTS else None


def spool_label_for_batch(
    image: Image.Image,
    batch_orientation: LabelOrientation | None,
    *,
    tape_mm: int,
    kind: SpoolKind = "classic",
) -> Image.Image:
    """The spool label image as handed to the backend in a batch of ``batch_orientation``.

    Classic and Tower are ``ALONG``: unchanged in an ``along`` batch (the backend turns it) and
    with no batch direction; turned ``ROTATE_270`` in an ``across`` batch (which the backend does
    not turn), so they print the same either way. A Swatch is turned from its own direction
    (``swatch_for_batch``).
    """
    if kind == "swatch":
        return swatch_for_batch(image, tape_mm, batch_orientation)
    if batch_orientation is None or batch_orientation is LabelOrientation.ALONG:
        return image
    return image.transpose(Image.Transpose.ROTATE_270)
