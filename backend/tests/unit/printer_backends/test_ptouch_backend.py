# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any, ClassVar
from unittest.mock import MagicMock

import ptouch
import pytest
from app.models.tape import TapeSpec
from app.printer_backends.base import PrinterBackend
from app.printer_backends.exceptions import (
    PrinterCoverOpenError,
    PrinterOfflineError,
    PrintFailedError,
    TapeEmptyError,
    TapeMismatchError,
)
from app.printer_backends.ptouch_backend import PTouchBackend
from app.printer_models.pt import PTP750WDriver
from app.printer_models.registry import ModelRegistry
from app.services.status_block import MediaType
from PIL import Image

from tests._helpers.status import make_status_block


@pytest.fixture
def tape_24() -> TapeSpec:
    return TapeSpec(
        width_mm=24,
        media_type=MediaType.LAMINATED,
        print_area_pins=128,
        print_area_dots=128,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=24.5,
    )


@pytest.fixture
def img_128() -> Image.Image:
    return Image.new("1", (200, 128))


def test_satisfies_protocol() -> None:
    assert isinstance(PTouchBackend(host="1.2.3.4", model_id="PT-P750W"), PrinterBackend)


def test_backend_id() -> None:
    assert PTouchBackend(host="x", model_id="PT-P750W").backend_id == "ptouch"


def test_constructor_rejects_empty_host() -> None:
    with pytest.raises(ValueError):
        PTouchBackend(host="", model_id="PT-P750W")


def test_constructor_rejects_unknown_model() -> None:
    from app.printer_models.registry import ModelRegistry

    ModelRegistry.ensure_discovered()
    known = sorted(
        d.model_id
        for d in (e if isinstance(e, type) else type(e) for e in ModelRegistry.all())
        if d.backend == "ptouch"
    )
    # The registry's seven P-touch drivers (#413, PT-D600), not a map of the backend.
    assert known == [
        "PT-D600",
        "PT-E550W",
        "PT-P750W",
        "PT-P900",
        "PT-P900W",
        "PT-P910BT",
        "PT-P950NW",
    ]
    with pytest.raises(ValueError) as exc:
        PTouchBackend(host="x", model_id="Imaginary-9000")
    assert str(exc.value) == f"Unknown printer_model 'Imaginary-9000'; known: {known}"


async def test_query_status_delegates_to_socket_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    healthy = make_status_block(loaded_tape_mm=24)

    async def fake_query(host: str, port: int, *, timeout_s: float):
        assert host == "192.0.2.10"
        assert port == 9100
        return healthy

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_status_over_socket",
        fake_query,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    status = await backend.query_status()
    assert status is healthy


async def test_query_status_retries_on_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = {"n": 0}

    async def fake_query(*_a, **_kw):
        attempts["n"] += 1
        raise PrinterOfflineError("nope")

    async def fast_sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_status_over_socket",
        fake_query,
    )
    monkeypatch.setattr("asyncio.sleep", fast_sleep)
    backend = PTouchBackend(host="x", model_id="PT-P750W")
    with pytest.raises(PrinterOfflineError):
        await backend.query_status()
    assert attempts["n"] == 3


async def test_print_image_validates_status_first(
    monkeypatch: pytest.MonkeyPatch,
    img_128: Image.Image,
    tape_24: TapeSpec,
) -> None:
    # print_image now goes through preflight_check (SNMP-based), not
    # query_status_over_socket (ESC i S, unreliable in idle). Monkeypatch
    # query_preflight to return a noPaper condition.
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="other",
            loaded_tape_mm=0,
            error_flags=["noPaper"],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    ptouch_print = MagicMock()
    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend._ptouch_print",
        ptouch_print,
    )
    backend = PTouchBackend(host="x", model_id="PT-P750W")
    with pytest.raises(TapeEmptyError):
        await backend.print_image(img_128, tape_24)
    ptouch_print.assert_not_called()


async def test_print_image_raises_tape_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    img_128: Image.Image,
    tape_24: TapeSpec,
) -> None:
    # preflight returns loaded_tape_mm=12; tape_spec.width_mm=24 → mismatch.
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="idle",
            loaded_tape_mm=12,
            error_flags=[],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    backend = PTouchBackend(host="x", model_id="PT-P750W")
    with pytest.raises(TapeMismatchError) as exc:
        await backend.print_image(img_128, tape_24)
    assert exc.value.expected_mm == 24
    assert exc.value.loaded_mm == 12


async def test_print_image_invokes_ptouch_when_healthy(
    monkeypatch: pytest.MonkeyPatch,
    img_128: Image.Image,
    tape_24: TapeSpec,
) -> None:
    # Healthy preflight: loaded_tape_mm=24 matches tape_spec.width_mm=24, no errors.
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="idle",
            loaded_tape_mm=24,
            error_flags=[],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    captured: dict[str, Any] = {}

    def fake_print(
        host,
        port,
        image,
        tape_mm,
        *,
        model_id,
        auto_cut,
        high_resolution,
        half_cut=False,
        last_page=True,
    ):
        captured["host"] = host
        captured["port"] = port
        captured["tape_mm"] = tape_mm
        captured["model_id"] = model_id
        captured["auto_cut"] = auto_cut
        captured["high_resolution"] = high_resolution

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend._ptouch_print",
        fake_print,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    await backend.print_image(img_128, tape_24, auto_cut=True, high_resolution=False)
    assert captured["host"] == "192.0.2.10"
    assert captured["port"] == 9100
    assert captured["tape_mm"] == 24
    assert captured["model_id"] == "PT-P750W"
    assert captured["auto_cut"] is True


async def test_print_image_wraps_ptouch_exception(
    monkeypatch: pytest.MonkeyPatch,
    img_128: Image.Image,
    tape_24: TapeSpec,
) -> None:
    import ptouch as _ptouch

    # Healthy preflight — the exception comes from the actual print call.
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="idle",
            loaded_tape_mm=24,
            error_flags=[],
        )

    def fake_print(*_a, **_kw):
        raise _ptouch.PrinterWriteError("disk full")

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend._ptouch_print",
        fake_print,
    )
    backend = PTouchBackend(host="x", model_id="PT-P750W")
    with pytest.raises(PrintFailedError) as exc:
        await backend.print_image(img_128, tape_24)
    assert "disk full" not in str(exc.value)  # the library message goes to the log (#234)
    assert isinstance(exc.value.__cause__, _ptouch.PrinterWriteError)


def test_from_settings_reads_pt750w_host() -> None:
    class S:
        pt750w_host = "192.0.2.10"
        pt750w_port = 9100
        printer_model = "PT-P750W"

    backend = PTouchBackend.from_settings(S())
    assert backend.host == "192.0.2.10"


def test_from_settings_empty_host_raises() -> None:
    class S:
        pt750w_host = ""
        pt750w_port = 9100
        printer_model = "PT-P750W"

    with pytest.raises(ValueError, match="pt750w_host"):
        PTouchBackend.from_settings(S())


def test_tape_class_map_uses_generic_ptouch_tape_classes() -> None:
    """Hardware smoke revealed PTP750W.get_tape_config() rejects LaminatedTape*mm
    subclasses (raises ValueError). Only the generic Tape*mm classes are
    whitelisted by the ptouch library. This test pins the dict to the
    generic flavour so the regression doesn't come back.
    """
    import ptouch
    from app.printer_backends.ptouch_backend import _PTOUCH_TAPE_CLASSES

    assert _PTOUCH_TAPE_CLASSES[12] is ptouch.Tape12mm
    assert _PTOUCH_TAPE_CLASSES[24] is ptouch.Tape24mm
    assert _PTOUCH_TAPE_CLASSES[18] is ptouch.Tape18mm
    # The whole set must be generic (no LaminatedTape subclass anywhere)
    for tape_mm, tape_cls in _PTOUCH_TAPE_CLASSES.items():
        assert "Laminated" not in tape_cls.__name__, (
            f"_PTOUCH_TAPE_CLASSES[{tape_mm}] = {tape_cls.__name__} — "
            "must be generic Tape*mm, ptouch's PT-Series whitelist rejects "
            "LaminatedTape*mm subclasses (verified on real hardware)."
        )


# ---------------------------------------------------------------------------
# preflight_check() — SNMP-based pre-print validation
# ---------------------------------------------------------------------------


async def test_preflight_check_returns_preflight_status_on_healthy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="idle",
            loaded_tape_mm=12,
            error_flags=[],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    pf = await backend.preflight_check()
    assert pf.loaded_tape_mm == 12
    assert pf.hr_printer_status == "idle"


async def test_preflight_check_raises_tape_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="other",
            loaded_tape_mm=None,
            error_flags=["noPaper"],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    with pytest.raises(TapeEmptyError):
        await backend.preflight_check()


async def test_preflight_check_raises_cover_open(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="other",
            loaded_tape_mm=12,
            error_flags=["doorOpen"],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    with pytest.raises(PrinterCoverOpenError):
        await backend.preflight_check()


async def test_preflight_check_wraps_snmp_failure_as_offline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.printer_backends.exceptions import SnmpQueryError

    async def fake_preflight(*_a, **_kw):
        raise SnmpQueryError("timed out")

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    with pytest.raises(PrinterOfflineError):
        await backend.preflight_check()


async def test_preflight_check_does_not_raise_tape_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """preflight_check is backend-agnostic; it returns loaded_tape_mm and
    lets the caller (PrintService) decide on mismatch."""
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="idle",
            loaded_tape_mm=12,
            error_flags=[],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    pf = await backend.preflight_check()
    # No exception — caller is responsible for raising TapeMismatchError
    assert pf.loaded_tape_mm == 12


# ---------------------------------------------------------------------------
# Phase 1i C-Fix: half_cut_supported capability + half_cut forwarding
# ---------------------------------------------------------------------------


def test_ptouch_backend_supports_half_cut() -> None:
    """PTouchBackend deklariert half_cut_supported=True (PT-Series Capability)."""
    assert PTouchBackend.half_cut_supported is True


async def test_print_image_passes_half_cut_to_ptouch(
    monkeypatch: pytest.MonkeyPatch,
    img_128: Image.Image,
    tape_24: TapeSpec,
) -> None:
    """half_cut wird an _ptouch_print durchgereicht."""
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="idle",
            loaded_tape_mm=24,
            error_flags=[],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    captured: dict[str, Any] = {}

    def fake_print(
        host,
        port,
        image,
        tape_mm,
        *,
        model_id,
        auto_cut,
        high_resolution,
        half_cut=False,
        last_page=True,
    ):
        captured["half_cut"] = half_cut
        captured["auto_cut"] = auto_cut

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend._ptouch_print",
        fake_print,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    await backend.print_image(img_128, tape_24, auto_cut=False, half_cut=True)
    assert captured["half_cut"] is True
    assert captured["auto_cut"] is False


async def test_print_image_half_cut_defaults_to_false(
    monkeypatch: pytest.MonkeyPatch,
    img_128: Image.Image,
    tape_24: TapeSpec,
) -> None:
    """half_cut=False ist der Default — bestehende Aufrufe ohne half_cut unberührt."""
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="idle",
            loaded_tape_mm=24,
            error_flags=[],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    captured: dict[str, Any] = {}

    def fake_print(
        host,
        port,
        image,
        tape_mm,
        *,
        model_id,
        auto_cut,
        high_resolution,
        half_cut=False,
        last_page=True,
    ):
        captured["half_cut"] = half_cut

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend._ptouch_print",
        fake_print,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    await backend.print_image(img_128, tape_24)
    assert captured["half_cut"] is False


# ---------------------------------------------------------------------------
# Phase 1i smoke-test live-bugs: last_page → feed propagation
# ---------------------------------------------------------------------------


async def test_print_image_passes_last_page_false_to_ptouch(
    monkeypatch: pytest.MonkeyPatch,
    img_128: Image.Image,
    tape_24: TapeSpec,
) -> None:
    """last_page=False muss an _ptouch_print als last_page=False durchgereicht werden.

    batch_dispatch berechnet use_last_page=False für alle außer dem letzten Item.
    Dieser Wert muss _ptouch_print erreichen, damit feed=False → ~5mm Half-Cut statt
    22.5mm Pre-Roll (ptouch-py LabelPrinter.print(feed=False)).
    """
    from app.printer_backends.snmp_helper import PreflightStatus

    async def fake_preflight(*_a, **_kw):
        return PreflightStatus(
            hr_printer_status="idle",
            loaded_tape_mm=24,
            error_flags=[],
        )

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend.query_preflight",
        fake_preflight,
    )
    captured: dict[str, Any] = {}

    def fake_ptouch_print(
        host,
        port,
        image,
        tape_mm,
        *,
        model_id,
        auto_cut,
        high_resolution,
        half_cut=False,
        last_page=True,
    ):
        captured["last_page"] = last_page

    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend._ptouch_print",
        fake_ptouch_print,
    )
    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")

    # Intermediate batch item — last_page=False → minimal feed
    await backend.print_image(img_128, tape_24, last_page=False)
    assert captured["last_page"] is False, (
        "last_page=False muss an _ptouch_print durchgereicht werden "
        "(feed=False in ptouch-py → ~5mm Halbschnitt statt 22.5mm Pre-Roll)"
    )

    # Final batch item — last_page=True → full feed
    captured.clear()
    await backend.print_image(img_128, tape_24, last_page=True)
    assert captured["last_page"] is True


def test_ptouch_print_calls_printer_with_feed_false(monkeypatch: pytest.MonkeyPatch) -> None:
    """_ptouch_print(last_page=False) → printer.print(feed=False).

    Verifiziert dass _ptouch_print das last_page Keyword korrekt als feed=last_page
    an die ptouch-Lib weitergibt. Das ist der direkte Fix für den 22.5mm Pre-Roll Bug.
    """
    import app.printer_backends.ptouch_raw as _raw
    import ptouch as _ptouch
    from app.printer_backends.ptouch_backend import _ptouch_print

    captured: dict[str, Any] = {}

    class FakeLabel:
        pass

    class FakePrinter:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            pass

        def print(self, label: Any, **kwargs: Any) -> None:
            captured.update(kwargs)

    # #413: the printer class comes from the driver.
    monkeypatch.setattr(PTP750WDriver, "ptouch_class", FakePrinter)

    # Patch ptouch.ConnectionNetwork, ptouch.Label so no real socket is opened
    fake_connection_cls = MagicMock(return_value=MagicMock())
    monkeypatch.setattr(_ptouch, "ConnectionNetwork", fake_connection_cls)
    monkeypatch.setattr(_ptouch, "Label", MagicMock(return_value=FakeLabel()))
    # Patch tape class to something callable
    monkeypatch.setattr(
        _raw,
        "_PTOUCH_TAPE_CLASSES",
        {24: MagicMock(return_value=object())},
    )

    img = Image.new("1", (200, 128))
    _ptouch_print(
        "192.0.2.10",
        9100,
        img,
        24,
        model_id="PT-P750W",
        auto_cut=True,
        high_resolution=False,
        half_cut=False,
        last_page=False,
    )
    assert captured.get("feed") is False, (
        f"_ptouch_print(last_page=False) muss feed=False an printer.print() weitergeben, "
        f"got: {captured}"
    )


def test_ptouch_print_calls_printer_with_feed_true_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_ptouch_print ohne last_page (default=True) → printer.print(feed=True).

    Sicherstellt dass der Default-Wert (last_page=True → feed=True → voller Feed)
    für bestehende Aufrufe unverändert bleibt.
    """
    import app.printer_backends.ptouch_raw as _raw
    import ptouch as _ptouch
    from app.printer_backends.ptouch_backend import _ptouch_print

    captured: dict[str, Any] = {}

    class FakePrinter:
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            pass

        def print(self, label: Any, **kwargs: Any) -> None:
            captured.update(kwargs)

    # #413: the printer class comes from the driver.
    monkeypatch.setattr(PTP750WDriver, "ptouch_class", FakePrinter)
    fake_connection_cls = MagicMock(return_value=MagicMock())
    monkeypatch.setattr(_ptouch, "ConnectionNetwork", fake_connection_cls)
    monkeypatch.setattr(_ptouch, "Label", MagicMock(return_value=object()))
    monkeypatch.setattr(
        _raw,
        "_PTOUCH_TAPE_CLASSES",
        {24: MagicMock(return_value=object())},
    )

    img = Image.new("1", (200, 128))
    _ptouch_print(
        "192.0.2.10",
        9100,
        img,
        24,
        model_id="PT-P750W",
        auto_cut=True,
        high_resolution=False,
        half_cut=False,
        # last_page defaults to True
    )
    assert captured.get("feed") is True, (
        f"_ptouch_print() ohne last_page muss feed=True (Default) senden, got: {captured}"
    )


# ---------------------------------------------------------------------------
# Phase 1k.2: print_images batch via ptouch.print_multi
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_print_images_calls_ptouch_print_multi(monkeypatch):
    """PTouchBackend.print_images → _ptouch_print_multi with all labels."""
    from app.printer_backends.ptouch_backend import PTouchBackend
    from app.printer_backends.snmp_helper import PreflightStatus
    from app.services.status_block import MediaType

    captured: dict[str, object] = {}

    async def fake_preflight(self, **kw):
        return PreflightStatus(hr_printer_status="idle", loaded_tape_mm=12, error_flags=[])

    def fake_ptouch_print_multi(host, port, images, tape_mm, **kwargs):
        captured["host"] = host
        captured["port"] = port
        captured["num_images"] = len(images)
        captured["tape_mm"] = tape_mm
        captured.update(kwargs)

    monkeypatch.setattr(PTouchBackend, "preflight_check", fake_preflight)
    monkeypatch.setattr(
        "app.printer_backends.ptouch_backend._ptouch_print_multi",
        fake_ptouch_print_multi,
    )

    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    tape_spec = TapeSpec(
        width_mm=12,
        media_type=MediaType.LAMINATED,
        print_area_pins=70,
        print_area_dots=70,
        bytes_per_raster=9,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=12.0,
    )
    images = [Image.new("1", (600, 70), color=1) for _ in range(3)]

    await backend.print_images(
        images,
        tape_spec,
        auto_cut=True,
        high_resolution=False,
        half_cut=True,
    )

    assert captured["host"] == "192.0.2.10"
    assert captured["port"] == 9100
    assert captured["num_images"] == 3
    assert captured["tape_mm"] == 12
    assert captured["model_id"] == "PT-P750W"
    assert captured["auto_cut"] is True
    assert captured["half_cut"] is True
    assert captured["high_resolution"] is False


@pytest.mark.anyio
async def test_print_images_raises_tape_mismatch_at_batch_start(monkeypatch):
    """If preflight tape != tape_spec.width_mm, batch fails atomically before print."""
    from app.printer_backends.exceptions import TapeMismatchError
    from app.printer_backends.ptouch_backend import PTouchBackend
    from app.printer_backends.snmp_helper import PreflightStatus
    from app.services.status_block import MediaType

    async def fake_preflight(self, **kw):
        return PreflightStatus(hr_printer_status="idle", loaded_tape_mm=18, error_flags=[])

    monkeypatch.setattr(PTouchBackend, "preflight_check", fake_preflight)
    # _ptouch_print_multi must NOT be called
    called = False

    def fake_pm(*a, **kw):
        nonlocal called
        called = True

    monkeypatch.setattr("app.printer_backends.ptouch_backend._ptouch_print_multi", fake_pm)

    backend = PTouchBackend(host="192.0.2.10", model_id="PT-P750W")
    tape_spec = TapeSpec(
        width_mm=12,
        media_type=MediaType.LAMINATED,
        print_area_pins=70,
        print_area_dots=70,
        bytes_per_raster=9,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=12.0,
    )
    images = [Image.new("1", (600, 70), color=1) for _ in range(2)]

    with pytest.raises(TapeMismatchError):
        await backend.print_images(images, tape_spec, half_cut=True)
    assert called is False


def test_ptouch_print_multi_passes_labels_array(monkeypatch):
    """_ptouch_print_multi constructs Labels[] and calls LabelPrinter.print_multi (no half cut)."""
    from app.printer_backends.ptouch_backend import _ptouch_print_multi

    captured: dict[str, object] = {}

    class FakeLabelPrinter:
        def __init__(self, *a, **kw):
            pass

        def print_multi(self, labels, **kwargs):
            captured["num_labels"] = len(labels)
            captured.update(kwargs)

    # #413: a test-only driver carries the fake class; monkeypatch restores the registry.
    class FakeDriver(PTP750WDriver):
        model_id = "PT-FAKE01"
        pjl_signatures: ClassVar[list[str]] = ["PT-FAKE01"]
        snmp_model_oid_value_substr = "PT-FAKE01"
        ptouch_class: ClassVar[type] = FakeLabelPrinter

    ModelRegistry.ensure_discovered()
    monkeypatch.setattr(ModelRegistry, "_models", [*ModelRegistry._models, FakeDriver])

    images = [Image.new("1", (600, 70), color=1) for _ in range(4)]
    _ptouch_print_multi(
        host="192.0.2.10",
        port=9100,
        images=images,
        tape_mm=12,
        model_id="PT-FAKE01",
        auto_cut=True,
        high_resolution=False,
        half_cut=False,
    )

    assert captured["num_labels"] == 4
    assert captured["half_cut"] is False
    assert captured["high_resolution"] is False


# ---------------------------------------------------------------------------
# _ptouch_errors: the hub's error never carries the printer's address (#234)
# ---------------------------------------------------------------------------

_HOST = "printer.example.invalid"


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (
            ptouch.PrinterTimeoutError(f"Connection to printer at {_HOST}:9100 timed out after 5s"),
            PrinterOfflineError,
        ),
        (
            ptouch.PrinterNetworkError(f"Cannot resolve hostname '{_HOST}'. Check the hostname."),
            PrinterOfflineError,
        ),
        (
            ptouch.PrinterNetworkError(f"Failed to connect to printer at {_HOST}:9100: refused"),
            PrinterOfflineError,
        ),
        (ptouch.PrinterNotFoundError(f"No printer at {_HOST}:9100"), PrinterOfflineError),
        (ptouch.PrinterConnectionError(f"Not connected to {_HOST}:9100"), PrinterOfflineError),
        (
            ptouch.PrinterWriteError(f"Failed to write to printer at {_HOST}:9100: broken"),
            PrintFailedError,
        ),
        (ptouch.PrinterPermissionError(f"Permission denied for {_HOST}:9100"), PrintFailedError),
    ],
    ids=["timeout", "resolve", "connect", "not_found", "connection", "write", "permission"],
)
def test_ptouch_errors_carry_no_address(exc: Exception, expected: type[Exception]) -> None:
    from app.printer_backends.ptouch_backend import _ptouch_errors

    with pytest.raises(expected) as caught, _ptouch_errors():
        raise exc
    assert _HOST not in str(caught.value)
    assert "9100" not in str(caught.value)
    assert caught.value.__cause__ is exc  # the full error stays on the chain for the log
