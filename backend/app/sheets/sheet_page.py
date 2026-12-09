# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ``sheet_page`` payload and its renderers (spec 10.2, 11.4, 12.4 and 13).

The margin ID sits in one of four bands (top, bottom, right or left of the grid); the planner
chooses the band and the payload stores it, the renderers only draw it (OC-50).

``SheetPageDetail`` is stored in ``PagePayload.detail``. It carries everything the page needs:
the geometry of the sheet's pinned type version (never re-read), the cells with their mapped
content type and label data, the ID cell and the margin ID. ``render_sheet_page`` is a pure
function of the payload: it reads no database and no clock, so the same payload always gives the
same bytes.

Field names other code reads from stored jobs: ``sheet_id`` (compared as a string) and
``margin_id`` (truthy when the page carries the margin ID) are read by
``reservation.margin_id_in_flight``. Task 8 asserts the ID cell on ``id_cell.content_type`` and
``id_cell.label_data.qr_payload``, because a PDF cannot tell a QR image from text.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Final, Literal
from uuid import UUID

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydantic import BaseModel, ConfigDict, model_validator

from app.page_render.pdf import (
    PageImage,
    PageText,
    resolve_font_path,
    text_width_mm,
    write_pdf,
)
from app.page_render.transform import PT_PER_MM
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.services.fonts import load_truetype
from app.services.page_jobs import PagePayload, snapshot_to_deviation
from app.sheets.cell_render import (
    DEFAULT_CELL_RENDERER,
    PREVIEW_QR_MASK,
    BoxHmm,
    CellImage,
    CellRenderer,
    build_qr,
    build_qr_preview,
    content_box,
    qr_edge_px,
)
from app.sheets.geometry import Geometry, cell_count, remaining_margins
from app.sheets.planner import (
    _CAP_EM,
    MARGIN_TEXT_GAP_HMM,
    MARGIN_TEXT_MAX_PT,
    MARGIN_TEXT_MIN_PT,
    SAFETY_HMM,
    FeedMarkPlacement,
    MarginBand,
    MarginContent,
    MarginCorner,
    MarginPlacement,
    feed_mark_box,
    margin_qr_allowed,
    margin_text_start_pt,
)

__all__ = [
    "PREVIEW_DPI",
    "FeedMarkPayload",
    "MarginIdPayload",
    "MarginRect",
    "SheetCellPayload",
    "SheetPageDetail",
    "feed_mark_payload",
    "margin_id_payload",
    "margin_rect_of",
    "printed_margin_rect",
    "printed_mark_rect",
    "render_preview_png",
    "render_sheet_page",
]

PREVIEW_DPI: Final = 150
_MAX_PT: Final = MARGIN_TEXT_MAX_PT
_MIN_PT: Final = MARGIN_TEXT_MIN_PT


@lru_cache(maxsize=16)
def _preview_font(size_px: float) -> ImageFont.FreeTypeFont:
    """The bundled font at a fractional pixel size for the margin ID and the feed mark, read
    from disk once per size instead of on every preview (T11 M4). The few sizes in use are
    fixed by the layout, so the cache stays small."""
    return load_truetype(str(resolve_font_path()), size_px)


class SheetCellPayload(BaseModel):
    """One label on the page: the cell, the content type to draw (already mapped) and its data.

    Unknown keys are ignored, like ``SheetPageDetail``: a job stored by a later version still
    renders after a rollback."""

    model_config = ConfigDict(extra="ignore")

    cell: int
    content_type: ContentType
    label_data: dict[str, Any]
    mapped: bool
    # What the cell's record keeping holds (source, purpose, ref), kept so that the retry of a
    # failed job re-reserves the cell with the same record. Absent in a payload stored before.
    source: str | None = None
    purpose: str | None = None
    ref: str | None = None
    # #248: the content type the item asked for, before ``content_type`` was mapped for the
    # sheet type; a retry stores it with the cell's label. Absent in a payload stored before
    # 1.8.0 (the retry then takes ``content_type``); 1.7.x ignores it (ADR 0034).
    requested_content_type: ContentType | None = None
    # #503: the spool layout asked for when it fell back to ``spool_basic`` (no spool data); a retry
    # stores it with the cell's label again. 1.7.x ignores it.
    content_type_fallback: dict[str, str] | None = None


class MarginIdPayload(BaseModel):
    """The sheet ID in a margin band; ``qr_payload`` is set only if the QR fits (OC-16).

    ``usable_hmm`` is the usable size of the band (at most 20 mm). A payload stored without
    ``band`` and ``corner`` is a top-band payload and renders exactly as before (OC-50)."""

    model_config = ConfigDict(extra="forbid")

    text: str
    qr_payload: str | None = None
    usable_hmm: int
    band: MarginBand = "top"
    corner: MarginCorner = "top_left"
    qr_allowed: bool | None = None
    """The one decision, taken at the job's render dpi when the payload is built (T4-2).
    ``None`` only in payloads stored before the flag existed: the rule is then evaluated at
    render dpi."""
    text_end_hmm: int | None = None
    """Top band only: the ID text ends here instead of at the grid's right end, because the
    feed-direction mark sits beyond it (spec 10.2a). ``None`` in payloads stored before."""

    def draws_qr(self, render_dpi: int) -> bool:
        """Whether the margin carries a QR; the stored flag wins, the rule is the fallback."""
        if not self.qr_payload:
            return False
        if self.qr_allowed is not None:
            return self.qr_allowed
        return margin_qr_allowed(self.usable_hmm, self.qr_payload, render_dpi)


def margin_id_payload(
    text: str,
    qr_payload: str | None,
    placement: MarginPlacement,
    *,
    text_end_hmm: int | None = None,
) -> MarginIdPayload:
    """Builds the margin ID from the planner's decision; the QR rule is not evaluated again.

    ``qr_payload`` is ``margin.scan_payload(code)``, the string the planner decided on.
    ``text_end_hmm`` is ``feed_mark.x_hmm - MARGIN_TEXT_GAP_HMM`` when the mark shares the top
    band, else ``None``.
    """
    allowed = placement.qr and bool(qr_payload)
    return MarginIdPayload(
        text=text,
        qr_payload=qr_payload if allowed else None,
        usable_hmm=placement.depth_hmm,
        band=placement.band,
        corner=placement.corner,
        qr_allowed=allowed,
        text_end_hmm=text_end_hmm,
    )


class FeedMarkPayload(BaseModel):
    """The feed-direction mark as decided in the reservation (spec 10.2a, OC-57).

    The text is stored with it, so a later change of the hub language changes nothing about a
    stored job. ``x_hmm`` is the left end of the text. The renderers draw exactly this and never
    place it again."""

    model_config = ConfigDict(extra="forbid")

    text: str
    x_hmm: int
    baseline_y_hmm: int
    size_pt: float
    band: Literal["top"] = "top"
    anchor: Literal["top_right"] = "top_right"


class MarginRect(BaseModel):
    """Where the margin ID was placed on the page (#246, spec S2), in hmm, page coordinates.

    A top or bottom band's rectangle is the ID's length wide and its depth high; a side band's
    is its depth wide. ``content`` is what is drawn: QR, code and type; QR and code; or the text
    alone (``code``). Stored in ``SheetPageDetail.margin_id_rect``, never in ``MarginIdPayload``
    (1.7.1 refuses unknown keys there, ADR 0034)."""

    model_config = ConfigDict(extra="ignore")

    x_hmm: int
    y_hmm: int
    w_hmm: int
    h_hmm: int
    content: MarginContent


def margin_rect_of(placement: MarginPlacement) -> MarginRect:
    r = placement.rect
    return MarginRect(x_hmm=r.x, y_hmm=r.y, w_hmm=r.w, h_hmm=r.h, content=placement.content)


def printed_margin_rect(detail: Any) -> dict[str, int] | None:
    """Where the margin code of a stored ``sheet_page`` detail sits on the page (#246).

    The stored ``margin_id_rect``; a page stored by 1.7.x has none, then the box of its band rule
    (``legacy_margin_box``). ``None`` when the page carries no margin code or the parts are not
    readable. Reads only ``margin_id``, ``margin_id_rect`` and ``geometry``, so the small
    projection of in-flight pages (``repositories.sheets._carrier_rows``) answers as a full
    detail does."""
    from app.sheets.planner import legacy_margin_box

    if not isinstance(detail, dict) or not detail.get("margin_id"):
        return None
    try:
        m = MarginIdPayload.model_validate(detail["margin_id"])
        stored = detail.get("margin_id_rect")
        if stored is not None:
            r = MarginRect.model_validate(stored)
            return {"x": r.x_hmm, "y": r.y_hmm, "w": r.w_hmm, "h": r.h_hmm}
        geometry = Geometry(**detail["geometry"])
    except (ValueError, TypeError, KeyError):
        return None
    box = legacy_margin_box(geometry, m.band, m.usable_hmm, text_end_hmm=m.text_end_hmm)
    return {"x": box.x, "y": box.y, "w": box.w, "h": box.h}


def printed_mark_rect(detail: Any) -> dict[str, int] | None:
    """Where the feed mark of a stored ``sheet_page`` detail sits (#246): from its ``x_hmm`` (the
    stored decision, whichever end it took) the text's width, over the top band down to 1 mm
    before the grid; for a mark in the bottom band (``feed_mark_end`` ``bottom``) the box of its
    text (``feed_mark_box``). ``None`` when the page carries no mark or the parts are not
    readable. Reads only ``feed_mark``, ``feed_mark_end`` and ``geometry`` (see
    ``printed_margin_rect``)."""
    if not isinstance(detail, dict) or not detail.get("feed_mark"):
        return None
    try:
        f = FeedMarkPayload.model_validate(detail["feed_mark"])
        top = int(detail["geometry"]["margin_top"]) - SAFETY_HMM
    except (ValueError, TypeError, KeyError):
        return None
    width = round(text_width_mm(f.text, f.size_pt) * 100)
    if detail.get("feed_mark_end") == "bottom":
        box = feed_mark_box(f.x_hmm, f.baseline_y_hmm, f.size_pt, width)
        return {"x": box.x, "y": box.y, "w": box.w, "h": box.h}
    return {"x": f.x_hmm, "y": 0, "w": width, "h": max(top, 0)}


def merged_margin_rect(stored: Any, new: dict[str, int]) -> dict[str, Any]:
    """``Sheet.margin_id_rect`` after a margin code printed at ``new`` (#246, review round 5).

    A reprint adds a second code to the sheet, the first one stays printed: ``new`` becomes the
    rectangle, every earlier one is kept under ``earlier`` (deduplicated, at most
    ``MAX_EARLIER_RECTS``), so a later feed mark keeps clear of all of them. Calling it again
    with the same ``new`` changes nothing."""
    keys = ("x", "y", "w", "h")
    earlier: list[dict[str, int]] = []
    if isinstance(stored, dict):
        for r in [*(stored.get("earlier") or []), {k: stored.get(k) for k in keys}]:
            if isinstance(r, dict) and all(isinstance(r.get(k), int) for k in keys):
                box = {k: int(r[k]) for k in keys}
                if box != new and box not in earlier:
                    earlier.append(box)
    out: dict[str, Any] = dict(new)
    if earlier:
        out["earlier"] = earlier[-MAX_EARLIER_RECTS:]
    return out


MAX_EARLIER_RECTS: Final = 8
"""How many earlier margin-code rectangles a sheet keeps (``merged_margin_rect``)."""


def feed_mark_payload(p: FeedMarkPlacement) -> FeedMarkPayload:
    """The payload of the planner's decision; copies the text, nothing reads the language."""
    return FeedMarkPayload(
        text=p.text, x_hmm=p.x_hmm, baseline_y_hmm=p.baseline_y_hmm, size_pt=p.size_pt
    )


class SheetPageDetail(BaseModel):
    """``PagePayload.detail`` of a ``sheet_page`` job.

    Unknown keys are ignored so a job stored by a later version still renders; cell numbers
    are checked against the pinned geometry when the payload is built.
    """

    model_config = ConfigDict(extra="ignore")

    sheet_id: UUID
    sheet_code: str | None
    type_key: str
    type_version_id: UUID
    geometry: dict[str, Any]
    allow_qr: bool
    cells: list[SheetCellPayload]
    id_cell: SheetCellPayload | None = None
    margin_id: MarginIdPayload | None = None
    feed_mark: FeedMarkPayload | None = None
    job_summary: dict[str, Any]
    # #246, spec S2: the rectangle the plan chose for the margin ID; the renderers draw it when
    # present, else the band rule of 1.7.x (a payload stored by 1.7.x renders as before).
    margin_id_rect: MarginRect | None = None
    # Spec S15: which end of the top band the feed mark took; absent means ``top_right``. The
    # mark's payload itself is unchanged (``x_hmm`` carries the position).
    feed_mark_end: Literal["top_right", "top_left", "bottom"] | None = None

    @model_validator(mode="after")
    def _cells_valid(self) -> SheetPageDetail:
        total = cell_count(Geometry(**self.geometry))
        numbers = [c.cell for c in self.cells] + ([self.id_cell.cell] if self.id_cell else [])
        if len(set(numbers)) != len(numbers):
            raise ValueError("cell numbers must be unique on a page")
        if any(not 1 <= n <= total for n in numbers):
            raise ValueError(f"cell numbers must lie in 1..{total} of the pinned geometry")
        return self


@dataclass(frozen=True)
class _MarginLayout:
    qr: BoxHmm | None
    text: str
    text_x: int
    baseline_y: int
    size_pt: float
    rotation: Literal[0, 90] = 0


def _fit_margin_text(text: str, size_pt: float, room_mm: float) -> tuple[str, float]:
    """Shrink to ``_MIN_PT``, then shorten with an ellipsis; never wider than ``room_mm``.

    Returns an empty text when not even the ellipsis fits: nothing is drawn then."""
    size = size_pt
    while size > _MIN_PT and text_width_mm(text, size) > room_mm:
        size -= 0.5
    size = max(size, _MIN_PT)
    if text_width_mm(text, size) <= room_mm:
        return text, size
    if text_width_mm("…", size) > room_mm:
        return "", size
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if text_width_mm(text[:mid].rstrip() + "…", size) <= room_mm:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…", size


def _rect_layout(margin: MarginIdPayload, rect: MarginRect, *, with_qr: bool) -> _MarginLayout:
    """The margin ID inside its stored rectangle (#246): the QR at the rectangle's start, the
    text after it up to the rectangle's end, centred across it."""
    horizontal = margin.band in ("top", "bottom")
    d = rect.h_hmm if horizontal else rect.w_hmm
    lead = d + MARGIN_TEXT_GAP_HMM if with_qr else 0
    start = margin_text_start_pt(d)
    qr = BoxHmm(rect.x_hmm, rect.y_hmm, d, d) if with_qr else None
    if horizontal:
        text_x = rect.x_hmm + lead
        text, size = _fit_margin_text(margin.text, start, (rect.x_hmm + rect.w_hmm - text_x) / 100)
        em_hmm = size / PT_PER_MM * 100
        return _MarginLayout(
            qr, text, text_x, round(rect.y_hmm + d / 2 + _CAP_EM * em_hmm / 2), size
        )
    text_y = rect.y_hmm + lead
    text, size = _fit_margin_text(margin.text, start, (rect.y_hmm + rect.h_hmm - text_y) / 100)
    em_hmm = size / PT_PER_MM * 100
    return _MarginLayout(
        qr, text, round(rect.x_hmm + d / 2 - _CAP_EM * em_hmm / 2), text_y, size, 90
    )


def _margin_layout(
    g: Geometry, margin: MarginIdPayload, *, with_qr: bool, rect: MarginRect | None = None
) -> _MarginLayout:
    """Where the margin ID goes: in its stored rectangle (#246), else by the stored band (spec
    10.2, a payload of 1.7.x).

    The band starts ``SAFETY_HMM`` outside the grid and is ``usable_hmm`` deep. A QR is a square
    of that size at the grid's start of the band; the text follows it after a gap (or starts at
    the grid edge without a QR), centred across the band. Top and bottom text runs along the
    page; right and left text is turned a quarter turn clockwise and runs down the page.
    """
    if rect is not None:
        return _rect_layout(margin, rect, with_qr=with_qr)
    d = margin.usable_hmm
    right, bottom = remaining_margins(g)
    grid_right = g.page_w - right
    grid_bottom = g.page_h - bottom
    lead = d + MARGIN_TEXT_GAP_HMM if with_qr else 0
    start = min(_MAX_PT, max(7.0, d / 100 * 1.4))
    if margin.band in ("top", "bottom"):
        top = g.margin_top - SAFETY_HMM - d if margin.band == "top" else grid_bottom + SAFETY_HMM
        qr = BoxHmm(g.margin_left, top, d, d) if with_qr else None
        text_x = g.margin_left + lead
        text_end = grid_right
        if margin.band == "top" and margin.text_end_hmm is not None:
            text_end = min(grid_right, margin.text_end_hmm)  # the feed mark follows
        text, size = _fit_margin_text(margin.text, start, (text_end - text_x) / 100)
        em_hmm = size / PT_PER_MM * 100
        return _MarginLayout(qr, text, text_x, round(top + d / 2 + _CAP_EM * em_hmm / 2), size)
    edge = grid_right + SAFETY_HMM if margin.band == "right" else g.margin_left - SAFETY_HMM - d
    qr = BoxHmm(edge, g.margin_top, d, d) if with_qr else None
    text_y = g.margin_top + lead
    text, size = _fit_margin_text(margin.text, start, (grid_bottom - text_y) / 100)
    em_hmm = size / PT_PER_MM * 100
    # Turned clockwise, the glyphs rise to the right of the baseline: the baseline is the
    # centre line minus half the cap height.
    return _MarginLayout(qr, text, round(edge + d / 2 - _CAP_EM * em_hmm / 2), text_y, size, 90)


def render_sheet_page(
    payload: PagePayload,
    renderer: CellRenderer = DEFAULT_CELL_RENDERER,
    *,
    compress: bool = True,
) -> bytes:
    """The PDF of a ``sheet_page`` payload (spec 12.4).

    Geometry comes only from the payload. Cells are drawn at their content boxes at
    ``payload.render_dpi``, the margin ID (if present) in its stored band, and the printer/tray
    correction is applied once to the whole page.
    """
    d = SheetPageDetail.model_validate(payload.detail)
    g = Geometry(**d.geometry)
    images: list[PageImage] = []
    texts: list[PageText] = []
    cells = [*d.cells, *([d.id_cell] if d.id_cell is not None else [])]
    for c in cells:
        box = content_box(g, c.cell)
        cell_image = renderer.render(
            box_w_mm=box.w / 100,
            box_h_mm=box.h / 100,
            dpi=payload.render_dpi,
            content_type=c.content_type,
            data=LabelData(**c.label_data),
        )
        images.append(PageImage(box.x, box.y, box.w, box.h, cell_image.image))
    if d.feed_mark is not None:
        f = d.feed_mark
        texts.append(PageText(f.x_hmm, f.baseline_y_hmm, f.size_pt, f.text))
    if d.margin_id is not None:
        m = d.margin_id
        qr_image: Image.Image | None = None
        if m.qr_payload and m.draws_qr(payload.render_dpi):
            edge_mm = m.usable_hmm / 100
            qr_image = build_qr(m.qr_payload, qr_edge_px(edge_mm, edge_mm, payload.render_dpi))
        lay = _margin_layout(g, m, with_qr=qr_image is not None, rect=d.margin_id_rect)
        if qr_image is not None and lay.qr is not None:
            images.append(PageImage(lay.qr.x, lay.qr.y, lay.qr.w, lay.qr.h, qr_image))
        if lay.text:  # empty: not even the ellipsis fits its room
            texts.append(PageText(lay.text_x, lay.baseline_y, lay.size_pt, lay.text, lay.rotation))
    return write_pdf(
        payload.media,
        images=images,
        texts=texts,
        correction=snapshot_to_deviation(payload.calibration),
        compress=compress,
        title=payload.job_name,
    )


def _preview_qr(payload: str, usable_hmm: int, render_dpi: int) -> Image.Image | None:
    """The margin QR at preview size: the symbol the job prints (see ``build_qr_preview``).

    ``None`` if there is no symbol after all (266-03): the preview then draws the text alone
    instead of failing; the stored QR flag says the job would draw one.
    """
    edge_mm = usable_hmm / 100
    return build_qr_preview(
        payload, edge_mm, edge_mm, render_dpi, PREVIEW_DPI, mask=PREVIEW_QR_MASK
    )


def _glyph_x_px(text: str, size_pt: float) -> list[int]:
    """The x offset in preview pixels of each glyph, from the PDF's own advances.

    The PDF advances glyph by glyph by ``pdfmetrics.stringWidth`` (unhinted, no kerning). Under
    the pinned BASIC engine Pillow rounds every advance to a whole pixel at 150 dpi, and the
    error adds up over the string (about 2 mm over a 36-glyph margin ID). Placing each glyph at
    the PDF's cumulative position keeps the error at one pixel however long the text is.
    """
    return [round(text_width_mm(text[:i], size_pt) * PREVIEW_DPI / 25.4) for i in range(len(text))]


def _draw_text_on_pdf_metrics(
    draw: ImageDraw.ImageDraw,
    origin: tuple[int, int],
    text: str,
    font: Any,
    size_pt: float,
) -> None:
    """Draw ``text`` with its baseline start at ``origin``, every glyph where the PDF puts it."""
    x0, y0 = origin
    for ch, dx in zip(text, _glyph_x_px(text, size_pt), strict=True):
        if not ch.isspace():
            draw.text((x0 + dx, y0), ch, font=font, fill=0, anchor="ls")


def _paste_turned_text(
    page: Image.Image, lay: _MarginLayout, font: Any, origin: tuple[int, int]
) -> None:
    """Draw ``lay.text`` into its own image and paste it turned a quarter turn clockwise, so
    that the text origin (its baseline start) lands on ``origin``."""
    width = round(text_width_mm(lay.text, lay.size_pt) * PREVIEW_DPI / 25.4) + 4
    height = round(font.size * 1.5)
    base = round(font.size * 1.1)  # the baseline row inside the strip
    strip = Image.new("1", (width, height), 1)
    _draw_text_on_pdf_metrics(ImageDraw.Draw(strip), (0, base), lay.text, font, lay.size_pt)
    turned = strip.transpose(Image.Transpose.ROTATE_270)  # clockwise
    # After the turn, strip (x, y) lands at (height - 1 - y, x): the baseline row becomes the
    # column ``height - 1 - base`` and the text start the row 0.
    # Only the ink is drawn: the white of the strip must never erase what is already on the page
    # (the feed-direction mark, a cell), as an opaque paste would (review of Task 5b, Minor 1).
    ink = ImageOps.invert(turned.convert("L"))
    page.paste(0, (origin[0] - (height - 1 - base), origin[1]), ink)


def render_preview_png(
    geometry: Geometry,
    cells: Sequence[tuple[int, CellImage]],
    margin: MarginIdPayload | None,
    *,
    render_dpi: int,
    feed_mark: FeedMarkPayload | None = None,
    margin_rect: MarginRect | None = None,
) -> bytes:
    """1-bit PNG of the page at 150 dpi (spec 12): only the new content, at nominal positions.

    The page size comes from ``geometry``. The preview is never calibrated. ``cells`` carry
    images rendered at ``PREVIEW_DPI`` for their content boxes. ``render_dpi`` is the job's
    resolution (the caller passes 600 if unknown, OC-26), required so a stored payload is never
    previewed at a guessed dpi (266-02); it matters only for a margin ID stored without its QR
    flag, where the rule is evaluated at that dpi, never at the preview's.
    """
    k = PREVIEW_DPI / 2540

    def px(v: float) -> int:
        return round(v * k)

    page = Image.new("1", (px(geometry.page_w), px(geometry.page_h)), 1)
    for n, cell in cells:
        box = content_box(geometry, n)
        page.paste(cell.image, (px(box.x), px(box.y)))
    if margin is not None:
        # The decision is the job's (stored flag); the preview only draws it.
        qr = (
            _preview_qr(margin.qr_payload, margin.usable_hmm, render_dpi)
            if margin.qr_payload and margin.draws_qr(render_dpi)
            else None
        )
        lay = _margin_layout(geometry, margin, with_qr=qr is not None, rect=margin_rect)
        if qr is not None and lay.qr is not None:
            page.paste(qr, (px(lay.qr.x), px(lay.qr.y)))
        # A fractional pixel size, like the feed mark: a whole-pixel size made the preview's
        # margin ID about a millimetre shorter than the PDF's (266-05).
        font = _preview_font(lay.size_pt * PREVIEW_DPI / 72)
        if not lay.text:
            pass
        elif lay.rotation == 90:
            _paste_turned_text(page, lay, font, (px(lay.text_x), px(lay.baseline_y)))
        else:
            _draw_text_on_pdf_metrics(
                ImageDraw.Draw(page),
                (px(lay.text_x), px(lay.baseline_y)),
                lay.text,
                font,
                lay.size_pt,
            )
    # Last: nothing the ID or a cell drew can cover it.
    if feed_mark is not None:
        # A fractional pixel size, so the preview mark is as wide as the PDF's (6 pt is 12.5 px).
        font = _preview_font(feed_mark.size_pt * PREVIEW_DPI / 72)
        _draw_text_on_pdf_metrics(
            ImageDraw.Draw(page),
            (px(feed_mark.x_hmm), px(feed_mark.baseline_y_hmm)),
            feed_mark.text,
            font,
            feed_mark.size_pt,
        )
    out = io.BytesIO()
    page.save(out, format="PNG")
    return out.getvalue()
