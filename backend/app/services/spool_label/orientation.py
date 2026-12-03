# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The direction the spool labels take on QL tape and in a batch (#493).

Every QL spool label is an upright image whose height is the printable dots of the tape; that is
the backend's ``along`` image. The QL backend turns every image of an ``along`` batch with
``ROTATE_270`` and none of an ``across`` batch, so a spool label in an ``across`` batch is turned
first, as the backend would have.
"""

from __future__ import annotations

from typing import Final

from PIL import Image

from app.schemas.label_layout import LabelOrientation

SPOOL_QL_DOTS: Final[dict[int, int]] = {29: 306, 38: 413, 50: 554, 54: 590, 62: 696, 102: 1164}
"""Printable dots across the DK endless widths at 300 dpi (``printer_models.ql``)."""


def spool_label_orientation(tape_mm: int) -> LabelOrientation | None:
    """The direction the spool label prints in on ``tape_mm``; ``None`` where it does not."""
    return LabelOrientation.ALONG if tape_mm in SPOOL_QL_DOTS else None


def spool_label_for_batch(
    image: Image.Image, batch_orientation: LabelOrientation | None
) -> Image.Image:
    """The spool label image as handed to the backend in a batch of ``batch_orientation``.

    Its own direction is ``ALONG``: unchanged in an ``along`` batch (the backend turns it) and
    with no batch direction; turned ``ROTATE_270`` in an ``across`` batch (which the backend does
    not turn), so it prints the same either way.
    """
    if batch_orientation is None or batch_orientation is LabelOrientation.ALONG:
        return image
    return image.transpose(Image.Transpose.ROTATE_270)
