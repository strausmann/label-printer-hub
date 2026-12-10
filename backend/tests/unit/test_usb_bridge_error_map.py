# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The USB bridge turns a P-touch's error bytes into ``hrPrinterDetectedErrorState`` bits.

The hub refuses a job on every blocking bit (``HARD_ERROR_FLAGS``). So every error the hub's own
status block knows (``PrinterError``) must come out of the bridge as a blocking bit, except the
two that are no fault: weak batteries (a warning) and a printer in use (it is busy, not broken).
The bridge is a standalone script, so it is loaded by path; its own tests do not import the hub.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path
from types import ModuleType

import pytest
from app.printer_backends.post_send import HARD_ERROR_FLAGS
from app.printer_backends.snmp_helper import decode_error_flags
from app.services.status_block import PrinterError

pytestmark = pytest.mark.repo_guard

_BRIDGE = Path(__file__).resolve().parents[3] / "examples" / "usb-bridge" / "ptouch_bridge.py"
# Not an error of the printer the hub could act on: a warning, and a transient busy state.
_NOT_BLOCKING = {PrinterError.WEAK_BATTERIES, PrinterError.PRINTER_IN_USE}


def _load_bridge() -> ModuleType:
    os.environ.setdefault("STATE_DIRECTORY", tempfile.mkdtemp(prefix="bridge-state-"))
    spec = importlib.util.spec_from_file_location("ptouch_bridge_under_test", _BRIDGE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


bridge = _load_bridge()


def _status(error: PrinterError) -> bytes:
    b = bytearray(32)
    b[0:3] = b"\x80\x20\x42"
    b[8], b[9] = int(error) & 0xFF, (int(error) >> 8) & 0xFF
    b[10], b[11] = 12, 0x01  # 12 mm laminated tape loaded: the tape itself is no fault
    return bytes(b)


_BITS = [e for e in PrinterError if e != PrinterError.NONE]


@pytest.mark.parametrize("error", _BITS, ids=lambda e: e.name)
def test_every_error_of_the_hub_is_a_blocking_snmp_bit(error: PrinterError) -> None:
    flags = decode_error_flags(bridge.error_bits(_status(error)))
    blocking = [f for f in flags if f in HARD_ERROR_FLAGS]
    if error in _NOT_BLOCKING:
        assert blocking == []
    else:
        assert blocking, f"{error.name} reaches the hub as {flags}: no job is refused"


def test_a_printer_without_an_error_has_no_bit() -> None:
    assert decode_error_flags(bridge.error_bits(_status(PrinterError.NONE))) == []


def test_weak_batteries_stay_a_warning() -> None:
    flags = decode_error_flags(bridge.error_bits(_status(PrinterError.WEAK_BATTERIES)))
    assert flags == ["lowPaper"]


def test_an_open_cover_reaches_the_hub_as_the_cover_not_as_missing_tape() -> None:
    """The PT-D600 reads width 0 / media 0x00 with the cover open too (#495)."""
    from app.printer_backends.exceptions import PrinterCoverOpenError
    from app.printer_backends.post_send import raise_for_error_flags

    b = bytearray(_status(PrinterError.NONE))
    b[9], b[10], b[11] = 0x10, 0, 0
    flags = decode_error_flags(bridge.error_bits(bytes(b)))
    assert flags == ["doorOpen"]
    with pytest.raises(PrinterCoverOpenError):
        raise_for_error_flags(flags)
