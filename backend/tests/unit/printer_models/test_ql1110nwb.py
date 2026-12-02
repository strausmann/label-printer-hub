# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Brother QL-1110NWB on continuous DK rolls: the QL-820NWB's widths plus 102 mm (#259).

The model is added in one place, its driver in ``app/printer_models/ql.py`` (ADR 0004). The tape
widths are per model (``supported_tapes``): the QL-820NWB's 62 mm head cannot print 102 mm, so a
series-wide table would offer a roll it cannot take.
"""

from __future__ import annotations

import subprocess
import sys

import pytest
from app.printer_models.ql import QL_DK_ENDLESS_TAPES, QL820NWBDriver
from app.printer_models.registry import ModelRegistry
from app.services.status_block import MediaType
from app.services.tape_registry import TapeRegistry, UnknownTapeError

QL1110 = "QL-1110NWB"
QL820 = "QL-820NWB"


@pytest.fixture(autouse=True)
def _discovered(monkeypatch: pytest.MonkeyPatch) -> None:
    # The package conftest empties ``_models``; walk the entry points again into that empty list.
    monkeypatch.setattr(ModelRegistry, "_discovered", False)
    ModelRegistry.ensure_discovered()


def test_ql1110nwb_registered_through_the_ql_entry_point() -> None:
    """A fresh process that never imports ``app.printer_models.ql`` finds the driver through the
    ``ql-series`` entry point, with the metadata the 102 mm roll needs."""
    code = (
        "import sys\n"
        "from app.printer_models.registry import ModelRegistry\n"
        "assert 'app.printer_models.ql' not in sys.modules\n"
        "ModelRegistry.ensure_discovered()\n"
        f"d = ModelRegistry.find_by_model_id({QL1110!r})\n"
        "assert d.__module__ == 'app.printer_models.ql', d.__module__\n"
        "assert d.backend == 'brother_ql' and d.family == 'ql'\n"
        "assert d.dpi == (300, 300) and d.print_head_pins == 1164\n"
        "assert [t.width_mm for t in d.supported_tapes] == [12, 29, 38, 50, 54, 62, 102]\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False
    )
    assert result.returncode == 0, result.stderr


def test_ql1110nwb_declares_its_metadata() -> None:
    driver = ModelRegistry.find_by_model_id(QL1110)
    assert driver.pjl_signatures == [QL1110]
    assert driver.snmp_model_oid_value_substr == QL1110
    assert driver.untested is True  # type: ignore[attr-defined]  # no print on hardware yet
    assert driver.has_cutter is True  # type: ignore[attr-defined]
    assert driver.two_color is False  # type: ignore[attr-defined]  # brother_ql: two_color=False
    spec = driver.supported_tapes[-1]  # type: ignore[attr-defined]
    assert spec.width_mm == 102
    assert spec.media_type is MediaType.CONTINUOUS_LENGTH_TAPE
    assert spec.print_area_pins == spec.print_area_dots == 1164
    assert spec.bytes_per_raster == 146


def test_ql820nwb_keeps_its_tapes() -> None:
    assert QL820NWBDriver.supported_tapes == QL_DK_ENDLESS_TAPES
    assert 102 not in {t.width_mm for t in QL820NWBDriver.supported_tapes}


def test_snmp_signature_resolves_ql1110nwb() -> None:
    assert ModelRegistry.find_by_snmp_oid_value(f"Brother {QL1110}").model_id == QL1110
    pjl = f"MFG:Brother;CMD:PJL;MDL:{QL1110};CLS:PRINTER;"
    assert ModelRegistry.find_by_pjl(pjl).model_id == QL1110
    # the QL-820NWB still resolves to its own driver
    assert ModelRegistry.find_by_snmp_oid_value(f"Brother {QL820}").model_id == QL820


def test_102_mm_refused_on_ql820nwb() -> None:
    with pytest.raises(UnknownTapeError):
        TapeRegistry.lookup_ql(QL820, 102, MediaType.CONTINUOUS_LENGTH_TAPE)


def test_102_mm_found_for_ql1110nwb() -> None:
    spec = TapeRegistry.lookup_ql(QL1110, 102, MediaType.CONTINUOUS_LENGTH_TAPE)
    assert spec.width_mm == 102
    assert spec.print_area_dots == 1164


def test_ql1110nwb_takes_the_ql820nwb_rolls_plus_102_mm() -> None:
    """The QL-1110NWB is the wide model of the same family: every continuous DK roll the
    QL-820NWB takes fits it too (62 mm for Grocy labels), plus 102 mm."""
    narrow = [t.width_mm for t in ModelRegistry.supported_tapes(QL1110) if t.width_mm != 102]
    assert narrow == [t.width_mm for t in QL_DK_ENDLESS_TAPES]
    assert ModelRegistry.supported_tapes(QL1110)[: len(QL_DK_ENDLESS_TAPES)] == QL_DK_ENDLESS_TAPES


def test_62_mm_found_for_ql1110nwb() -> None:
    spec = TapeRegistry.lookup_ql(QL1110, 62, MediaType.CONTINUOUS_LENGTH_TAPE)
    assert spec.width_mm == 62
    assert spec.print_area_dots == 696


def test_ql1110nwb_has_no_die_cut_roll() -> None:
    """Die-cut rolls are refused on every QL model (``media_type_mismatch``)."""
    with pytest.raises(UnknownTapeError):
        TapeRegistry.lookup_ql(QL1110, 62, MediaType.DIE_CUT_LABEL)


def test_lookup_ql_of_an_unknown_model_is_an_unknown_tape() -> None:
    with pytest.raises(UnknownTapeError):
        TapeRegistry.lookup_ql("QL-9999", 62, MediaType.CONTINUOUS_LENGTH_TAPE)


@pytest.mark.anyio
async def test_queue_printer_looks_the_tape_up_for_its_own_model() -> None:
    from unittest.mock import AsyncMock, MagicMock

    from PIL import Image

    backend = MagicMock()
    backend.print_image = AsyncMock()
    driver = ModelRegistry.find_by_model_id(QL1110)(backend=backend)  # type: ignore[call-arg]
    printer = driver.make_queue_printer(TapeRegistry())  # type: ignore[attr-defined]
    await printer.print_image(Image.new("1", (1164, 400), 1), tape_mm=102)
    assert backend.print_image.call_args.args[1].width_mm == 102
    with pytest.raises(UnknownTapeError):
        await (
            QL820NWBDriver(backend=backend)
            .make_queue_printer(TapeRegistry())
            .print_image(Image.new("1", (696, 400), 1), tape_mm=102)
        )


def test_supported_tapes_is_the_one_driver_lookup() -> None:
    """Review minor 3: tape registry, QL backend and test label share this lookup."""
    assert ModelRegistry.supported_tapes(QL820) == QL_DK_ENDLESS_TAPES
    widths = [t.width_mm for t in ModelRegistry.supported_tapes(QL1110)]
    assert widths == [12, 29, 38, 50, 54, 62, 102]
    assert ModelRegistry.supported_tapes("QL-9999") == ()
