# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Nothing wired before Task 20b becomes unwired by it (#413, controller ruling V2).

Before 20b a stored tape row was wired when its model resolved to a driver: directly (PT-P750W,
QL-820NWB) or, for the five P-touch models only the class map knew, because SNMP discovery
resolved the device to the PT-P750W driver while the backend took the row's own model from the
map (``printer_runtime._resolve_model_id_from_config``, ``backend_router._build_one``). Each of
these stored rows is attached through the real runtime here and must come out wired, the
P-touch ones with the resolution of their own model.

``EXPECTED_DPI`` lists every model string a stored row could be wired with before 20b; the rows
are written straight into the database, past the admin check, as an older hub stored them.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import app.models  # noqa: F401
import pytest
from app.models.printer import Printer
from app.printer_backends.snmp_helper import PreflightStatus
from app.services.backend_router import BackendRouter

from tests.integration.api import test_printer_live_wiring as _live_wiring
from tests.integration.api.test_printer_live_wiring import Live

pytestmark = pytest.mark.asyncio

live = _live_wiring.live  # the real lifespan with an admin caller

FORMER_MAP_ONLY = ("PT-E550W", "PT-P900", "PT-P900W", "PT-P910BT", "PT-P950NW")
EXPECTED_DPI: dict[str, int | None] = {
    "PT-P750W": 180,
    "PT-E550W": 180,
    "PT-P900": 360,
    "PT-P900W": 360,
    "PT-P910BT": 360,
    "PT-P950NW": 360,
    "QL-820NWB": None,  # the QL backend has no ``dpi``
}
_BACKEND = {"QL-820NWB": "brother_ql"}
# The real backend factory, kept before the integration conftest swaps it for the mock backend.
_REAL_BUILD_ONE = BackendRouter.__dict__["_build_one"]


def _pjl(model_id: str) -> str:
    return f"MFG:Brother;CMD:PJL;MDL:{model_id};CLS:PRINTER;"


@pytest.fixture(autouse=True)
def _no_snmp(_mock_backend_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The real backends (their resolution is asserted); the status producer of a printer with
    ``snmp.discover`` asks nothing on the network."""
    monkeypatch.setattr(BackendRouter, "_build_one", _REAL_BUILD_ONE)
    idle = PreflightStatus(hr_printer_status="idle", loaded_tape_mm=12)
    with (
        patch(
            "app.services.producers.status_probe_producer.query_preflight",
            AsyncMock(return_value=idle),
        ),
        patch(
            "app.services.producers.status_probe_producer.query_identity",
            AsyncMock(return_value=None),
        ),
    ):
        yield


def _factory():
    import app.db.engine as _engine_module

    return _engine_module.async_session


async def _stored(model: str, *, discover: bool) -> Printer:
    slug = f"legacy-{uuid4().hex[:8]}"
    async with _factory()() as s:
        row = Printer(
            name=slug,
            slug=slug,
            model=model,
            backend=_BACKEND.get(model, "ptouch"),
            connection={"host": "192.0.2.70", "port": 9100, "snmp": {"discover": discover}},
        )
        s.add(row)
        await s.commit()
        await s.refresh(row)
        return row


async def _attach(live: Live, row: Printer, answers: str) -> Any:
    with patch(
        "app.services.printer_runtime.query_model_pjl", AsyncMock(return_value=_pjl(answers))
    ):
        await live.runtime.attach(row)
    assert live.runtime.wiring_of(row.id, enabled=True) == ("wired", None), row.model
    return live.runtime._router.get(row.slug)


async def test_stored_pt_p900w_row_with_discovery_stays_wired(live: Live) -> None:
    row = await _stored("PT-P900W", discover=True)
    backend = await _attach(live, row, answers="PT-P750W")
    assert backend.dpi == 360


@pytest.mark.parametrize("model", sorted(EXPECTED_DPI))
async def test_every_model_wired_before_20b_stays_wired(live: Live, model: str) -> None:
    """Discovery on: the device answers as the driver that wired the row before 20b."""
    answers = "QL-820NWB" if model == "QL-820NWB" else "PT-P750W"
    row = await _stored(model, discover=True)
    backend = await _attach(live, row, answers=answers)
    if EXPECTED_DPI[model] is not None:
        assert backend.dpi == EXPECTED_DPI[model]


@pytest.mark.parametrize("model", FORMER_MAP_ONLY)
async def test_former_map_models_are_wired_by_their_own_driver(live: Live, model: str) -> None:
    """Discovery on and the device names itself, or discovery off: the model's own driver."""
    for discover in (True, False):
        row = await _stored(model, discover=discover)
        backend = await _attach(live, row, answers=model)
        assert backend.dpi == EXPECTED_DPI[model]
