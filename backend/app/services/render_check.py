# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Cart pre-check (#285): would these items print on this tape and layout?

Each distinct item (app, identifier, content type) is looked up and drawn once; a failure
belongs to the item and never fails the request. Error messages are fixed: the exception text
of a lookup can carry the integration's address or its upstream's answer (CWE-209).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable
from typing import Protocol

from app.integrations.links import bound_settings, printed_label
from app.printer_backends.exceptions import (
    ContentTypeDataMismatchError,
    QrPayloadTooLongError,
    UnsupportedTapeError,
)
from app.schemas.content_type import ContentType, is_spool_label
from app.schemas.label_data import LabelData
from app.schemas.render_check import (
    RenderCheckItem,
    RenderCheckRequest,
    RenderCheckResponse,
    RenderCheckResult,
)
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.errors import (
    LOOKUP_TIMEOUT_CODE,
    LOOKUP_TIMEOUT_MESSAGE,
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
)
from app.services.layout_engine import LayoutEngine
from app.services.lookup_gate import BatchDeadline, lookup_gate
from app.services.lookup_service import LookupFailedError, UnknownAppError
from app.services.print_service import content_type_for_data
from app.services.ql_layout import resolve_layout
from app.services.spool_label.orientation import SPOOL_QL_DOTS

_log = logging.getLogger(__name__)

_Key = tuple[str, str, ContentType]
# (code, message, detail) of a failed item; None for an item that fits.
_Verdict = tuple[str, str, dict[str, object] | None] | None


class _Lookups(Protocol):
    def lookup(self, source_app: str, identifier: str) -> Awaitable[LabelData]: ...


def _key(item: RenderCheckItem) -> _Key:
    return (item.lookup.app, item.lookup.identifier, item.content_type)


def distinct_lookup_count(request: RenderCheckRequest) -> int:
    """How many integration lookups the request costs: one per distinct item."""
    return len({_key(item) for item in request.items})


def validate_layout(request: RenderCheckRequest) -> None:
    """Raise ``UnsupportedTapeError`` when the tape width or orientation is not available.

    A cart with spool labels on one of their own DK widths (``SPOOL_QL_DOTS``, #346) is checked
    item by item instead: the spool labels pass, every other label gets an ``unsupported_tape``
    verdict that says only the spool label prints there.
    """
    if request.tape_mm in SPOOL_QL_DOTS and any(
        is_spool_label(item.content_type) for item in request.items
    ):
        return
    if request.tape_mm not in TAPE_GEOMETRY:
        raise UnsupportedTapeError(tape_mm=request.tape_mm)
    resolve_layout(request.tape_mm, request.orientation, request.layout_preset, None)


async def check_items(request: RenderCheckRequest, lookups: _Lookups) -> RenderCheckResponse:
    """One verdict per request item, in request order.

    Raises:
        UnsupportedTapeError: the tape width or the orientation is not available. Checked
            before the first lookup, so a request that cannot succeed costs the integrations
            nothing.
    """
    validate_layout(request)

    engine = LayoutEngine()
    gate = lookup_gate()
    deadline = BatchDeadline()  # one deadline over every lookup of the request (#405)

    async def _gated(app: str, identifier: str) -> LabelData:
        async with gate:
            found = await lookups.lookup(app, identifier)
        # ADR 0033: checked with the code a print carries (it can be longer than the internal one).
        return printed_label(app, identifier, found, bound_settings())

    async def _checked(key: _Key) -> _Verdict:
        app, identifier, content_type = key
        try:
            data = await deadline.run(_gated(app, identifier))
        except LookupDeadlineError:
            return (LOOKUP_TIMEOUT_CODE, LOOKUP_TIMEOUT_MESSAGE, None)
        except UnknownAppError:  # before LookupFailedError: it is the subclass
            return ("integration_unknown_app", "The requested integration is not available.", None)
        except LookupFailedError:
            return (
                "integration_lookup_failed",
                "The integration failed or could not be reached.",
                None,
            )
        except AppLookupNotFoundError:
            return (
                "integration_item_not_found",
                "The integration has no item with this identifier.",
                None,
            )
        except IntegrationNotConfiguredError:
            return (
                "integration_not_configured",
                "The requested integration is not configured.",
                None,
            )
        # The print draws a spool without spool data as spool_basic (#503): the check says the same.
        content_type, _ = content_type_for_data(content_type, data, from_lookup=True)
        try:
            await asyncio.to_thread(
                engine.render,
                request.tape_mm,
                content_type,
                data,
                orientation=request.orientation,
                preset=request.layout_preset,
            )
        except ContentTypeDataMismatchError as exc:
            return (
                "content_type_data_mismatch",
                "The label data is missing fields required for the selected content type.",
                {"missing_fields": list(exc.missing_fields)},
            )
        except QrPayloadTooLongError as exc:
            return (
                "qr_payload_too_long",
                "The QR payload does not fit the fixed QR code of this tape.",
                {"length": exc.length, "max_bytes": exc.max_bytes},
            )
        except UnsupportedTapeError as exc:
            only_swatch = exc.tape_mm in SPOOL_QL_DOTS and exc.tape_mm not in TAPE_GEOMETRY
            if not is_spool_label(content_type) and only_swatch:
                # #346: a DK width only the spool label has (until #258).
                return (
                    "unsupported_tape",
                    f"Only the spool label prints on {exc.tape_mm} mm tape; this layout needs "
                    "62 mm tape.",
                    {"tape_mm": exc.tape_mm, "spool_label_only": True, "layout": "spool_classic"},
                )
            # #346: a layout of one tape width checked on another.
            detail: dict[str, object] = {"tape_mm": exc.tape_mm}
            if exc.layout is not None:
                detail["layout"] = exc.layout  # #493: the spool layout this tape does not carry
            return ("unsupported_tape", "This layout is not available for this tape.", detail)
        return None

    async def _verdict(key: _Key) -> _Verdict:
        # Whatever else goes wrong in one item stays that item's verdict: an exception that
        # escaped would leave the sibling lookups running and holding the shared bound.
        try:
            return await _checked(key)
        except Exception as exc:
            # The type at ERROR, the traceback at DEBUG only: an unexpected exception's text and
            # its chained causes may quote label data (review M-2, like grocy_sheet._fail).
            _log.error("render check failed unexpectedly (%s)", type(exc).__name__)
            _log.debug("render check failure", exc_info=exc)
            return ("render_failed", "The label could not be drawn.", None)

    distinct = list(dict.fromkeys(_key(item) for item in request.items))
    verdicts = dict(
        zip(distinct, await asyncio.gather(*[_verdict(k) for k in distinct]), strict=True)
    )

    results: list[RenderCheckResult] = []
    for index, item in enumerate(request.items):
        verdict = verdicts[_key(item)]
        if verdict is None:
            results.append(RenderCheckResult(index=index, ok=True))
        else:
            code, message, detail = verdict
            results.append(
                RenderCheckResult(
                    index=index,
                    ok=False,
                    error_code=code,
                    error_message=message,
                    error_detail=detail,
                )
            )
    return RenderCheckResponse(results=results)
