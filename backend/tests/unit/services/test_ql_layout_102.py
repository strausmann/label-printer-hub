# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""QL 102 mm continuous DK geometry (#259): across presets at 1164 px and the full-width band.

The 62 mm output must not move by one pixel or one byte: the golden images were printed and
approved on a QL-820NWB, and ``test_ql820nwb_goldens_unchanged`` also pins the raster bytes the
QL-820NWB backend sends for them (sha256 recorded on the code before #259, ``1472b5b7``).
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import pytest
from app.printer_backends import brother_ql_backend
from app.printer_backends.brother_ql_backend import BrotherQLBackend
from app.printer_backends.exceptions import UnsupportedTapeError
from app.printer_models.registry import ModelRegistry
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.services import ql_layout
from app.services.layout_engine import LayoutEngine
from app.services.status_block import MediaType
from app.services.tape_registry import TapeRegistry
from PIL import Image

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "ql_layout"
PRINTABLE_102 = 1164

REFERENCE = LabelData(
    source_app="manual",
    primary_id="ST00019",
    title="DOCKER1",
    secondary=("Dell OptiPlex 3070 Micro", "S/N 72104Z2"),
    qr_payload="https://example.invalid/hardware/19",
)

# sha256 of the raster bytes ``BrotherQLBackend(model_id="QL-820NWB")`` sends for each 62 mm
# golden image (across) and for the reference along label, measured before #259.
QL820_RASTERS = {
    "ql62-across-compact.png": "ec8c276610d0d2d36f613b76e255ebc8be53be9985ec43ff6ea5714b453fc96a",
    "ql62-across-small-qr.png": "03a26154bf345d2b4ed3e2690c4fa908a9a67f6c341baece15e17861905ba745",
    "ql62-across-standard.png": "0fe0ecbbe3c0de63a1e091c76a231f045ac6e901f30dd1afaad3c8156af1d2d1",
}
QL820_ALONG_IMAGE = "181f2a08d66147f3d8cd8e83697c229d334c8220ac71723ff3e4f2f9a7f3ad00"
QL820_ALONG_RASTER = "9736fed5a50a13019d317bc2fb1baec8fc207a4671d72b9111ee7ef1dbdb708b"
GOLDEN_OF = {
    QlLayoutPreset.COMPACT: "ql62-across-compact.png",
    QlLayoutPreset.SMALL_QR: "ql62-across-small-qr.png",
    QlLayoutPreset.STANDARD: "ql62-across-standard.png",
}


def _ql820_raster(image: Image.Image, orientation: LabelOrientation) -> bytes:
    sent: list[bytes] = []
    spec = TapeRegistry.lookup_ql("QL-820NWB", 62, MediaType.CONTINUOUS_LENGTH_TAPE)
    backend = BrotherQLBackend(host="192.0.2.1", model_id="QL-820NWB")
    original = brother_ql_backend._helpers_send
    brother_ql_backend._helpers_send = lambda data, ident, **k: sent.append(bytes(data))
    try:
        # media_checked: no SNMP preflight, this compares the conversion only
        asyncio.run(backend.print_image(image, spec, orientation=orientation, media_checked=True))
    finally:
        brother_ql_backend._helpers_send = original
    (raster,) = sent
    return raster


@pytest.fixture(autouse=True)
def _discovered() -> None:
    ModelRegistry.ensure_discovered()


def test_ql820nwb_goldens_unchanged() -> None:
    """Guard: the 62 mm layouts and the QL-820NWB bytes stay what was approved on hardware."""
    for preset, name in GOLDEN_OF.items():
        golden = Image.open(FIXTURES / name)
        rendered = LayoutEngine().render(
            62, ContentType.QR_THREE_LINES, REFERENCE, orientation=None, preset=preset
        )
        assert rendered.tobytes() == golden.convert("1").tobytes(), name
        raster = _ql820_raster(golden, LabelOrientation.ACROSS)
        assert hashlib.sha256(raster).hexdigest() == QL820_RASTERS[name], name
    along = LayoutEngine().render(
        62, ContentType.QR_THREE_LINES, REFERENCE, orientation=LabelOrientation.ALONG
    )
    assert hashlib.sha256(along.tobytes()).hexdigest() == QL820_ALONG_IMAGE
    raster = _ql820_raster(along, LabelOrientation.ALONG)
    assert hashlib.sha256(raster).hexdigest() == QL820_ALONG_RASTER


def test_102_is_an_across_tape_with_the_compact_default() -> None:
    assert frozenset({62, 102}) == ql_layout.ACROSS_TAPES_MM
    assert ql_layout.resolve_layout(102, None, None, None) == (
        LabelOrientation.ACROSS,
        QlLayoutPreset.COMPACT,
    )


def test_102_across_presets_hold_qr_and_font_minimums() -> None:
    presets = ql_layout.across_presets(102)
    assert set(presets) == set(QlLayoutPreset)
    for preset, spec in presets.items():
        assert spec.printable_px == PRINTABLE_102, preset
        assert spec.module_px >= ql_layout.QR_MIN_MODULE_PX, preset
        assert min(spec.font_px) >= ql_layout.MIN_FONT_PX, preset
        assert spec.qr_box.module_px(ql_layout.QR_MODULES) == spec.module_px, preset
        # the text block keeps room beside the QR box
        assert spec.qr_box.across + ql_layout.TEXT_GAP_PX < PRINTABLE_102 // 2, preset


@pytest.mark.parametrize("preset", list(QlLayoutPreset))
def test_102_across_label_is_1164_wide_with_whole_pixel_modules(preset: QlLayoutPreset) -> None:
    image = LayoutEngine().render(102, ContentType.QR_THREE_LINES, REFERENCE, preset=preset)
    assert image.width == PRINTABLE_102
    assert image.height <= ql_layout.ACROSS_MAX_LENGTH_PX
    spec = ql_layout.across_presets(102)[preset]
    region = image.convert("L").crop((0, 0, spec.qr_box.across, image.height))
    box = region.point(lambda v: 255 if v == 0 else 0).getbbox()
    assert box is not None
    side = box[2] - box[0]
    assert side == box[3] - box[1]
    assert side % ql_layout.QR_MODULES == 0
    assert side // ql_layout.QR_MODULES == spec.module_px >= ql_layout.QR_MIN_MODULE_PX


def test_102_text_uses_the_wider_tape() -> None:
    """The text block of 102 mm reaches beyond the 62 mm width (it is not a 62 mm label)."""
    image = LayoutEngine().render(102, ContentType.QR_THREE_LINES, REFERENCE)
    ink = image.convert("L").point(lambda v: 255 if v == 0 else 0).getbbox()
    assert ink is not None and ink[2] > 696


def test_102_along_band_is_the_full_1164_px() -> None:
    image = LayoutEngine().render(
        102, ContentType.QR_THREE_LINES, REFERENCE, orientation=LabelOrientation.ALONG
    )
    assert image.height == PRINTABLE_102  # the band across the tape (the backend turns it)
    assert image.width <= ql_layout.ALONG_MAX_LENGTH_PX


def test_text_only_102_labels_render() -> None:
    for content_type in (ContentType.TEXT_ONE_LINE, ContentType.TEXT_TWO_LINES):
        for orientation in LabelOrientation:
            image = LayoutEngine().render(102, content_type, REFERENCE, orientation=orientation)
            assert PRINTABLE_102 in image.size


def test_across_stays_unavailable_on_narrower_rolls() -> None:
    with pytest.raises(UnsupportedTapeError):
        ql_layout.resolve_layout(54, LabelOrientation.ACROSS, None, None)


LONG = LabelData(
    source_app="manual",
    primary_id="WZ-000123",
    title="Screwdriver set Torx T10 to T40 with bit holder and case",
    secondary=("Serial no. 1234567890 ABCDEF", "Category tools electrical trade"),
    qr_payload="https://example.invalid/hardware/19",
)


@pytest.mark.parametrize("data", [REFERENCE, LONG], ids=["reference", "long"])
def test_102_along_shows_at_least_the_text_of_62_along(data: LabelData) -> None:
    """Review I1 (#259): the wider roll gives more lines, not bigger letters. With the same data
    the 102 mm along label keeps every line 62 mm keeps, and cuts none 62 mm shows whole."""
    along_62 = [ln.text for ln in ql_layout.along_text_lines(ContentType.QR_THREE_LINES, data, 62)]
    along_102 = [
        ln.text for ln in ql_layout.along_text_lines(ContentType.QR_THREE_LINES, data, 102)
    ]
    assert len(along_102) >= len(along_62)
    for line_62, line_102 in zip(along_62, along_102, strict=False):
        # the title and the detail lines: 102 mm holds at least as many characters
        assert len(line_102.rstrip(ql_layout.ELLIPSIS)) >= len(line_62.rstrip(ql_layout.ELLIPSIS))
        if not line_62.endswith(ql_layout.ELLIPSIS):
            assert line_102 == line_62  # shown whole on 62 mm: never cut on 102 mm


def test_102_along_listing_holds_at_least_the_rows_of_62_along() -> None:
    from app.schemas.label_data import LabelDataItem

    data = LabelData(
        source_app="manual",
        primary_id="BOX-7",
        items=tuple(LabelDataItem(item=f"Item number {n}") for n in range(10)),
        qr_payload="https://example.invalid/box/7",
    )
    rows_62 = ql_layout.along_text_lines(ContentType.QR_WITH_LISTING, data, 62)
    rows_102 = ql_layout.along_text_lines(ContentType.QR_WITH_LISTING, data, 102)
    assert len(rows_102) >= len(rows_62)
