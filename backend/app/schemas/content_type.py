# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Semantic content types — tape-independent label descriptions.

Each ContentType describes WHAT is rendered (QR + N text lines, or listing,
or text-only). The renderer (LayoutEngine) consumes (tape_mm, content_type,
data) and produces a PIL Image — pixel positions are computed from the
TapeGeometry table, not from the ContentType.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

LineSpoolKind = Literal["classic", "tower"]
"""The two spool label layouts drawn by ``spool_label`` from the spool's lines: Classic (QR left)
and Tower (QR on top)."""

SpoolKind = Literal["classic", "tower", "swatch", "line", "two_lines", "basic"]
"""The spool label layouts: ``LineSpoolKind``, Swatch (the colour swatch label of 1.7.0, #346,
drawn by ``spool_swatch``), the narrow-tape layouts ``line`` and ``two_lines`` (#503,
``spool_label.narrow``) and ``basic``, the fallback for a spool without spool data."""


class ContentType(StrEnum):
    """Tape-independent semantic content types for label rendering.

    A Spoolman spool has three layouts: ``spool_classic``, ``spool_tower`` and ``spool_swatch``;
    on P-touch tape below 12 mm ``spool_line`` and ``spool_two_lines``; without spool data
    ``spool_basic``.
    """

    QR_ONLY = "qr_only"
    """QR fills the full tape height; no text."""

    QR_ONE_LINE = "qr_one_line"
    """QR left + 1 text line (XL, vertically centered): qr_payload + primary_id."""

    QR_TWO_LINES = "qr_two_lines"
    """QR left + 2 text lines (XL primary_id + L title)."""

    QR_THREE_LINES = "qr_three_lines"
    """QR left + 3 text lines (XL primary_id + L title + S secondary[0])."""

    TEXT_ONE_LINE = "text_one_line"
    """Full-width text XL (primary_id); no QR."""

    TEXT_TWO_LINES = "text_two_lines"
    """2 text lines (XL primary_id + L title); no QR."""

    QR_WITH_LISTING = "qr_with_listing"
    """QR + N item lines (M font); overflow shows "+N"."""

    SPOOL_SWATCH = "spool_swatch"
    """Spool label Swatch (#346, #503): vendor, material bar, colour, values and a QR code, in
    the direction of its tape. Needs ``qr_payload`` and ``swatch``."""

    SPOOL_CLASSIC = "spool_classic"
    """Spool label Classic (#493): the QR code on the left at full height, the spool's lines on
    the right. Needs ``qr_payload`` and ``swatch``."""

    SPOOL_LINE = "spool_line"
    """Spool label Line (#503): the QR code and one line, ``#<id> <material> <colour>`` bold, then
    the vendor and the temperatures. P-touch 3.5, 6 and 9 mm. Needs ``qr_payload`` and
    ``swatch``."""

    SPOOL_TWO_LINES = "spool_two_lines"
    """Spool label Two lines (#503): the QR code, ``#<id>  <material> <colour>`` bold, below it the
    vendor and the temperatures. P-touch 9 mm only. Needs ``qr_payload`` and ``swatch``."""

    SPOOL_BASIC = "spool_basic"
    """Spool label for a spool without spool data (#503): the QR code, ``#<id>`` and the spool's
    name, as ``qr_two_lines`` draws them. Every medium. Needs ``qr_payload``, ``primary_id`` and
    ``title``."""

    SPOOL_TOWER = "spool_tower"
    """Spool label Tower (#493): the QR code on top, the spool's lines centred below it.
    Needs ``qr_payload`` and ``swatch``."""


def is_spool_label(content_type: ContentType) -> bool:
    """Whether ``content_type`` is one of the three spool label values."""
    return spool_kind(content_type) is not None


def spool_kind(content_type: ContentType) -> SpoolKind | None:
    """The spool layout of ``content_type``; ``None`` for every other content type.

    The match has no wildcard branch on purpose: a new ``ContentType`` member without a case
    fails ``mypy --strict`` ("missing return statement"), so a consumer cannot forget it.
    """
    match content_type:
        case ContentType.SPOOL_CLASSIC:
            return "classic"
        case ContentType.SPOOL_SWATCH:
            return "swatch"
        case ContentType.SPOOL_TOWER:
            return "tower"
        case ContentType.SPOOL_LINE:
            return "line"
        case ContentType.SPOOL_TWO_LINES:
            return "two_lines"
        case ContentType.SPOOL_BASIC:
            return "basic"
        case (
            ContentType.QR_ONLY
            | ContentType.QR_ONE_LINE
            | ContentType.QR_TWO_LINES
            | ContentType.QR_THREE_LINES
            | ContentType.TEXT_ONE_LINE
            | ContentType.TEXT_TWO_LINES
            | ContentType.QR_WITH_LISTING
        ):
            return None


def has_qr(content_type: ContentType) -> bool:
    """Whether ``content_type`` draws a QR code (every ``qr_*`` type and the spool labels)."""
    return content_type.value.startswith("qr_") or is_spool_label(content_type)
