# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""QL-1110NWB, 102 mm continuous DK: the real ``brother_ql`` conversion (#259).

The installed brother-ql-next 0.12.0 knows the model (301-35434 dots) and the label ``"102"``
(1164 printable dots at 300 dpi). The label lists ``restricted_to_models`` without the QL-1110NWB.
It still converts because nothing in 0.12.0 reads that list: ``convert()`` never checks it, and
``Label.works_with_model`` (the only code that reads it) has no caller in the package.
``test_convert_accepts_label_102_for_ql1110nwb_at_1164_px_without_resize`` pins that: it turns red
if a later release starts checking the list in ``convert()`` without adding the model to it.
"""

from __future__ import annotations

import logging

import pytest
from app.printer_backends import brother_ql_backend
from app.printer_backends.brother_ql_backend import (
    BrotherQLBackend,
    _pad_to_min_length,
    _ql_label_of,
)
from app.printer_backends.exceptions import PrintFailedError
from app.printer_models.registry import ModelRegistry
from app.schemas.label_layout import LabelOrientation
from app.services.status_block import MediaType
from app.services.tape_registry import TapeRegistry
from brother_ql.conversion import convert
from brother_ql.raster import BrotherQLRaster
from PIL import Image

QL1110 = "QL-1110NWB"


@pytest.fixture(autouse=True)
def _discovered() -> None:
    ModelRegistry.ensure_discovered()


def _spec_102():  # type: ignore[no-untyped-def]
    return TapeRegistry.lookup_ql(QL1110, 102, MediaType.CONTINUOUS_LENGTH_TAPE)


def test_convert_accepts_label_102_for_ql1110nwb_at_1164_px_without_resize(
    caplog: pytest.LogCaptureFixture,
) -> None:
    qlr = BrotherQLRaster(QL1110)
    with caplog.at_level(logging.WARNING, logger="brother_ql"):
        convert(qlr, [Image.new("1", (1164, 400), 1)], "102", cut=True, red=False)
    assert qlr.data
    assert not [r for r in caplog.records if "resize" in r.getMessage().lower()]


def test_minimum_length_is_301_dots_for_ql1110nwb() -> None:
    short = Image.new("1", (1164, 120), 0)
    padded = _pad_to_min_length(short, QL1110, "102")
    assert padded.size == (1164, 301)
    assert padded.getpixel((10, 10)) == 0  # content kept at the top
    assert padded.getpixel((10, 300)) == 255  # padding is white
    # 301 rows go through the library; 300 would be refused (``BrotherQLRasterError``).
    convert(BrotherQLRaster(QL1110), [padded], "102", red=False)


@pytest.mark.anyio
async def test_ql1110nwb_prints_102_mm_through_the_backend(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The real ``print_image`` (mock transport): the raster is 1164 dots wide, nothing resized."""
    seen: list[Image.Image] = []
    sent: list[bytes] = []
    real = brother_ql_backend.convert

    def spy(qlr, images, *args, **kwargs):  # type: ignore[no-untyped-def]
        seen.extend(images)
        return real(qlr, images, *args, **kwargs)

    monkeypatch.setattr(brother_ql_backend, "convert", spy)
    monkeypatch.setattr(
        brother_ql_backend, "_helpers_send", lambda data, ident, **k: sent.append(bytes(data))
    )
    backend = BrotherQLBackend(host="192.0.2.11", model_id=QL1110)
    image = Image.new("1", (1164, 500), 1)
    with caplog.at_level(logging.WARNING, logger="brother_ql"):
        await backend.print_image(image, _spec_102(), orientation=LabelOrientation.ACROSS)

    (sent_image,) = seen
    assert sent_image.size == (1164, 500)  # the label's printable width: convert keeps it
    assert not [r for r in caplog.records if "resize" in r.getMessage().lower()]
    (raster,) = sent
    assert raster.startswith(b"\x1bia\x01")  # raster mode: the job went out


@pytest.mark.anyio
async def test_ql1110nwb_along_label_is_turned_to_the_1164_dot_band(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Image.Image] = []
    real = brother_ql_backend.convert

    def spy(qlr, images, *args, **kwargs):  # type: ignore[no-untyped-def]
        seen.extend(images)
        return real(qlr, images, *args, **kwargs)

    monkeypatch.setattr(brother_ql_backend, "convert", spy)
    monkeypatch.setattr(brother_ql_backend, "_helpers_send", lambda *a, **k: None)
    band = Image.new("1", (900, 1164), 1)
    await BrotherQLBackend(host="192.0.2.11", model_id=QL1110).print_image(
        band, _spec_102(), orientation=LabelOrientation.ALONG
    )
    assert seen[0].size == (1164, 900)


def test_label_102_mapped_for_the_ql1110nwb() -> None:
    assert _ql_label_of(_spec_102(), QL1110) == "102"


def test_102_mm_refused_before_sending_on_the_ql820nwb() -> None:
    """A 102 mm spec handed to a QL-820NWB backend never reaches the library."""
    with pytest.raises(PrintFailedError) as caught:
        _ql_label_of(_spec_102(), "QL-820NWB")
    assert caught.value.nothing_sent is True
    assert "102" in str(caught.value)


@pytest.mark.anyio
async def test_ql820nwb_print_of_a_102_mm_spec_sends_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[bytes] = []
    monkeypatch.setattr(brother_ql_backend, "_helpers_send", lambda d, i, **k: sent.append(d))
    with pytest.raises(PrintFailedError):
        await BrotherQLBackend(host="192.0.2.11", model_id="QL-820NWB").print_image(
            Image.new("1", (1164, 400), 1), _spec_102(), orientation=LabelOrientation.ACROSS
        )
    assert sent == []


def _spec_62():  # type: ignore[no-untyped-def]
    return TapeRegistry.lookup_ql(QL1110, 62, MediaType.CONTINUOUS_LENGTH_TAPE)


def test_label_62_mapped_for_the_ql1110nwb() -> None:
    """Grocy labels on 62 mm: the QL-1110NWB takes the QL-820NWB's rolls."""
    assert _ql_label_of(_spec_62(), QL1110) == "62"


@pytest.mark.anyio
async def test_ql1110nwb_prints_62_mm_through_the_backend(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The real conversion on the wide head: 696 dots, nothing resized, the raster goes out."""
    seen: list[Image.Image] = []
    sent: list[bytes] = []
    real = brother_ql_backend.convert

    def spy(qlr, images, *args, **kwargs):  # type: ignore[no-untyped-def]
        seen.extend(images)
        return real(qlr, images, *args, **kwargs)

    monkeypatch.setattr(brother_ql_backend, "convert", spy)
    monkeypatch.setattr(
        brother_ql_backend, "_helpers_send", lambda data, ident, **k: sent.append(bytes(data))
    )
    with caplog.at_level(logging.WARNING, logger="brother_ql"):
        await BrotherQLBackend(host="192.0.2.11", model_id=QL1110).print_image(
            Image.new("1", (696, 200), 1), _spec_62(), orientation=LabelOrientation.ACROSS
        )
    (sent_image,) = seen
    assert sent_image.size[0] == 696
    assert sent_image.size[1] >= 301  # padded to the QL-1110NWB's minimum length
    assert not [r for r in caplog.records if "resize" in r.getMessage().lower()]
    (raster,) = sent
    assert raster.startswith(b"\x1bia\x01")
