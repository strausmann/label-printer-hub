# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The bare QR symbol, payload limits and the quiet ring of the spool labels (#493)."""

from __future__ import annotations

import pytest
from app.printer_backends.exceptions import QrPayloadTooLongError
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.spool_label.draw import (
    BareQr,
    build_bare_qr,
    max_payload_bytes,
    render_spool_label,
    symbol_edge_px,
)
from PIL import Image

from tests.helpers.spool_label import SAMPLE_URL, decode, ink_bbox, qr_bbox, spool

PT_DPI = 180
QL_DPI = 300


def _payload(n: int) -> str:
    return "https://labels.example.org/s/" + "a" * (n - 29)


def test_bare_qr_has_no_quiet_zone_and_whole_pixel_modules() -> None:
    symbol = build_bare_qr(SAMPLE_URL, 100, 2)
    assert isinstance(symbol, BareQr)
    assert symbol.image.mode == "1"
    assert symbol.image.size == (symbol.modules * symbol.module_px,) * 2
    assert symbol.image.getpixel((0, 0)) == 0  # the finder pattern starts at the very corner
    assert symbol.image.getpixel((symbol.image.width - 1, 0)) == 0
    assert symbol.image.getpixel((0, symbol.image.height - 1)) == 0
    # every module is one solid square of module_px x module_px: no resampling
    step = symbol.module_px
    for my in range(symbol.modules):
        for mx in range(symbol.modules):
            block = symbol.image.crop((mx * step, my * step, mx * step + step, my * step + step))
            assert block.getextrema()[0] == block.getextrema()[1]


def test_bare_qr_refuses_modules_below_the_minimum_and_oversized_payloads() -> None:
    assert build_bare_qr(SAMPLE_URL, 100, 4) is None  # 29 modules need 116 px at 4 px
    assert build_bare_qr("x" * 5000, 500, 1) is None  # no QR symbol holds it


def test_bare_qr_decodes() -> None:
    symbol = build_bare_qr(SAMPLE_URL, 100, 2)
    assert symbol is not None
    framed = Image.new("L", (symbol.image.width + 16, symbol.image.height + 16), 255)
    framed.paste(symbol.image.convert("L"), (8, 8))
    assert decode(framed) == [SAMPLE_URL]


def test_max_payload_per_medium() -> None:
    """Pinned from the drawn geometry: the QR box of each medium and what it holds (ECC M; the
    P-touch 12 mm label uses L, see ``test_12_mm_uses_error_correction_l``)."""

    def edge(tape: int) -> int:
        return symbol_edge_px("classic", 400, TAPE_GEOMETRY[tape].printable_px, PT_DPI)

    assert edge(12) == 59  # the plan estimated 58; both hold 29 modules of 2 px (version 3)
    assert max_payload_bytes(edge(12), 2) == 42  # M: version 3: 29 modules x 2 px = 58 of 59 px
    assert max_payload_bytes(edge(12), 2, "L") == 53  # L: the same version 3 holds 53 bytes
    assert max_payload_bytes(edge(18), 2) == 122  # 96 px: version 7 (45 modules)
    assert max_payload_bytes(edge(24), 2) == 180  # 110 px: version 9 (53 modules)
    # QL 62 / 102 at 4 px modules: bounded by the QR standard, far above any real payload
    assert max_payload_bytes(symbol_edge_px("classic", 1000, 696, QL_DPI), 4) > 1000
    assert max_payload_bytes(10, 2) == 0


@pytest.mark.parametrize(
    ("tape", "limit", "ecc"), [(12, 53, "L"), (12, 42, "M"), (18, 122, "M"), (24, 180, "M")]
)
def test_payload_at_the_limit_draws_and_one_byte_more_is_refused(
    tape: int, limit: int, ecc: str
) -> None:
    h = TAPE_GEOMETRY[tape].printable_px
    image, _ = render_spool_label(
        spool(),
        _payload(limit),
        "classic",
        None,
        h,
        PT_DPI,
        min_module_px=2,
        ecc=ecc,  # type: ignore[arg-type]
    )
    assert decode(image) == [_payload(limit)]
    with pytest.raises(QrPayloadTooLongError) as info:
        render_spool_label(
            spool(),
            _payload(limit + 1),
            "classic",
            None,
            h,
            PT_DPI,
            min_module_px=2,
            ecc=ecc,  # type: ignore[arg-type]
        )
    assert info.value.max_bytes == limit


def _ring_is_ink_free(image: Image.Image, module: int) -> bool:
    x0, y0, x1, y1 = qr_bbox(image)
    ring = 2 * module
    for box in (
        (max(0, x0 - ring), max(0, y0 - ring), x0, min(image.height, y1 + ring)),  # left
        (x1, max(0, y0 - ring), min(image.width, x1 + ring), min(image.height, y1 + ring)),  # right
        (x0, max(0, y0 - ring), x1, y0),  # top
        (x0, y1, x1, min(image.height, y1 + ring)),  # bottom
    ):
        if box[0] < box[2] and box[1] < box[3] and ink_bbox(image.crop(box)) is not None:
            return False
    return True


@pytest.mark.parametrize(
    ("kind", "w", "h", "dpi", "min_module"),
    [
        ("classic", None, 70, PT_DPI, 2),
        ("classic", None, 128, PT_DPI, 2),
        ("classic", None, 696, QL_DPI, 4),
        ("tower", 128, 205, PT_DPI, 2),
        ("tower", 437, 696, QL_DPI, 4),
    ],
)
def test_margin_gives_two_module_quiet_ring(
    kind: str, w: int | None, h: int, dpi: int, min_module: int
) -> None:
    for sample_payload in (SAMPLE_URL, "x"):  # a tiny symbol has the largest module
        image, _ = render_spool_label(
            spool(),
            sample_payload,
            kind,
            w,
            h,
            dpi,
            min_module_px=min_module,  # type: ignore[arg-type]
        )
        x0, y0, x1, _ = qr_bbox(image)
        module = (x1 - x0) // (17 + 4 * (1 if sample_payload == "x" else 3))
        assert module >= min_module
        assert _ring_is_ink_free(image, module), (kind, sample_payload)
        # the symbol keeps two modules of white to the label edge it sits near
        assert x0 >= 2 * module and y0 >= 2 * module


def test_margin_is_enlarged_where_two_modules_do_not_fit() -> None:
    """QL 62 with a one-version payload: the module (27 px) is larger than half the 7 % margin."""
    image, _ = render_spool_label(spool(), "x", "classic", None, 696, QL_DPI, min_module_px=4)
    x0, y0, x1, y1 = qr_bbox(image)
    module = (x1 - x0) // 21
    assert x0 >= 2 * module and y0 >= 2 * module
    assert image.height - y1 >= 2 * module


def test_qr_mask_is_passed_through() -> None:
    a, _ = render_spool_label(
        spool(), SAMPLE_URL, "classic", None, 128, PT_DPI, min_module_px=2, qr_mask=0
    )
    b, _ = render_spool_label(
        spool(), SAMPLE_URL, "classic", None, 128, PT_DPI, min_module_px=2, qr_mask=3
    )
    assert a.size == b.size
    assert a.tobytes() != b.tobytes()
    assert decode(a) == decode(b) == [SAMPLE_URL]


# --- _ellipsize: the cut costs O(log n) measurements, not O(n) (audit 1.8.0 run 2, R2-1) ----------


def _linear_ellipsize(text: str, width_mm: float, measure) -> str:  # type: ignore[no-untyped-def]
    """The reference cut: drop one character at a time (what the old loop did)."""
    from app.services.spool_label.draw import ELLIPSIS

    if measure(text) <= width_mm:
        return text
    while text:
        text = text[:-1].rstrip()
        if measure(text + ELLIPSIS) <= width_mm:
            return text + ELLIPSIS
    return ELLIPSIS


@pytest.mark.parametrize(
    "text",
    [
        "#" + "7" * 40,
        "Prusament PETG Carbon Fibre  Black  Edition",
        "i" * 60,
        "W" * 60,
        "a b " * 15,
    ],
)
@pytest.mark.parametrize("width_mm", [3.0, 8.0, 20.0, 45.0])
def test_ellipsize_cuts_where_the_character_by_character_cut_did(
    text: str, width_mm: float
) -> None:
    from app.services.spool_label import draw, font
    from app.services.spool_label.lines import SpoolLine

    cap = 2.0
    line = SpoolLine(text, True)
    expected = _linear_ellipsize(text, width_mm, lambda t: font.text_mm(t, 700, cap))
    assert draw._ellipsize(line, cap, width_mm).text == expected


def test_ellipsize_measures_a_very_long_line_a_logarithmic_number_of_times(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R2-1: a 4299-digit id took ~21 s, because every dropped character was measured again. The
    test counts measurements (no clock): about two dozen for 4000 characters, not 4000."""
    from app.services.spool_label import draw, font
    from app.services.spool_label.lines import SpoolLine

    real = font.text_mm
    calls = 0

    def counting(text: str, weight: object, cap_mm: float) -> float:
        nonlocal calls
        calls += 1
        return real(text, weight, cap_mm)  # type: ignore[arg-type]

    monkeypatch.setattr(draw, "text_mm", counting)
    out = draw._ellipsize(SpoolLine("#" + "9" * 4000, True), 2.0, 30.0)

    assert out.text.endswith(draw.ELLIPSIS)
    assert real(out.text, 700, 2.0) <= 30.0
    assert calls <= 2 * 13 + 4  # 2 * ceil(log2 4001) + the first fit test and slack
