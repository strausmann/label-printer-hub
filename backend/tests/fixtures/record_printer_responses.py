# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The printer responses #413 must not change, and the recorder of their fixture.

``collect`` stores three printers with fixed ids and timestamps (a P-touch and a QL tape printer,
SNMP discovery off, and a disabled page printer, so no probe runs and nothing depends on time),
starts the hub and returns the raw body of every printer read: the admin list and detail, the
read list and detail and the capabilities of a tape and a page printer.

The fixture ``printer_responses_before_20b.json`` was recorded with this module on the code before
Task 20b (``37905277``) and is compared byte for byte by
``tests/integration/api/test_printer_responses_contract.py``. To record it again (only when a
response is meant to change):

    LABELYARD_RECORD_PRINTER_RESPONSES=1 uv run pytest \\
        tests/integration/api/test_printer_responses_contract.py

or ``uv run python tests/fixtures/record_printer_responses.py``, which runs exactly that.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

FIXTURE = Path(__file__).with_name("printer_responses_before_20b.json")
RECORD_ENV = "LABELYARD_RECORD_PRINTER_RESPONSES"

_AT = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
PT_ID = UUID("00000000-0000-4000-8000-0000000020b1")
QL_ID = UUID("00000000-0000-4000-8000-0000000020b2")
PAGE_ID = UUID("00000000-0000-4000-8000-0000000020b3")
ADMIN = "/api/v1/admin/printers"
READ = "/api/v1/printers"


def printer_rows() -> list[dict[str, object]]:
    """The stored printers the responses are read from (keyword arguments of ``Printer``)."""
    return [
        {
            "id": PT_ID,
            "name": "Contract tape",
            "slug": "contract-tape",
            "model": "PT-P750W",
            "backend": "ptouch",
            "connection": {"host": "192.0.2.61", "port": 9100, "snmp": {"discover": False}},
            "created_at": _AT,
            "updated_at": _AT,
        },
        {
            "id": QL_ID,
            "name": "Contract roll",
            "slug": "contract-roll",
            "model": "QL-820NWB",
            "backend": "brother_ql",
            "connection": {"host": "192.0.2.62", "port": 9100, "snmp": {"discover": False}},
            "created_at": _AT,
            "updated_at": _AT,
        },
        {
            "id": PAGE_ID,
            "name": "Contract page",
            "slug": "contract-page",
            "model": "",
            "backend": "ipp",
            "enabled": False,
            "connection": {"uri": "ipp://printer.example.invalid/ipp/print", "tls_verify": True},
            "created_at": _AT,
            "updated_at": _AT,
        },
    ]


def requests() -> list[tuple[str, str]]:
    """``(label, path)`` of every response the contract holds."""
    return [
        ("admin list", f"{ADMIN}?include_disabled=true"),
        ("admin detail tape", f"{ADMIN}/contract-tape"),
        ("admin detail roll", f"{ADMIN}/contract-roll"),
        ("admin detail page", f"{ADMIN}/contract-page"),
        ("read list", READ),
        ("read detail tape", f"{READ}/{PT_ID}"),
        ("read detail roll", f"{READ}/{QL_ID}"),
        ("read detail page", f"{READ}/{PAGE_ID}"),
        ("capabilities tape", f"{READ}/{PT_ID}/capabilities"),
        ("capabilities roll", f"{READ}/{QL_ID}/capabilities"),
        ("capabilities page", f"{READ}/{PAGE_ID}/capabilities"),
    ]


def write(responses: dict[str, dict[str, object]]) -> None:
    FIXTURE.write_text(json.dumps(responses, indent=2, ensure_ascii=False) + "\n", "utf-8")


def read() -> dict[str, dict[str, object]]:
    loaded: dict[str, dict[str, object]] = json.loads(FIXTURE.read_text("utf-8"))
    return loaded


if __name__ == "__main__":  # pragma: no cover - a developer tool
    backend = Path(__file__).resolve().parents[2]
    test = "tests/integration/api/test_printer_responses_contract.py"
    env = {**os.environ, RECORD_ENV: "1"}
    sys.exit(subprocess.call([sys.executable, "-m", "pytest", test, "-q"], cwd=backend, env=env))
