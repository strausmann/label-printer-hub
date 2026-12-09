# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What was printed on a sheet cell (#248, design 8.1): the stored label, its bound, its summary
and its preview.

The reservation writes ``sheet_cells.label`` from the item it reserves the cell for: source, ref,
purpose, the content type the cell draws (already mapped for the sheet type), the **whole** label
data (``items`` and ``swatch`` included, so "Print again" can rebuild a listing or a swatch
label) and the layout (the content type asked for and whether it was mapped). Never an image.

The label is bounded to :data:`CELL_LABEL_MAX_BYTES` as compact JSON; a larger one is refused
where ``check_item_fits`` runs, before anything is reserved. One function builds the record for
the check and for the reservation, so what is checked is what is stored.
"""

from __future__ import annotations

import io
import json
from typing import Any, Final

from PIL import Image
from pydantic import ValidationError

from app.schemas.content_type import ContentType, is_spool_label
from app.schemas.label_data import LabelData
from app.sheets.cell_render import (
    DEFAULT_CELL_RENDERER,
    QrDoesNotFitError,
    box_px,
    map_content_type,
)
from app.sheets.errors import CellLabelTooLargeError
from app.sheets.text import sanitise_text

CELL_LABEL_MAX_BYTES: Final = 4096
"""The largest stored label per cell, as compact UTF-8 JSON (design 8.1)."""

PREVIEW_DPI: Final = 300
"""The resolution of a cell preview: the cell's content box at this dpi."""

FINE_DPI: Final = 600
"""The resolution a too dense code is drawn at before the preview reduces it."""

SUMMARY_MAX: Final = 120
"""The longest first line in a sheet answer's cell summary."""


def cell_label_record(
    *,
    source: str,
    purpose: str | None,
    ref: str | None,
    content_type: ContentType | str,
    label_data: dict[str, Any],
    allow_qr: bool,
    drawn: tuple[str, bool] | None = None,
    fallback: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The label stored on a cell for an item asking for ``content_type`` on a type with
    ``allow_qr``: the content type the cell draws, the label data as the job draws it, the
    layout. ``drawn`` (content type, mapped) is a retry's stored decision: it is kept instead of
    mapping again, because the retry prints the stored cells as they are."""
    requested = ContentType(content_type)
    if drawn is None:
        shown, mapped = map_content_type(requested, allow_qr)
    else:
        shown, mapped = ContentType(drawn[0]), drawn[1]
    layout: dict[str, Any] = {"requested_content_type": requested.value, "mapped": mapped}
    if fallback is not None:
        layout["content_type_fallback"] = fallback  # #503: the spool layout asked for, and why
    return {
        "source": source,
        "ref": ref,
        "purpose": purpose,
        "content_type": shown.value,
        "label_data": label_data,
        "layout": layout,
    }


def label_bytes(record: dict[str, Any]) -> int:
    """The size of ``record`` as compact UTF-8 JSON, the form the bound counts."""
    text = json.dumps(record, separators=(",", ":"), ensure_ascii=False)
    return len(text.encode("utf-8"))


def check_size(record: dict[str, Any], index: int) -> None:
    """Refuse the item ``index`` whose stored label would exceed the bound (422)."""
    if label_bytes(record) > CELL_LABEL_MAX_BYTES:
        raise CellLabelTooLargeError(index, CELL_LABEL_MAX_BYTES)


def readable(label: Any) -> dict[str, Any] | None:
    """``label`` when it is a stored label the hub can show and draw, else ``None``.

    A row written by a later or a broken version (no ``label_data`` object, label data the
    label model refuses, an unknown content type) reads as "not recorded" instead of failing.
    """
    if not isinstance(label, dict):
        return None
    data = label.get("label_data")
    content_type = label.get("content_type")
    if not isinstance(data, dict) or not isinstance(content_type, str):
        return None
    try:
        ContentType(content_type)
        LabelData.model_validate(data)
    except (ValueError, ValidationError):
        return None
    return label


def _text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    try:
        return sanitise_text(value[: 4 * SUMMARY_MAX], max_len=4 * SUMMARY_MAX)[:SUMMARY_MAX]
    except ValueError:
        return ""


def _is_spool_value(content_type: str) -> bool:
    """Whether ``content_type`` is one of the three spool label values (``spool_kind``)."""
    try:
        return is_spool_label(ContentType(content_type))
    except ValueError:
        return False


def summary_of(label: dict[str, Any] | None) -> tuple[str, str] | None:
    """``(first line, content type)`` of a stored label, ``None`` without one.

    The first line is what the renderer draws first: the primary id, else the title (a swatch
    label: the spool's title). Never the QR payload.
    """
    if not isinstance(label, dict):
        return None
    data = label.get("label_data")
    data = data if isinstance(data, dict) else {}
    content_type = label.get("content_type")
    content_type = content_type if isinstance(content_type, str) else ""
    swatch = data.get("swatch")
    if _is_spool_value(content_type) and isinstance(swatch, dict):
        # what the spool label draws first: its title, else the spool number
        title = _text(swatch.get("title"))
        return title or f"#{swatch.get('spool_id')}", content_type
    first = next((t for t in map(_text, (data.get("primary_id"), data.get("title"))) if t), "")
    return first, content_type


def _draw(
    data: LabelData, kind: ContentType, box_w_mm: float, box_h_mm: float, dpi: int
) -> Image.Image:
    return DEFAULT_CELL_RENDERER.render(
        box_w_mm=box_w_mm, box_h_mm=box_h_mm, dpi=dpi, content_type=kind, data=data
    ).image


def render_cell_preview(
    label_data: dict[str, Any], content_type: str, box_w_mm: float, box_h_mm: float
) -> bytes:
    """The stored label drawn into the cell's content box at :data:`PREVIEW_DPI`, as a PNG.

    CPU work: the route runs it under the render slots, never on the event loop. The caller
    passes the label data a viewer may see (the QR payload already chosen for them).
    """
    data = LabelData.model_validate(label_data)
    kind = ContentType(content_type)
    size = box_px(box_w_mm, box_h_mm, PREVIEW_DPI)
    image: Image.Image
    try:
        image = _draw(data, kind, box_w_mm, box_h_mm, PREVIEW_DPI)
    except QrDoesNotFitError:
        # A code printed at the job's resolution can be too dense for the preview's: draw it
        # at the finest print resolution and reduce it, so the preview is never stricter than
        # the print (Codex and Copilot on #461).
        fine = _draw(data, kind, box_w_mm, box_h_mm, FINE_DPI)
        image = fine.convert("L").resize(size, Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()
