# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The one check every tape route makes: the printer must print tape.

A page printer (backend ``ipp``) prints sheets, never tape labels. A route that hands a tape label
to a printer calls :func:`require_tape_printer` first and answers 409 ``media_kind_mismatch``
when the printer is a page printer: the batch route, the default-printer print route, the batch
run routes (``continue`` and ``reprint``) and the retry of a tape job. The print queue refuses it
too (``PrintQueue._require_tape``), so a route that forgot this call fails late with the same code
or not at all; the queue is the second line, this is the first.
"""

from __future__ import annotations

from app.models.printer import Printer, is_page_printer
from app.sheets.errors import MediaKindMismatchError


def require_tape_printer(printer: Printer) -> None:
    """Raise :class:`MediaKindMismatchError` (409 ``media_kind_mismatch``) for a page printer."""
    if is_page_printer(printer):
        raise MediaKindMismatchError()


def require_tape_printer_http(printer: Printer) -> None:
    """:func:`require_tape_printer` as the route answer: ``HTTPException`` 409, error envelope
    under ``detail`` (the shape of the batch route)."""
    try:
        require_tape_printer(printer)
    except MediaKindMismatchError as exc:
        raise exc.to_http() from None
