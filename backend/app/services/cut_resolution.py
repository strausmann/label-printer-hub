# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one place that decides whether a tape print gets a half cut (D39, ADR 0035).

Every route that submits tape labels calls :func:`resolve_half_cut`; none decides on its own.
A stored job keeps the value resolved at submit time, so a retry or a reprint is never decided
again from the printer's current setting.
"""

from __future__ import annotations

from typing import Any


def backend_half_cut_supported(backend: Any) -> bool:
    """Whether *backend* has a half cutter (``half_cut_supported``; a backend without it: no)."""
    return bool(getattr(backend, "half_cut_supported", False))


def resolve_half_cut(  # D39
    requested: bool | None,
    *,
    printer_default: bool,
    backend_supports: bool,
    labels: int,
) -> bool:
    """The half cut of a print of *labels* labels.

    Precedence: an explicit *requested* value, else the printer's "Half cut by default"
    (*printer_default*), else a full cut. Never a half cut on a backend without a half cutter.
    The printer's default cuts between labels, so it needs a neighbour: a lone label (*labels*
    below 2) is cut fully and not left attached to the roll. An explicit value is taken as asked.
    """
    if not backend_supports:
        return False
    if requested is not None:
        return requested
    return bool(printer_default) and labels > 1
