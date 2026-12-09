# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The narrow-tape spool labels ``spool_line`` and ``spool_two_lines`` and the fallback
``spool_basic`` (#503).

What the QR code holds depends on the tape: on 9 mm and wider the payload as it is (the Spoolman
link, drawn like the general ``qr_*`` layouts draw it), on 6 mm Spoolman's short code
``WEB+SPOOLMAN:S-<id>`` (capitals, QR version 1, so its 21 modules get 28 pixels), on 3.5 mm none:
there the text starts at the front of the tape.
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


def _qr_box(tape: int) -> tuple[int, int, int, int]:
    g = TAPE_GEOMETRY[tape]
    return (
        g.qr_padding_px,
        g.qr_padding_px,
        g.qr_padding_px + g.qr_max_px,
        g.qr_padding_px + g.qr_max_px,
    )


@pytest.mark.parametrize(("tape", "ct"), [(9, LINE), (9, TWO)])
def test_on_9_mm_the_qr_code_is_the_one_of_the_general_layouts(tape: int, ct: ContentType) -> None:
    image = _render(tape, ct)
    general = LayoutEngine().render(
        tape,
        ContentType.QR_TWO_LINES,
        LabelData(source_app="x", qr_payload=SAMPLE_URL, primary_id="a", title="b"),
    )
    assert image.crop(_qr_box(tape)).tobytes() == general.crop(_qr_box(tape)).tobytes()


def test_a_spoolman_link_decodes_on_9_mm() -> None:
    for ct in (LINE, TWO):
        assert decode(_render(9, ct)) == [SAMPLE_URL]


def test_on_6_mm_the_qr_code_holds_the_short_code_and_decodes() -> None:
    image = _render(6, LINE)  # spool 49
    assert decode(image) == ["WEB+SPOOLMAN:S-49"]
    for number in (1, 7, 49, 112, 99999):
        assert decode(_render(6, LINE, swatch_kw={"spool_id": number})) == [
            f"WEB+SPOOLMAN:S-{number}"
        ]


def test_the_short_code_fits_qr_version_1() -> None:
    import qrcode
    from app.services.spool_label.narrow import spool_short_code

    for number in (1, 49, 99999):
        qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(spool_short_code(number))
        qr.make(fit=True)
        assert qr.version == 1  # alphanumeric mode, 21 modules


def test_the_6_mm_symbol_is_the_one_of_the_general_layout_with_the_short_code() -> None:
    general = LayoutEngine().render(
        6,
        ContentType.QR_TWO_LINES,
        LabelData(source_app="x", qr_payload="WEB+SPOOLMAN:S-49", primary_id="a", title="b"),
    )
    assert _render(6, LINE).crop(_qr_box(6)).tobytes() == general.crop(_qr_box(6)).tobytes()


def test_the_link_would_not_have_decoded_on_6_mm() -> None:
    """The reason for the short code: the Spoolman link has 29 modules and 28 pixels."""
    general = LayoutEngine().render(
        6,
        ContentType.QR_TWO_LINES,
        LabelData(source_app="x", qr_payload=SAMPLE_URL, primary_id="a", title="b"),
    )
    assert decode(general) == []


@pytest.mark.parametrize("ct", [LINE])
def test_on_3_5_mm_there_is_no_qr_code_and_the_text_starts_at_the_front(ct: ContentType) -> None:
    image = _render(4, ct)
    assert decode(image) == []
    left, top, _, bottom = ink_bbox(image)  # type: ignore[misc]
    assert left <= TAPE_GEOMETRY[4].qr_padding_px + 1  # the text, not a QR area, comes first
    assert top >= 1 and bottom <= image.height - 1
    # no symbol: the label is the text and its two margins, the QR column is not reserved
    from app.services.spool_label import narrow

    swatch = _data().swatch
    px = max(8, round(TAPE_GEOMETRY[4].printable_px * 0.42))
    bold, normal = narrow._identity(swatch, " "), narrow._settings_one_line(swatch)  # type: ignore[arg-type]
    gap = round(px * narrow._GAP_FACTOR)
    margin = TAPE_GEOMETRY[4].qr_padding_px
    text = narrow._width(bold, 700, px) + gap + narrow._width(normal, 400, px)
    assert image.width == margin + text + margin + 2
    assert image.width < TAPE_GEOMETRY[4].text_start_x + text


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


@pytest.mark.parametrize("tape", [9, 12, 18, 24])
def test_basic_on_ptouch_is_the_two_line_layout_of_the_general_labels(tape: int) -> None:
    image = LayoutEngine().render(tape, BASIC, _basic())
    expected = LayoutEngine().render(tape, ContentType.QR_TWO_LINES, _basic())
    assert image.tobytes() == expected.tobytes()


def test_basic_on_6_mm_holds_the_short_code() -> None:
    image = LayoutEngine().render(6, BASIC, _basic())
    expected = LayoutEngine().render(
        6,
        ContentType.QR_TWO_LINES,
        _basic().model_copy(update={"qr_payload": "WEB+SPOOLMAN:S-12"}),
    )
    assert image.tobytes() == expected.tobytes()
    assert decode(image) == ["WEB+SPOOLMAN:S-12"]


def test_basic_on_3_5_mm_has_no_qr_code_and_starts_with_text() -> None:
    image = LayoutEngine().render(4, BASIC, _basic())
    expected = LayoutEngine().render(4, ContentType.TEXT_TWO_LINES, _basic())
    assert image.tobytes() == expected.tobytes()
    assert decode(image) == []
    assert ink_bbox(image)[0] <= TAPE_GEOMETRY[4].qr_padding_px + 1  # type: ignore[index]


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


@pytest.mark.parametrize("tape", [38, 50, 54, 6, 12])
@pytest.mark.parametrize("primary", ["\u00b2", "#\u0663", "\uff11\uff12", "9" * 21])
def test_basic_refuses_an_id_that_is_no_ascii_spool_number(tape: int, primary: str) -> None:
    """R2-2: ``"\u00b2".isdigit()`` is true and ``int()`` refuses it, so the answer was a 500; an
    id past the 20 digits of a Spoolman id is no spool number either (``SpoolSwatch`` bound)."""
    if tape in TAPE_GEOMETRY:
        # P-touch: the id only decides the short QR code; it never raised, it must still draw
        LayoutEngine().render(tape, BASIC, _basic(primary))
        return
    with pytest.raises(ContentTypeDataMismatchError) as exc:
        LayoutEngine().render(tape, BASIC, _basic(primary))
    assert exc.value.missing_fields == ("primary_id",)


@pytest.mark.parametrize("tape", [38, 62])
def test_basic_draws_a_title_whose_normal_form_is_longer_than_64_characters(tape: int) -> None:
    """R2-2: 33 x U+0344 are 33 characters and 66 after NFC; cut before it, the swatch refused its
    own color_name and the answer was a 500. The title is normalised first, then cut."""
    LayoutEngine().render(tape, BASIC, _basic("12", "\u0344" * 33))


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
