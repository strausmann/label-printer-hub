# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The helpers that replace swatch_orientation and swatch_for_batch (#493, decision 6)."""

from __future__ import annotations

from app.schemas.label_layout import LabelOrientation
from app.services.spool_label.orientation import (
    SPOOL_QL_DOTS,
    spool_label_for_batch,
    spool_label_orientation,
)
from PIL import Image


def test_orientation_helpers_replace_the_swatch_ones() -> None:
    # The dots of the old table (29, 38, 50, 54, 62) plus the new 102 mm.
    assert SPOOL_QL_DOTS == {29: 306, 38: 413, 50: 554, 54: 590, 62: 696, 102: 1164}
    for tape in SPOOL_QL_DOTS:
        assert spool_label_orientation(tape) is LabelOrientation.ALONG
    for tape in (4, 6, 9, 12, 18, 24, 99):
        assert spool_label_orientation(tape) is None


def _marked() -> Image.Image:
    image = Image.new("1", (6, 4), 1)
    image.putpixel((0, 0), 0)  # top left
    return image


def test_batch_image_is_unchanged_for_an_along_batch_or_none() -> None:
    image = _marked()
    assert spool_label_for_batch(image, LabelOrientation.ALONG) is image
    assert spool_label_for_batch(image, None) is image


def test_batch_image_is_turned_as_the_backend_would_for_an_across_batch() -> None:
    image = _marked()
    turned = spool_label_for_batch(image, LabelOrientation.ACROSS)
    assert turned.size == (4, 6)
    assert turned.tobytes() == image.transpose(Image.Transpose.ROTATE_270).tobytes()
