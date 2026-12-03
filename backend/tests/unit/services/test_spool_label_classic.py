# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Classic spool label on tape (#493): QR code left at full height, five lines right."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
import zxingcpp
from app.printer_backends.exceptions import QrPayloadTooLongError, UnsupportedTapeError
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.layout_engine import LayoutEngine
from app.services.print_error_codes import describe_print_error
from app.services.spool_label import draw as draw_module
from app.services.spool_label import tape as tape_module
from app.services.spool_label.draw import render_spool_label, symbol_edge_px
from app.services.spool_label.orientation import SPOOL_QL_DOTS, spool_label_for_batch
from PIL import Image

from tests.helpers.spool_label import (
    SAMPLE_URL,
    SAMPLES,
    decode,
    ink_bbox,
    qr_bbox,
    spool,
    spool_indigo,
)

PTOUCH = (12, 18, 24)
QL = (29, 38, 50, 54, 62, 102)
MEDIA = [*PTOUCH, *QL]
PT_DPI = 180


def _data(swatch: Any = None, payload: str = SAMPLE_URL) -> LabelData:
    return LabelData(source_app="spoolman", qr_payload=payload, swatch=swatch or spool())


def _render(
    tape_mm: int,
    swatch: Any = None,
    payload: str = SAMPLE_URL,
    ct: ContentType = ContentType.SPOOL_CLASSIC,
) -> Image.Image:
    return LayoutEngine().render(tape_mm, ct, _data(swatch, payload))


def _printed(image: Image.Image, tape_mm: int) -> Image.Image:
    """What the QL backend does for an ``along`` batch (every QL spool label), P-touch: nothing."""
    return image.transpose(Image.Transpose.ROTATE_270) if tape_mm in SPOOL_QL_DOTS else image


def _module(image: Image.Image) -> int:
    x0, _, x1, _ = qr_bbox(image)
    modules = 17 + 4 * 3  # SAMPLE_URL is a version 3 symbol
    return (x1 - x0) // modules


class _Calls(list):  # type: ignore[type-arg]
    def __init__(self) -> None:
        super().__init__()
        self.baselines: list[int] = []


@pytest.fixture()
def spy_glyphs() -> Any:
    """Every text run drawn: (text, weight, cap_mm); ``calls.baselines`` has the baselines (hmm)."""
    calls: Any = _Calls()
    original = draw_module.font.draw_glyphs

    def spy(draw: Any, x: float, base: int, text: str, **kw: Any) -> None:
        calls.append((text, kw["weight"], kw["cap_mm"]))
        calls.baselines.append(base)
        original(draw, x, base, text, **kw)

    with patch.object(draw_module.font, "draw_glyphs", spy):
        yield calls


def test_classic_block_one_size_first_three_bold(spy_glyphs: list[tuple[str, int, float]]) -> None:
    _render(24)
    assert [t for t, _, _ in spy_glyphs] == [
        "Bambu Lab",
        "Black",
        "#49 - PETG-CF",
        "ET: 270 °C",
        "BT: 75 °C",
    ]
    assert [w for _, w, _ in spy_glyphs] == [700, 700, 700, 400, 400]
    assert len({round(c, 6) for _, _, c in spy_glyphs}) == 1
    # one block: evenly spaced baselines, 1.25 font sizes apart, inside the label
    size_hmm = spy_glyphs[0][2] / 0.668 * 100
    steps = [b - a for a, b in zip(spy_glyphs.baselines, spy_glyphs.baselines[1:], strict=False)]
    assert all(abs(step - 1.25 * size_hmm) <= 1.0 for step in steps), steps
    height_hmm = TAPE_GEOMETRY[24].printable_px * 2540 / PT_DPI
    assert spy_glyphs.baselines[0] > 0 and spy_glyphs.baselines[-1] < height_hmm


@pytest.mark.parametrize(
    ("missing", "gone"),
    [
        ("vendor", "Bambu Lab"),
        ("material", "#49 - PETG-CF"),
        ("bed_c", "BT: 75 °C"),
        ("nozzle_c", "ET: 270 °C"),
    ],
)
def test_classic_missing_values_drop_their_line(
    spy_glyphs: list[tuple[str, int, float]], missing: str, gone: str
) -> None:
    _render(24, spool(**{missing: None}))
    shown = [t for t, _, _ in spy_glyphs]
    if missing == "material":
        assert "#49" in shown  # the id stays, only " - <material>" goes
        assert gone not in shown
        assert len(shown) == 5
    else:
        assert gone not in shown
        assert len(shown) == 4


def test_classic_a_bracket_in_the_name_prints_as_it_is(
    spy_glyphs: list[tuple[str, int, float]],
) -> None:
    _render(24, spool_indigo())
    assert "Indigo Blue (31600)" in [t for t, _, _ in spy_glyphs]


def test_classic_drops_lines_from_the_bottom_at_min_1_6mm(
    spy_glyphs: list[tuple[str, int, float]],
) -> None:
    # 12 mm tape prints 9.9 mm: five lines would be 1.32 mm, below the 1.6 mm minimum.
    _render(12)
    shown = [t for t, _, _ in spy_glyphs]
    assert shown == ["Bambu Lab", "Black", "#49 - PETG-CF", "ET: 270 °C"]  # BT goes first
    assert min(c for _, _, c in spy_glyphs) / 0.668 >= 1.6
    # Only BT goes at 12 mm; the chain BT, ET, ... is pinned by ``test_fit_block_*``. Below about
    # 9.4 mm (0.17 x height under the 1.6 mm minimum) not even one line fits: not offered.
    spy_glyphs.clear()
    render_spool_label(spool(), "https://x.y/1", "classic", None, 60, PT_DPI, min_module_px=2)
    assert spy_glyphs == []


@pytest.mark.parametrize("make", SAMPLES)
@pytest.mark.parametrize("tape_mm", MEDIA)
def test_classic_qr_decodes_on_every_tape_medium(tape_mm: int, make: Any) -> None:
    image = _printed(_render(tape_mm, make()), tape_mm)
    assert decode(image) == [SAMPLE_URL]


@pytest.mark.parametrize("tape_mm", MEDIA)
def test_qr_quiet_zone_is_ink_free(tape_mm: int) -> None:
    """The ring of two modules around the symbol; decode alone does not prove it (the test helper
    adds its own white frame)."""
    image = _render(tape_mm)
    x0, y0, x1, y1 = qr_bbox(image)
    ring = 2 * _module(image)
    for box in (
        (max(0, x0 - ring), max(0, y0 - ring), x0, min(image.height, y1 + ring)),
        (x1, max(0, y0 - ring), min(image.width, x1 + ring), min(image.height, y1 + ring)),
        (x0, max(0, y0 - ring), x1, y0),
        (x0, y1, x1, min(image.height, y1 + ring)),
    ):
        if box[0] < box[2] and box[1] < box[3]:
            assert ink_bbox(image.crop(box)) is None, (tape_mm, box)
    assert x0 >= ring and y0 >= ring  # and to the label's own edge


@pytest.mark.parametrize("tape_mm", MEDIA)
def test_classic_qr_full_height(tape_mm: int) -> None:
    """The QR box spans the height minus the margin on both sides. Modules are whole pixels, so
    the symbol (29 modules of 3 px on 24 mm tape) is up to one pixel per module smaller than the
    box and centred in it."""
    image = _render(tape_mm)
    _, y0, _, y1 = qr_bbox(image)
    modules = 17 + 4 * 3
    edge = symbol_edge_px("classic", image.width, image.height, 300 if tape_mm in QL else PT_DPI)
    assert (y1 - y0) >= edge - modules
    assert (y1 - y0) <= edge
    assert abs(y0 - (image.height - y1)) <= 2  # centred between the margins


def test_classic_qr_module_at_least_2px_on_12mm() -> None:
    assert _module(_render(12)) >= 2


@pytest.mark.parametrize("tape_mm", QL)
def test_classic_qr_module_at_least_4px_on_ql(tape_mm: int) -> None:
    assert _module(_render(tape_mm)) >= 4


def _payload(n: int) -> str:
    return "https://labels.example.org/s/" + "a" * (n - 29)


def _ec_level(image: Image.Image) -> str:
    """The error correction level the reader finds in the symbol's format information."""
    framed = Image.new("L", (image.width + 40, image.height + 40), 255)
    framed.paste(image.convert("L"), (20, 20))
    found = zxingcpp.read_barcodes(framed, formats=zxingcpp.BarcodeFormat.QRCode)
    assert found
    return str(found[0].ec_level)


def test_classic_12mm_payload_limit() -> None:
    """53 bytes at error correction L: version 3 at 2 px modules in the 59 px box; one byte more
    is refused (at M the limit would be 42)."""
    assert decode(_render(12, payload=_payload(53))) == [_payload(53)]
    with pytest.raises(QrPayloadTooLongError) as info:
        _render(12, payload=_payload(54))
    assert info.value.max_bytes == 53
    known = describe_print_error(info.value)
    assert (known.status, known.code) == (422, "qr_payload_too_long")


def test_classic_12mm_holds_a_50_byte_spoolman_link() -> None:
    link = _payload(50)
    image = _render(12, payload=link)
    assert decode(image) == [link]
    assert _module(image) >= 2
    assert _ec_level(image) == "L"


def test_classic_12mm_at_error_correction_m_would_refuse_the_50_byte_link() -> None:
    """Counter-test: with M forced on 12 mm the same link does not fit."""
    with (
        patch.object(tape_module, "PTOUCH_ECC_L_TAPE_MM", -1),
        pytest.raises(QrPayloadTooLongError),
    ):
        _render(12, payload=_payload(50))


@pytest.mark.parametrize("tape_mm", [18, 24, *QL])
def test_error_correction_is_m_everywhere_but_12mm(tape_mm: int) -> None:
    assert _ec_level(_render(tape_mm)) == "M"
    assert _ec_level(_render(12)) == "L"


@pytest.mark.parametrize("make", SAMPLES)
@pytest.mark.parametrize("tape_mm", MEDIA)
def test_no_ink_outside_label_and_text_clear_of_qr(tape_mm: int, make: Any) -> None:
    image = _render(tape_mm, make())
    box = ink_bbox(image)
    assert box is not None
    assert box[0] >= 1 and box[1] >= 1 and box[2] <= image.width - 1 and box[3] <= image.height - 1
    _, _, x1, _ = qr_bbox(image)
    text = ink_bbox(image.crop((x1, 0, image.width, image.height)))
    assert text is not None
    assert text[0] + x1 >= x1 + 2 * _module(image)  # text starts a quiet ring right of the QR


def test_classic_length_follows_the_text_and_ql_has_a_floor_of_30_mm() -> None:
    short = _render(62, spool(vendor="A", color_name="B", material="C"))
    long = _render(62, spool_indigo())
    assert short.width >= round(30 * 300 / 25.4)  # QL: never shorter than 30 mm
    assert long.width > short.width
    for tape in QL:
        assert _render(tape).height == SPOOL_QL_DOTS[tape]
    for tape in PTOUCH:
        assert _render(tape).height == TAPE_GEOMETRY[tape].printable_px
    assert _render(24, spool_indigo()).width > _render(24).width


def test_classic_ql_is_upright_after_the_backend_turn() -> None:
    """The image handed to the backend is upright (QR left, text right); the backend's
    ``ROTATE_270`` for an along batch moves the left edge to the top, the first rows printed."""
    for tape in QL:
        image = spool_label_for_batch(_render(tape), LabelOrientation.ALONG)
        assert image.height == SPOOL_QL_DOTS[tape]
        x0, y0, x1, y1 = qr_bbox(image)
        text = ink_bbox(image.crop((x1, 0, image.width, image.height)))
        assert text is not None and x0 < image.width / 2 and x1 < x1 + text[0]
        assert (y1 - y0) >= 0.8 * image.height
        raster = image.transpose(Image.Transpose.ROTATE_270)
        _, _, _, ry1 = qr_bbox(raster)
        assert ry1 < raster.height / 2  # the QR code lies in the rows printed first
        assert decode(raster) == [SAMPLE_URL]


def test_classic_ptouch_qr_is_at_the_start_of_the_tape() -> None:
    for tape in PTOUCH:
        image = _render(tape)
        x0, _, x1, _ = qr_bbox(image)
        ink = ink_bbox(image)
        text = ink_bbox(image.crop((x1, 0, image.width, image.height)))
        assert ink is not None and text is not None
        assert ink[0] == x0  # the QR code is the first ink: it leaves the printer first
        assert x0 < (x1 - x0) // 2  # only the margin lies before it
        assert text[0] > 0  # the text block is to the right of the QR code


def test_old_swatch_value_renders_as_classic_on_tape() -> None:
    for tape in (24, 62):
        old = _render(tape, ct=ContentType.SPOOL_SWATCH)
        new = _render(tape, ct=ContentType.SPOOL_CLASSIC)
        assert old.tobytes() == new.tobytes()


@pytest.mark.parametrize("tape_mm", [4, 6, 9])
def test_classic_not_offered_below_12mm_on_ptouch(tape_mm: int) -> None:
    for ct in (ContentType.SPOOL_CLASSIC, ContentType.SPOOL_SWATCH):
        with pytest.raises(UnsupportedTapeError) as exc:
            _render(tape_mm, ct=ct)
        assert exc.value.layout == "spool_classic"
        known = describe_print_error(exc.value)
        assert (known.status, known.code) == (409, "unsupported_tape")
        assert known.detail == {"tape_mm": tape_mm, "layout": "spool_classic"}


def test_classic_unknown_tape_is_unsupported() -> None:
    with pytest.raises(UnsupportedTapeError):
        _render(99)
