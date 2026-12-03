# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Text cleaning for the spool labels (#346, #493): what a text draws and measures as.

A label may break only at a space or at a soft hyphen (U+00AD); every other default-ignorable
code point is dropped, because the font would draw it as a box.
"""

from __future__ import annotations

import unicodedata
from typing import Final

SOFT_HYPHEN: Final = "­"

# Unicode default-ignorable code points (DerivedCoreProperties) the font would draw as boxes or
# BASIC would place wrongly. The soft hyphen is kept by ``clean_text`` (a break point) and
# dropped only where a line is drawn or measured.
_IGNORABLE_RANGES: Final = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)


def _ignorable(ch: str) -> bool:
    code = ord(ch)
    return any(lo <= code <= hi for lo, hi in _IGNORABLE_RANGES)


def clean_text(text: str) -> str:
    """NFC, default-ignorable code points dropped, soft hyphens kept (they are break points)."""
    nfc = unicodedata.normalize("NFC", text)
    return "".join(ch for ch in nfc if ch == SOFT_HYPHEN or not _ignorable(ch))


def drawable(text: str) -> str:
    """The text as it is measured and drawn: ``clean_text`` without the soft hyphens."""
    return clean_text(text).replace(SOFT_HYPHEN, "")
