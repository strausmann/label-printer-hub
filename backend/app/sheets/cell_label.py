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

from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.sheets.cell_render import DEFAULT_CELL_RENDERER, map_content_type
from app.sheets.errors import CellLabelTooLargeError
from app.sheets.text import sanitise_text

CELL_LABEL_MAX_BYTES: Final = 4096
"""The largest stored label per cell, as compact UTF-8 JSON (design 8.1)."""

PREVIEW_DPI: Final = 300
"""The resolution of a cell preview: the cell's content box at this dpi."""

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
) -> dict[str, Any]:
    """The label stored on a cell for an item asking for ``content_type`` on a type with
    ``allow_qr``: the content type the cell draws, the label data as the job draws it, the
    layout."""
    requested = ContentType(content_type)
    drawn, mapped = map_content_type(requested, allow_qr)
    return {
        "source": source,
        "ref": ref,
        "purpose": purpose,
        "content_type": drawn.value,
        "label_data": label_data,
        "layout": {"requested_content_type": requested.value, "mapped": mapped},
    }


def label_bytes(record: dict[str, Any]) -> int:
    """The size of ``record`` as compact UTF-8 JSON, the form the bound counts."""
    text = json.dumps(record, separators=(",", ":"), ensure_ascii=False)
    return len(text.encode("utf-8"))


def check_size(record: dict[str, Any], index: int) -> None:
    """Refuse the item ``index`` whose stored label would exceed the bound (422)."""
    if label_bytes(record) > CELL_LABEL_MAX_BYTES:
        raise CellLabelTooLargeError(index, CELL_LABEL_MAX_BYTES)


def _text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    try:
        return sanitise_text(value[: 4 * SUMMARY_MAX], max_len=4 * SUMMARY_MAX)[:SUMMARY_MAX]
    except ValueError:
        return ""


def summary_of(label: dict[str, Any] | None) -> tuple[str, str] | None:
    """``(first line, content type)`` of a stored label, ``None`` without one.

    The first line is what the renderer draws first: the primary id, else the title (a swatch
    label: the spool's title). Never the QR payload.
    """
    if not isinstance(label, dict):
        return None
    data = label.get("label_data")
    data = data if isinstance(data, dict) else {}
    swatch = data.get("swatch")
    swatch_title = swatch.get("title") if isinstance(swatch, dict) else None
    first = next(
        (t for t in map(_text, (data.get("primary_id"), data.get("title"), swatch_title)) if t),
        "",
    )
    content_type = label.get("content_type")
    return first, content_type if isinstance(content_type, str) else ""


def render_cell_preview(
    label_data: dict[str, Any], content_type: str, box_w_mm: float, box_h_mm: float
) -> bytes:
    """The stored label drawn into the cell's content box at :data:`PREVIEW_DPI`, as a PNG.

    CPU work: the route runs it under the render slots, never on the event loop. The caller
    passes the label data a viewer may see (the QR payload already chosen for them).
    """
    image = DEFAULT_CELL_RENDERER.render(
        box_w_mm=box_w_mm,
        box_h_mm=box_h_mm,
        dpi=PREVIEW_DPI,
        content_type=ContentType(content_type),
        data=LabelData.model_validate(label_data),
    ).image
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()
