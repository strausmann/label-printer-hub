# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Classic and Tower spool labels in sheet cells (#493)."""

from __future__ import annotations

from typing import Any

import pytest
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.services.spool_label.draw import render_spool_label
from app.sheets import cell_render, print_service
from app.sheets.cell_label import summary_of
from app.sheets.cell_render import (
    DEFAULT_CELL_RENDERER,
    SHEET_TOWER_TURN,
    content_box,
    map_content_type,
    sheet_min_module_px,
)
from app.sheets.errors import ItemContentMismatchError
from app.sheets.print_service import ResolvedItem, check_item_fits
from app.sheets.reservation import ItemMeta
from PIL import Image

from tests.helpers.spool_label import SAMPLE_URL, SAMPLES, decode, ink_bbox, qr_bbox, spool
from tests.helpers.spool_swatch import seed_box, seed_geometry

L7160 = "herma-4103"  # 63.5 x 38.1 mm, content box 61.5 x 36.1 mm
SMALLEST = "avery-5167"  # content box 41.5 x 9.7 mm
KINDS = (ContentType.SPOOL_CLASSIC, ContentType.SPOOL_TOWER)


def _label(payload: str = SAMPLE_URL, swatch: Any = None) -> LabelData:
    return LabelData(source_app="spoolman", qr_payload=payload, swatch=swatch or spool())


def _cell(key: str, ct: ContentType, dpi: int = 300, label: LabelData | None = None) -> Image.Image:
    w, h = seed_box(key)
    return DEFAULT_CELL_RENDERER.render(
        box_w_mm=w / 100,
        box_h_mm=h / 100,
        dpi=dpi,
        content_type=ct,
        data=label or _label(),
    ).image


@pytest.mark.parametrize("dpi", [300, 600])
@pytest.mark.parametrize("ct", KINDS)
def test_sheet_classic_and_tower_qr_decode(ct: ContentType, dpi: int) -> None:
    for make in SAMPLES:
        assert decode(_cell(L7160, ct, dpi, _label(swatch=make()))) == [SAMPLE_URL]


def test_sheet_classic_decodes_in_the_smallest_supported_cell() -> None:
    assert decode(_cell(SMALLEST, ContentType.SPOOL_CLASSIC)) == [SAMPLE_URL]


def test_sheet_cell_has_the_size_of_the_box() -> None:
    w, h = seed_box(L7160)
    for ct in KINDS:
        assert _cell(L7160, ct).size == (round(w / 2540 * 300), round(h / 2540 * 300))


def test_sheet_tower_is_turned_like_the_mockup() -> None:
    """``png/sheet-light.png``: the Tower's QR code sits at the left edge and the text block to
    its right (content turned 90 degrees counter-clockwise); one named constant says how."""
    assert SHEET_TOWER_TURN == Image.Transpose.ROTATE_90
    image = _cell(L7160, ContentType.SPOOL_TOWER)
    x0, y0, x1, y1 = qr_bbox(image)
    assert x1 < image.width / 2  # the QR code is on the left
    ink = ink_bbox(image)
    assert ink is not None and ink[0] == x0  # and it is the first ink from the left
    text = ink_bbox(image.crop((x1, 0, image.width, image.height)))
    assert text is not None and text[0] > 0  # the text block is to the right of it
    assert abs((y0 + y1 - 1) / 2 - (image.height - 1) / 2) <= 2  # centred between top and bottom
    # the cell is exactly the upright Tower turned that way
    w, h = seed_box(L7160)
    upright = render_spool_label(
        spool(),
        SAMPLE_URL,
        "tower",
        image.height,
        image.width,
        300,
        min_module_px=sheet_min_module_px(300),
        sheet=True,
    )[0]
    assert image.tobytes() == upright.transpose(SHEET_TOWER_TURN).tobytes()
    assert (w, h) == (6150, 3610)


@pytest.mark.parametrize("ct", KINDS)
@pytest.mark.parametrize("make", SAMPLES)
def test_sheet_no_ink_outside_cell_and_text_clear_of_qr(ct: ContentType, make: Any) -> None:
    image = _cell(L7160, ct, 300, _label(swatch=make()))
    box = ink_bbox(image)
    assert box is not None
    assert box[0] >= 1 and box[1] >= 1 and box[2] <= image.width - 1 and box[3] <= image.height - 1
    x0, _, x1, _ = qr_bbox(image)
    module = (x1 - x0) // 29
    right = ink_bbox(image.crop((x1, 0, image.width, image.height)))
    assert right is not None and right[0] >= 2 * module


def test_type_without_qr_maps_to_text_two_lines() -> None:
    for ct in (ContentType.SPOOL_SWATCH, *KINDS):
        assert map_content_type(ct, allow_qr=False) == (ContentType.TEXT_TWO_LINES, True)
        assert map_content_type(ct, allow_qr=True) == (ct, False)


def test_map_content_type_spool_swatch_equals_classic() -> None:
    assert map_content_type(ContentType.SPOOL_SWATCH, allow_qr=False) == map_content_type(
        ContentType.SPOOL_CLASSIC, allow_qr=False
    )


def test_cell_render_spool_swatch_is_not_classic() -> None:
    swatch = _cell(L7160, ContentType.SPOOL_SWATCH)
    assert swatch.tobytes() != _cell(L7160, ContentType.SPOOL_CLASSIC).tobytes()
    assert swatch.tobytes() != _cell(L7160, ContentType.SPOOL_TOWER).tobytes()


def test_summary_of_for_all_three_spool_values() -> None:
    for value in ("spool_swatch", "spool_classic", "spool_tower"):
        label = {
            "content_type": value,
            "label_data": {
                "source_app": "spoolman",
                "qr_payload": SAMPLE_URL,
                "swatch": spool(title="PETG-CF").model_dump(mode="json"),
            },
        }
        assert summary_of(label) == ("PETG-CF", value)
        label["label_data"]["swatch"] = spool().model_dump(mode="json")  # type: ignore[index]
        assert summary_of(label) == ("#49", value)


def test_spool_cell_passes_the_mask_through(monkeypatch: pytest.MonkeyPatch) -> None:
    masks: list[Any] = []
    original = cell_render.render_spool_label

    def spy(*args: Any, **kw: Any) -> Any:
        masks.append(kw.get("qr_mask"))
        return original(*args, **kw)

    monkeypatch.setattr(cell_render, "render_spool_label", spy)
    w, h = seed_box(L7160)
    for ct in KINDS:
        for mask in (None, 0):
            DEFAULT_CELL_RENDERER.render(
                box_w_mm=w / 100,
                box_h_mm=h / 100,
                dpi=300,
                content_type=ct,
                data=_label(),
                qr_mask=mask,
            )
    assert masks == [None, 0, None, 0]


def _resolved(label: LabelData, ct: ContentType = ContentType.SPOOL_CLASSIC) -> ResolvedItem:
    return ResolvedItem(
        label=label,
        content_type=ct,
        meta=ItemMeta(source="spoolman", purpose="p", ref=None),
        lookup=None,
    )


def test_check_item_fits_refuses_a_qr_that_does_not_fit_the_box() -> None:
    g = seed_geometry(L7160)
    for ct in KINDS:
        check_item_fits(
            _resolved(_label(), ct), 0, allow_qr=True, geometry=g, cell=1, render_dpi=300
        )
        payload = "https://x.example/" + "a" * 2400
        with pytest.raises(ItemContentMismatchError) as exc:
            check_item_fits(
                _resolved(_label(payload), ct), 0, allow_qr=True, geometry=g, cell=1, render_dpi=300
            )
        assert exc.value.detail == {"item_index": 0, "missing_fields": ["qr_payload"]}


@pytest.mark.parametrize(
    "key", [L7160, SMALLEST, "avery-zweckform-l4737rev", "avery-zweckform-l4736rev"]
)
@pytest.mark.parametrize("ct", KINDS)
@pytest.mark.parametrize("dpi", [300, 600])
@pytest.mark.parametrize("payload_len", [29, 40, 60, 120, 400])
def test_box_check_matches_drawing(key: str, ct: ContentType, dpi: int, payload_len: int) -> None:
    """A cell the check accepts always draws; one it refuses draws nothing: the same arithmetic."""
    payload = "https://x.example/" + "a" * (payload_len - 18)
    g = seed_geometry(key)
    box = content_box(g, 1)
    try:
        check_item_fits(
            _resolved(_label(payload), ct), 0, allow_qr=True, geometry=g, cell=1, render_dpi=dpi
        )
        accepted = True
    except ItemContentMismatchError:
        accepted = False
    try:
        DEFAULT_CELL_RENDERER.render(
            box_w_mm=box.w / 100,
            box_h_mm=box.h / 100,
            dpi=dpi,
            content_type=ct,
            data=_label(payload),
        )
        drew = True
    except cell_render.QrDoesNotFitError:
        drew = False
    assert accepted == drew


_NAMES = {"primary_id": "#49", "title": "PETG-CF"}


def test_preview_cache_key_separates_classic_and_tower() -> None:
    from app.sheets.cell_render import BoxHmm

    box = BoxHmm(0, 0, 6150, 3610)
    classic = print_service.spool_cell_key(spool(), SAMPLE_URL, "classic", box, 300, **_NAMES)
    tower = print_service.spool_cell_key(spool(), SAMPLE_URL, "tower", box, 300, **_NAMES)
    assert classic != tower
    assert classic == print_service.spool_cell_key(
        spool(), SAMPLE_URL, "classic", box, 300, **_NAMES
    )


def test_preview_cache_misses_after_version_bump(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.sheets.cell_render import BoxHmm

    box = BoxHmm(0, 0, 6150, 3610)
    before = print_service.spool_cell_key(spool(), SAMPLE_URL, "classic", box, 300, **_NAMES)
    monkeypatch.setattr(
        print_service, "SPOOL_LABEL_LAYOUT_VERSION", print_service.SPOOL_LABEL_LAYOUT_VERSION + 1
    )
    assert (
        print_service.spool_cell_key(spool(), SAMPLE_URL, "classic", box, 300, **_NAMES) != before
    )
    assert print_service.SPOOL_LABEL_LAYOUT_VERSION >= 2


def test_swatch_and_classic_have_one_preview_entry_each() -> None:
    from app.sheets.cell_render import BoxHmm

    print_service.SPOOL_PREVIEW_CACHE.clear()
    box = BoxHmm(0, 0, 6150, 3610)
    for ct in (ContentType.SPOOL_SWATCH, ContentType.SPOOL_CLASSIC):
        job = print_service._CellJob(1, ct, _label(), 0)
        print_service._render_cell(DEFAULT_CELL_RENDERER, box, job, 300)
    assert len(print_service.SPOOL_PREVIEW_CACHE) == 2


def test_preview_cache_key_separates_the_id_and_the_title() -> None:
    """The key named only the swatch; a cell that reads the id or the title of the label data would
    have been served from another label's entry."""
    from app.sheets.cell_render import BoxHmm

    box = BoxHmm(0, 0, 6150, 3610)

    def key(**names: str | None) -> str:
        return print_service.spool_cell_key(spool(), SAMPLE_URL, "classic", box, 300, **names)

    base = key(primary_id="#49", title="PETG-CF")
    assert key(primary_id="#49", title="PETG-CF") == base
    assert key(primary_id="#50", title="PETG-CF") != base
    assert key(primary_id="#49", title="PLA Basic") != base
    assert key(primary_id=None, title="PETG-CF") != base


def test_two_requests_with_one_swatch_and_another_title_get_their_own_cell() -> None:
    """Through the cache itself: a renderer that draws the title, the same swatch twice."""
    from app.sheets.cell_render import BoxHmm, CellImage
    from PIL import ImageDraw

    class TitleRenderer:
        def render(self, *, box_w_mm, box_h_mm, dpi, content_type, data):  # type: ignore[no-untyped-def]
            image = Image.new("L", (60, 40), 255)
            ImageDraw.Draw(image).text((2, 2), data.title or "", fill=0)
            return CellImage(image, False)

    print_service.SPOOL_PREVIEW_CACHE.clear()
    box = BoxHmm(0, 0, 6150, 3610)
    cells = []
    for title in ("PETG-CF", "PLA Basic"):
        data = _label().model_copy(update={"title": title})
        job = print_service._CellJob(1, ContentType.SPOOL_CLASSIC, data, 0)
        cells.append(print_service._render_cell(TitleRenderer(), box, job, 300))  # type: ignore[arg-type]
    assert cells[0].image.tobytes() != cells[1].image.tobytes()
    assert len(print_service.SPOOL_PREVIEW_CACHE) == 2
