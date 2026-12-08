# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The narrow-tape spool labels ``spool_line`` and ``spool_two_lines`` and the fallback
``spool_basic`` (#503).

The QR code is the one of the general ``qr_*`` layouts on the same tape (``TapeGeometry.qr_max_px``,
its padding, error correction M, the payload as it is). What it decodes to depends on the tape: on
9 mm every Spoolman link decodes, on 6 mm only a payload of QR version 1 (up to 14 bytes), on
3.5 mm none, because the symbol has fewer pixels than modules there. The general layouts behave the
same, so the narrow ones are not stricter.
"""

from __future__ import annotations

import itertools

import pytest
from app.printer_backends.exceptions import ContentTypeDataMismatchError, UnsupportedTapeError
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.layout_engine import LayoutEngine
from app.services.ql_layout import render_along
from app.sheets.cell_render import DEFAULT_CELL_RENDERER
from PIL import Image

from tests.helpers.spool_label import SAMPLE_URL, decode, ink_bbox, spool

LINE, TWO, BASIC = ContentType.SPOOL_LINE, ContentType.SPOOL_TWO_LINES, ContentType.SPOOL_BASIC
SHORT_URL = "https://x.ex/s/7"[:14]  # 14 bytes: QR version 1 at error correction M
CASES = [(4, LINE), (6, LINE), (9, LINE), (9, TWO)]


def _data(swatch_kw: dict | None = None, url: str = SAMPLE_URL) -> LabelData:
    return LabelData(
        source_app="spoolman", qr_payload=url, swatch=spool(**(swatch_kw or {})), title="PETG-CF"
    )


def _render(tape: int, ct: ContentType, **kw: object) -> Image.Image:
    return LayoutEngine().render(tape, ct, _data(**kw))  # type: ignore[arg-type]


@pytest.mark.parametrize(("tape", "ct"), CASES)
def test_the_label_has_the_printable_height_and_nothing_leaves_it(
    tape: int, ct: ContentType
) -> None:
    image = _render(tape, ct)
    assert image.mode == "1"
    assert image.height == TAPE_GEOMETRY[tape].printable_px
    box = ink_bbox(image)
    assert box is not None
    left, top, right, bottom = box
    assert left >= 1 and top >= 1 and bottom <= image.height - 1
    assert right <= image.width - 1  # the length follows the content, with a margin at the end
    text = ink_bbox(image.crop((TAPE_GEOMETRY[tape].text_start_x, 0, image.width, image.height)))
    assert text is not None  # there is text, right of the QR code


@pytest.mark.parametrize(("tape", "ct"), CASES)
def test_the_qr_code_is_the_one_of_the_general_layouts(tape: int, ct: ContentType) -> None:
    image = _render(tape, ct)
    general = LayoutEngine().render(
        tape,
        ContentType.QR_TWO_LINES,
        LabelData(source_app="x", qr_payload=SAMPLE_URL, primary_id="a", title="b"),
    )
    edge = TAPE_GEOMETRY[tape].qr_max_px
    pad = TAPE_GEOMETRY[tape].qr_padding_px
    box = (pad, pad, pad + edge, pad + edge)
    assert image.crop(box).tobytes() == general.crop(box).tobytes()


def test_a_spoolman_link_decodes_on_9_mm() -> None:
    for ct in (LINE, TWO):
        assert decode(_render(9, ct)) == [SAMPLE_URL]


def test_only_a_version_1_payload_decodes_on_6_mm() -> None:
    assert decode(_render(6, LINE, url=SHORT_URL)) == [SHORT_URL]
    assert decode(_render(6, LINE)) == []  # as the general layouts: fewer pixels than modules


def test_the_3_5_mm_label_draws_the_symbol_of_the_general_layout() -> None:
    assert decode(_render(4, LINE, url=SHORT_URL)) == []  # not decodable on 3.5 mm tape either


@pytest.mark.parametrize(("tape", "ct"), CASES)
def test_parts_without_a_value_drop_out_and_the_label_gets_shorter(
    tape: int, ct: ContentType
) -> None:
    full = _render(tape, ct, swatch_kw={"nozzle_c": (210, 230), "bed_c": 60})
    sparse = _render(tape, ct, swatch_kw={"vendor": None, "nozzle_c": None, "bed_c": None})
    assert sparse.width < full.width
    assert ink_bbox(sparse) is not None


def test_the_one_line_label_is_one_row_and_the_two_line_label_two() -> None:
    line = _render(9, LINE)
    two = _render(9, TWO)
    x0 = TAPE_GEOMETRY[9].text_start_x

    def rows(image: Image.Image) -> list[int]:
        gray = image.convert("L")
        return [
            y
            for y in range(image.height)
            if any(gray.getpixel((x, y)) < 128 for x in range(x0, image.width))
        ]

    def bands(ys: list[int]) -> int:
        return 1 + sum(1 for a, b in itertools.pairwise(ys) if b - a > 2)

    assert bands(rows(line)) == 1
    assert bands(rows(two)) == 2


@pytest.mark.parametrize(
    ("tape", "ct", "layout"),
    [
        (6, TWO, "spool_two_lines"),
        (4, TWO, "spool_two_lines"),
        (12, LINE, "spool_line"),
        (24, LINE, "spool_line"),
        (24, TWO, "spool_two_lines"),
        (62, LINE, "spool_line"),
        (102, TWO, "spool_two_lines"),
        (38, LINE, "spool_line"),
    ],
)
def test_a_tape_that_does_not_carry_the_layout_refuses_it(
    tape: int, ct: ContentType, layout: str
) -> None:
    with pytest.raises(UnsupportedTapeError) as exc:
        _render(tape, ct)
    assert (exc.value.tape_mm, exc.value.layout) == (tape, layout)


def test_a_narrow_label_needs_the_spool_data() -> None:
    data = LabelData(source_app="spoolman", qr_payload=SAMPLE_URL)
    with pytest.raises(ContentTypeDataMismatchError) as exc:
        LayoutEngine().render(9, LINE, data)
    assert "swatch" in exc.value.missing_fields


# --- spool_basic: the spool without spool data -------------------------------------------------


def _basic(primary: str = "#12", title: str = "PETG Orange") -> LabelData:
    return LabelData(source_app="spoolman", qr_payload=SAMPLE_URL, primary_id=primary, title=title)


@pytest.mark.parametrize("tape", [4, 6, 9, 12, 18, 24])
def test_basic_on_ptouch_is_the_two_line_layout_of_the_general_labels(tape: int) -> None:
    image = LayoutEngine().render(tape, BASIC, _basic())
    expected = LayoutEngine().render(tape, ContentType.QR_TWO_LINES, _basic())
    assert image.tobytes() == expected.tobytes()


@pytest.mark.parametrize("tape", [12, 24, 9])
def test_basic_decodes_and_stays_inside_on_ptouch(tape: int) -> None:
    image = LayoutEngine().render(tape, BASIC, _basic())
    assert decode(image) == [SAMPLE_URL]
    _, top, right, bottom = ink_bbox(image)  # type: ignore[misc]
    assert top >= 0 and bottom <= image.height and right <= image.width


@pytest.mark.parametrize("tape", [62, 102])
def test_basic_on_ql_62_and_102_is_the_along_layout_of_the_general_labels(tape: int) -> None:
    image = LayoutEngine().render(tape, BASIC, _basic())
    assert image.tobytes() == render_along(ContentType.QR_TWO_LINES, _basic(), tape).tobytes()
    assert decode(image) == [SAMPLE_URL]


@pytest.mark.parametrize("tape", [29, 38, 50, 54])
def test_basic_on_the_spool_only_ql_widths_is_drawn_and_decodes(tape: int) -> None:
    from app.services.spool_label.orientation import SPOOL_QL_DOTS

    image = LayoutEngine().render(tape, BASIC, _basic())
    assert image.height == SPOOL_QL_DOTS[tape]
    assert decode(image) == [SAMPLE_URL]
    left, top, right, bottom = ink_bbox(image)  # type: ignore[misc]
    assert left >= 0 and right <= image.width and top >= 0 and bottom <= image.height


def test_basic_adds_the_hash_to_a_bare_number() -> None:
    assert (
        LayoutEngine().render(12, BASIC, _basic("12")).tobytes()
        == LayoutEngine().render(12, BASIC, _basic("#12")).tobytes()
    )


def test_basic_on_a_spool_only_width_needs_a_spool_number() -> None:
    with pytest.raises(ContentTypeDataMismatchError) as exc:
        LayoutEngine().render(38, BASIC, _basic("abc"))
    assert exc.value.missing_fields == ("primary_id",)


def test_basic_refuses_a_tape_with_no_layout() -> None:
    with pytest.raises(UnsupportedTapeError) as exc:
        LayoutEngine().render(99, BASIC, _basic())
    assert exc.value.layout is None or exc.value.layout == "spool_basic"


def test_basic_needs_id_and_name() -> None:
    data = LabelData(source_app="spoolman", qr_payload=SAMPLE_URL)
    with pytest.raises(ContentTypeDataMismatchError) as exc:
        LayoutEngine().render(24, BASIC, data)
    assert set(exc.value.missing_fields) == {"primary_id", "title"}


def test_basic_in_a_sheet_cell_decodes_and_stays_inside() -> None:
    cell = DEFAULT_CELL_RENDERER.render(
        box_w_mm=61.5, box_h_mm=36.1, dpi=300, content_type=BASIC, data=_basic()
    )
    assert decode(cell.image) == [SAMPLE_URL]
    _, _, right, bottom = ink_bbox(cell.image)  # type: ignore[misc]
    assert right <= cell.image.width and bottom <= cell.image.height


def test_a_narrow_layout_has_no_sheet_cell() -> None:
    with pytest.raises(ContentTypeDataMismatchError):
        DEFAULT_CELL_RENDERER.render(
            box_w_mm=61.5, box_h_mm=36.1, dpi=300, content_type=LINE, data=_data()
        )
