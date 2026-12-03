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

SpoolKind = Literal["classic", "tower"]
"""The two spool label layouts: Classic (QR left) and Tower (QR on top)."""


class ContentType(StrEnum):
    """Tape-independent semantic content types for label rendering.

    ``spool_swatch`` is deprecated: it is still accepted and means ``spool_classic``; new
    clients send ``spool_classic`` or ``spool_tower`` (ADR 0051).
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
    """Deprecated: the swatch-style spool label of #346. Still accepted; it prints as
    ``spool_classic`` (ADR 0051). Needs ``qr_payload`` and ``swatch``."""

    SPOOL_CLASSIC = "spool_classic"
    """Spool label Classic (#493): the QR code on the left at full height, the spool's lines on
    the right. Needs ``qr_payload`` and ``swatch``."""

    SPOOL_TOWER = "spool_tower"
    """Spool label Tower (#493): the QR code on top, the spool's lines centred below it.
    Needs ``qr_payload`` and ``swatch``."""


def canonical(content_type: ContentType) -> ContentType:
    """``content_type`` with the deprecated ``spool_swatch`` replaced by ``spool_classic``."""
    return ContentType.SPOOL_CLASSIC if content_type is ContentType.SPOOL_SWATCH else content_type


def is_spool_label(content_type: ContentType) -> bool:
    """Whether ``content_type`` is one of the three spool label values."""
    return spool_kind(content_type) is not None


def spool_kind(content_type: ContentType) -> SpoolKind | None:
    """The spool layout of ``content_type``; ``None`` for every other content type.

    The match has no wildcard branch on purpose: a new ``ContentType`` member without a case
    fails ``mypy --strict`` ("missing return statement"), so a consumer cannot forget it.
    """
    match canonical(content_type):
        case ContentType.SPOOL_CLASSIC | ContentType.SPOOL_SWATCH:
            return "classic"  # SPOOL_SWATCH never gets here (canonical); the case keeps it listed
        case ContentType.SPOOL_TOWER:
            return "tower"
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
