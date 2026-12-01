# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""How wide a label comes out across the tape, measured on the bytes the hub sends (#413, I1).

The label is drawn by the real ``LayoutEngine`` and turned into printer bytes by the real
``ptouch_raw._ptouch_render`` (the IPP path's byte builder; the TCP 9100 path calls the same
``LabelPrinter.print``). The 1-bit image ``ptouch`` rasterises is captured right before it becomes
raster lines; the printed width is the span of black rows across the tape divided by the model's
resolution.

This records what the hub does today, not what it should do: the layout engine draws the 180 dpi
geometry, ``ptouch`` pads it unscaled into the model's pins (``LabelPrinter._prepare_image``), so a
PT-P900 family model (360 dpi) prints a label at half the width a PT-P750W prints it.
"""

from __future__ import annotations

from typing import Any

import ptouch
import pytest
from app.printer_backends.ptouch_raw import _ptouch_render
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.services.layout_engine import LayoutEngine
from PIL import Image


def _printed_width_mm(monkeypatch: pytest.MonkeyPatch, model_id: str, tape_mm: int) -> float:
    image = LayoutEngine().render(
        tape_mm=tape_mm,
        content_type=ContentType.QR_ONLY,
        data=LabelData(source_app="manual", qr_payload="https://example.invalid/x"),
    )
    seen: list[tuple[Image.Image, int]] = []
    real = ptouch.LabelPrinter._generate_raster

    def spy(self: Any, img_1bit: Image.Image, tape_config: Any) -> bytes:
        seen.append((img_1bit.copy(), int(self.RESOLUTION_DPI)))
        return real(self, img_1bit, tape_config)

    monkeypatch.setattr(ptouch.LabelPrinter, "_generate_raster", spy)
    data = _ptouch_render(
        [image],
        tape_mm,
        model_id=model_id,
        auto_cut=True,
        high_resolution=False,
        half_cut=False,
        multi=False,
    )
    assert data  # bytes were built
    (raster_image, dpi), *_ = seen
    rows = [
        y
        for y in range(raster_image.height)
        if any(raster_image.getpixel((x, y)) == 0 for x in range(raster_image.width))
    ]
    return round((rows[-1] - rows[0] + 1) / dpi * 25.4, 2)


@pytest.mark.parametrize("tape_mm", [12, 24])
def test_a_pt_p900w_prints_a_label_at_half_the_width_of_a_pt_p750w(
    monkeypatch: pytest.MonkeyPatch, tape_mm: int
) -> None:
    p750 = _printed_width_mm(monkeypatch, "PT-P750W", tape_mm)
    p900 = _printed_width_mm(monkeypatch, "PT-P900W", tape_mm)
    assert p750 > 0.6 * tape_mm  # the label fills most of the tape's printable band
    assert p900 == pytest.approx(p750 / 2, abs=0.08)  # same dots, twice the resolution
