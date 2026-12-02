# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every driver declares its model metadata, and the P-touch class comes from it (#413).

The six pairs below are the class map ``ptouch_raw._PTOUCH_PRINTER_CLASSES`` held before Task 20b
(``37905277``), frozen here: each model it wired must keep a driver with the same ``ptouch`` class,
so a stored printer row of that model stays wired (controller ruling V2).
"""

from __future__ import annotations

import importlib.util
from typing import Any

import ptouch
import pytest
from app.models.tape import TapeSpec
from app.printer_models.pt import PT_HS_2_1_TAPES, PT_TZE_TAPES, PTP750WDriver
from app.printer_models.ql import QL_DK_ENDLESS_TAPES, QL820NWBDriver
from app.printer_models.registry import ModelNotFoundError, ModelRegistry

FORMER_MAP: dict[str, type] = {
    "PT-P750W": ptouch.PTP750W,
    "PT-E550W": ptouch.PTE550W,
    "PT-P900": ptouch.PTP900,
    "PT-P900W": ptouch.PTP900W,
    "PT-P910BT": ptouch.PTP910BT,
    "PT-P950NW": ptouch.PTP950NW,
}
UNTESTED = ("PT-E550W", "PT-P900", "PT-P900W", "PT-P910BT", "PT-P950NW")


@pytest.fixture(autouse=True)
def _discovered(monkeypatch: pytest.MonkeyPatch) -> None:
    # The package conftest empties ``_models``; walk the entry points again into that empty list.
    monkeypatch.setattr(ModelRegistry, "_discovered", False)
    ModelRegistry.ensure_discovered()


def _drivers() -> list[type[Any]]:
    return [e if isinstance(e, type) else type(e) for e in ModelRegistry.all()]


def test_every_driver_declares_its_metadata() -> None:
    drivers = _drivers()
    assert drivers
    for driver in drivers:
        assert driver.backend in ("ptouch", "brother_ql"), driver
        assert driver.family in ("pt", "ql"), driver
        assert (driver.backend == "ptouch") == (driver.family == "pt"), driver
        assert driver.supported_tapes, driver
        assert all(isinstance(t, TapeSpec) for t in driver.supported_tapes), driver
        assert isinstance(driver.has_cutter, bool), driver
        assert isinstance(driver.two_color, bool), driver
        assert isinstance(driver.untested, bool), driver
        if driver.backend == "ptouch":
            assert isinstance(driver.ptouch_class, type), driver
            assert set(driver.supported_tapes) <= set(PT_TZE_TAPES + PT_HS_2_1_TAPES), driver
            assert set(PT_TZE_TAPES) <= set(driver.supported_tapes), driver
            # dpi and pins as the library's class has them (read, never guessed).
            res = driver.ptouch_class.RESOLUTION_DPI
            assert driver.dpi == (res, res), driver
            assert driver.print_head_pins == driver.ptouch_class.TOTAL_PINS, driver
            assert driver.has_cutter is driver.ptouch_class.SUPPORTS_AUTO_CUT, driver
            assert driver.pjl_signatures == [driver.model_id], driver
            assert driver.snmp_model_oid_value_substr == driver.model_id, driver
    assert QL820NWBDriver.supported_tapes == QL_DK_ENDLESS_TAPES
    assert QL820NWBDriver.untested is False
    assert PTP750WDriver.untested is False


def test_heat_shrink_tubes_only_where_the_ptouch_class_takes_them() -> None:
    """A driver lists heat-shrink tubes only when its library class has a configuration for
    them; the PT-P910BT has none (``ptouch.printers.PTP910BT``)."""
    for driver in _drivers():
        if driver.backend != "ptouch":
            continue
        class_takes_hs = any("HeatShrink" in t.__name__ for t in driver.ptouch_class.PIN_CONFIGS)
        lists_hs = any(t in PT_HS_2_1_TAPES for t in driver.supported_tapes)
        assert lists_hs == class_takes_hs, driver.model_id
    assert not any(
        t in PT_HS_2_1_TAPES for t in ModelRegistry.find_by_model_id("PT-P910BT").supported_tapes
    )


def test_backend_resolution_is_fixed_at_construction(monkeypatch: pytest.MonkeyPatch) -> None:
    """The backend keeps its model's resolution: ``dpi`` does not look the driver up again."""
    from app.printer_backends.ptouch_backend import PTouchBackend

    backend = PTouchBackend(host="192.0.2.1", model_id="PT-P900W")
    monkeypatch.setattr(ModelRegistry, "_models", [])
    monkeypatch.setattr(ModelRegistry, "_discovered", True)
    assert backend.dpi == 360


def test_each_former_map_model_has_a_driver_with_the_same_ptouch_class() -> None:
    for model_id, ptouch_cls in FORMER_MAP.items():
        driver = ModelRegistry.find_by_model_id(model_id)
        assert driver.ptouch_class is ptouch_cls, model_id  # type: ignore[attr-defined]
        assert driver.backend == "ptouch", model_id  # type: ignore[attr-defined]


def test_former_map_models_are_marked_untested() -> None:
    for model_id in UNTESTED:
        assert ModelRegistry.find_by_model_id(model_id).untested is True, model_id  # type: ignore[attr-defined]


def test_the_untested_drivers_behave_as_the_pt_p750w_driver() -> None:
    for model_id in UNTESTED:
        driver = ModelRegistry.find_by_model_id(model_id)
        assert issubclass(driver, PTP750WDriver.__mro__[1]), model_id
        assert driver.make_queue_printer is PTP750WDriver.make_queue_printer  # type: ignore[attr-defined]


def test_a_pjl_string_resolves_to_the_longest_matching_signature() -> None:
    """``PT-P900`` is part of ``PT-P900W``: the device that names the longer id gets its driver."""
    for model_id in ("PT-P900W", "PT-P900", "PT-P950NW"):
        pjl = f"MFG:Brother;CMD:PJL;MDL:{model_id};CLS:PRINTER;"
        assert ModelRegistry.find_by_pjl(pjl).model_id == model_id
        assert ModelRegistry.find_by_snmp_oid_value(f"Brother {model_id}").model_id == model_id


def test_ptouch_class_comes_from_the_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.printer_backends.ptouch_backend import PTouchBackend, _ptouch_class

    class Fake:
        RESOLUTION_DPI = 540

    monkeypatch.setattr(PTP750WDriver, "ptouch_class", Fake)
    assert _ptouch_class("PT-P750W") is Fake
    assert PTouchBackend(host="192.0.2.1", model_id="PT-P750W").dpi == 540


def test_ptouch_class_of_a_ql_model_is_refused() -> None:
    from app.printer_backends.ptouch_backend import _ptouch_class

    with pytest.raises(ModelNotFoundError):
        _ptouch_class("QL-820NWB")


def test_unknown_ptouch_model_refused_with_the_registry_list() -> None:
    from app.printer_backends.ptouch_backend import PTouchBackend

    with pytest.raises(ValueError) as exc:
        PTouchBackend(host="192.0.2.1", model_id="Imaginary-9000")
    known = sorted(d.model_id for d in _drivers() if d.backend == "ptouch")
    # the six former models plus the PT-D600 (USB bridge, its driver subclasses the PT-P750W's)
    assert known == sorted([*FORMER_MAP, "PT-D600"])
    assert str(exc.value) == f"Unknown printer_model 'Imaginary-9000'; known: {known}"


def test_ptouch_backend_requires_model_id() -> None:
    from app.printer_backends.ptouch_backend import PTouchBackend

    with pytest.raises(TypeError):
        PTouchBackend(host="192.0.2.1")  # type: ignore[call-arg]


def test_brother_ql_backend_requires_model_id() -> None:
    from app.printer_backends.brother_ql_backend import BrotherQLBackend

    with pytest.raises(TypeError):
        BrotherQLBackend(host="192.0.2.1")  # type: ignore[call-arg]


def test_from_settings_requires_printer_model() -> None:
    from app.printer_backends.ptouch_backend import PTouchBackend

    class NoModel:
        pt750w_host = "192.0.2.10"
        pt750w_port = 9100

    with pytest.raises(ValueError, match="printer_model"):
        PTouchBackend.from_settings(NoModel())

    class P900W(NoModel):
        printer_model = "PT-P900W"

    assert PTouchBackend.from_settings(P900W()).dpi == 360


def test_test_label_uses_the_drivers_class_and_the_standard_class_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import test_label

    assert test_label._STANDARD_PT is ptouch.PTE550W
    assert test_label.test_label_band("ptouch", "PT-P900W", 24).dpi == 360
    assert test_label.test_label_band("ptouch", "PT-P750W", 24).dpi == 180
    # A model no driver claims falls back to the 128-pin, 180 dpi standard.
    assert test_label.test_label_band("ptouch", "PT-UNKNOWN", 24) == test_label.test_label_band(
        "ptouch", "PT-E550W", 24
    )

    class Fake:
        RESOLUTION_DPI = 777
        PIN_CONFIGS = ptouch.PTP750W.PIN_CONFIGS

    monkeypatch.setattr(PTP750WDriver, "ptouch_class", Fake)
    assert test_label.test_label_band("ptouch", "PT-P750W", 24).dpi == 777


def test_printer_model_registry_module_is_gone() -> None:
    assert importlib.util.find_spec("app.services.printer_model_registry") is None


def test_each_backend_has_exactly_one_default_model() -> None:
    # The model a new printer starts with is declared by the driver, not found by sorting (#457).
    for backend, model_id in (("ptouch", "PT-P750W"), ("brother_ql", "QL-820NWB")):
        defaults = [d.model_id for d in _drivers() if d.backend == backend and d.default_model]
        assert defaults == [model_id]


def test_the_pt_d600_is_tested_but_not_the_default() -> None:
    d600 = ModelRegistry.find_by_model_id("PT-D600")
    assert d600.untested is False
    assert d600.default_model is False  # it subclasses the PT-P750W driver, which is the default
