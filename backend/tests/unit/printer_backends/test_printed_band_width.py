# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""How large a label comes out on the tape, measured on the bytes the hub sends (#413, I1).

The label is drawn by the real ``LayoutEngine`` and sent through ``PTouchBackend.print_image``
(SNMP and the network stubbed). The bytes are built by the real ``ptouch`` code
(``ptouch_raw._WRITE_ONE`` into a capturing connection); the 1-bit image ``ptouch`` rasterises is
captured right before it becomes raster lines. Width across the tape and length along it are the
span of black dots divided by the model's resolution.

Before the fix the layout engine's 180 dpi image went unscaled into a 360 dpi head, and a
PT-P900 family model printed every label at half size.
"""

from __future__ import annotations

from typing import Any

import httpx
import ptouch
import pytest
from app.printer_backends import ptouch_raw
from app.printer_backends.ptouch_backend import PTouchBackend
from app.printer_backends.snmp_helper import PreflightStatus
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.services.layout_engine import LayoutEngine
from app.services.status_block import MediaType
from app.services.tape_registry import TapeRegistry
from PIL import Image


def _refusing() -> httpx.MockTransport:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    return httpx.MockTransport(refuse)


async def _printed_mm(
    monkeypatch: pytest.MonkeyPatch, model_id: str, tape_mm: int
) -> tuple[float, float, int]:
    """(width across the tape, length along it, dpi) of a QR label as the model prints it."""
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

    def capture(host: str, port: int, img: Image.Image, mm: int, **kw: Any) -> None:
        ptouch_raw._WRITE_ONE(host, port, img, mm, connection=ptouch_raw._CaptureConnection(), **kw)

    async def preflight(host: str, **_: Any) -> PreflightStatus:
        return PreflightStatus(hr_printer_status="idle", loaded_tape_mm=tape_mm)

    monkeypatch.setattr(ptouch.LabelPrinter, "_generate_raster", spy)
    monkeypatch.setattr("app.printer_backends.ptouch_backend.query_preflight", preflight)
    monkeypatch.setattr("app.printer_backends.ptouch_backend._ptouch_print", capture)
    backend = PTouchBackend(host="192.0.2.95", model_id=model_id, ipp_transport=_refusing())
    await backend.print_image(image, TapeRegistry.lookup_pt(tape_mm, MediaType.LAMINATED))
    (raster_image, dpi), *_ = seen
    rows = [
        y
        for y in range(raster_image.height)
        if any(raster_image.getpixel((x, y)) == 0 for x in range(raster_image.width))
    ]
    cols = [
        x
        for x in range(raster_image.width)
        if any(raster_image.getpixel((x, y)) == 0 for y in range(raster_image.height))
    ]
    width = (rows[-1] - rows[0] + 1) / dpi * 25.4
    length = (cols[-1] - cols[0] + 1) / dpi * 25.4
    return width, length, dpi


@pytest.mark.parametrize("tape_mm", [12, 24])
async def test_a_pt_p900w_prints_a_label_as_large_as_a_pt_p750w(
    monkeypatch: pytest.MonkeyPatch, tape_mm: int
) -> None:
    w750, l750, dpi750 = await _printed_mm(monkeypatch, "PT-P750W", tape_mm)
    w900, l900, dpi900 = await _printed_mm(monkeypatch, "PT-P900W", tape_mm)
    assert (dpi750, dpi900) == (180, 360)
    assert w750 > 0.6 * tape_mm  # the label fills most of the tape's printable band
    one_dot = 25.4 / 180
    assert abs(w900 - w750) <= one_dot  # across the tape: same width, within one dot
    assert abs(l900 - l750) <= one_dot  # along the tape: no doubled length either


def test_the_origin_of_the_image_decides_the_scaling_not_its_height() -> None:
    """Whole-branch review 1.8.0, M3: the caller says at which resolution the image was drawn.

    The test label is drawn at the model's own pins (``test_label_band``, ``drawn_dpi=360``) and
    passes as is, even when it is no taller than the 180 dpi band; a layout engine label
    (``drawn_dpi=180``, the default) is scaled by two, whatever its height.
    """
    backend = PTouchBackend(host="192.0.2.96", model_id="PT-P900W")
    drawn = Image.new("1", (400, 70), 0)  # as high as the 180 dpi band, but drawn at 360 dpi
    assert backend.at_head_resolution(drawn, drawn_dpi=360) is drawn
    tall = Image.new("1", (400, 150), 0)  # 150 = the PT-P900W's pins on 12 mm tape
    assert backend.at_head_resolution(tall, drawn_dpi=360) is tall
    half = Image.new("1", (400, 35), 0)
    assert backend.at_head_resolution(half).size == (800, 70)
    assert backend.at_head_resolution(drawn).size == (800, 140)


async def _sent_length_mm(
    monkeypatch: pytest.MonkeyPatch, model_id: str, image: Image.Image, **kw: Any
) -> float:
    """The length along the tape of the raster ``ptouch`` builds for *image* (12 mm tape)."""
    seen: list[tuple[Image.Image, int]] = []
    real = ptouch.LabelPrinter._generate_raster

    def spy(self: Any, img_1bit: Image.Image, tape_config: Any) -> bytes:
        seen.append((img_1bit.copy(), int(self.RESOLUTION_DPI)))
        return real(self, img_1bit, tape_config)

    def capture(host: str, port: int, img: Image.Image, mm: int, **k: Any) -> None:
        ptouch_raw._WRITE_ONE(host, port, img, mm, connection=ptouch_raw._CaptureConnection(), **k)

    async def preflight(host: str, **_: Any) -> PreflightStatus:
        return PreflightStatus(hr_printer_status="idle", loaded_tape_mm=12)

    monkeypatch.setattr(ptouch.LabelPrinter, "_generate_raster", spy)
    monkeypatch.setattr("app.printer_backends.ptouch_backend.query_preflight", preflight)
    monkeypatch.setattr("app.printer_backends.ptouch_backend._ptouch_print", capture)
    backend = PTouchBackend(host="192.0.2.95", model_id=model_id, ipp_transport=_refusing())
    await backend.print_image(image, TapeRegistry.lookup_pt(12, MediaType.LAMINATED), **kw)
    (raster_image, dpi), *_ = seen
    return raster_image.width / dpi * 25.4


async def test_a_label_half_the_band_high_prints_at_its_real_length_on_a_pt_p900w(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 180 dpi label 700 mm long and half the band high: 700 mm on the tape, not refused as
    1400 mm (the length check used to scale the already scaled image a second time)."""
    image = Image.new("1", (round(700 / 25.4 * 180), 35), 1)
    for model in ("PT-P750W", "PT-P900W"):
        assert await _sent_length_mm(monkeypatch, model, image) == pytest.approx(700.0, abs=0.5)


async def test_a_label_drawn_at_the_head_resolution_is_sent_as_drawn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    image = Image.new("1", (720, 70), 1)  # 720 dots at 360 dpi = 50.8 mm
    length = await _sent_length_mm(monkeypatch, "PT-P900W", image, drawn_dpi=360)
    assert length == pytest.approx(50.8, abs=0.1)


def test_a_resolution_that_is_no_whole_multiple_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.printer_models.pt import PTP750WDriver

    class Odd:
        RESOLUTION_DPI = 300

    monkeypatch.setattr(PTP750WDriver, "ptouch_class", Odd)
    with pytest.raises(ValueError, match="whole factor"):
        PTouchBackend(host="192.0.2.97", model_id="PT-P750W")


def test_the_length_check_measures_a_scaled_label_at_its_real_length() -> None:
    """A 180 dpi label 700 mm long is 700 mm on a PT-P900W too, at submit and at the send."""
    backend = PTouchBackend(host="192.0.2.98", model_id="PT-P900W")
    spec = TapeRegistry.lookup_pt(12, MediaType.LAMINATED)
    image = Image.new("1", (round(700 / 25.4 * 180), 70), 1)
    (length,) = backend.check_label_lengths([image], spec)
    assert length == pytest.approx(700.0, abs=0.5)
    half = Image.new("1", (round(700 / 25.4 * 180), 35), 1)
    (length,) = backend.check_label_lengths([half], spec)
    assert length == pytest.approx(700.0, abs=0.5)
    at_head = Image.new("1", (round(700 / 25.4 * 360), 150), 1)
    (length,) = backend.check_label_lengths([at_head], spec, drawn_dpi=360)
    assert length == pytest.approx(700.0, abs=0.5)
