# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``GET /api/v1/printer-models`` lists the registered drivers and their metadata (#413)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import app.models  # noqa: F401
import bcrypt
import pytest
from app.models.api_key import ApiKey
from app.printer_models.registry import ModelRegistry

pytestmark = pytest.mark.asyncio

URL = "/api/v1/printer-models"


async def _key(scopes: list[str]) -> dict[str, str]:
    import app.db.engine as _engine_module

    plaintext = f"lh_pat_{uuid4().hex}"
    hashed = bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode()
    async with _engine_module.async_session() as s:
        s.add(
            ApiKey(
                name=f"models-{uuid4().hex[:6]}",
                key_hash=hashed,
                key_prefix=plaintext[:16],
                scopes=scopes,
                allowed_printer_ids=[],
                enabled=True,
                rate_limit_per_minute=600,
            )
        )
        await s.commit()
    return {"X-Label-Hub-Key": plaintext}


def _expected() -> list[dict[str, Any]]:
    ModelRegistry.ensure_discovered()
    drivers = [e if isinstance(e, type) else type(e) for e in ModelRegistry.all()]
    rows = []
    for d in sorted(drivers, key=lambda d: d.model_id):
        widths = sorted({t.width_mm for t in d.supported_tapes})
        rows.append(
            {
                "model_id": d.model_id,
                "backend": d.backend,
                "family": d.family,
                "tape_widths_mm": widths,
                "max_tape_mm": max(widths),
                "has_cutter": d.has_cutter,
                "half_cut_supported": d.half_cut_supported,
                "two_color": d.two_color,
                "untested": d.untested,
                "default_model": d.default_model,
                "dpi": {"x": d.dpi[0], "y": d.dpi[1]},
            }
        )
    return rows


async def test_printer_models_lists_exactly_the_registered_drivers(api_client_with_seed) -> None:
    resp = await api_client_with_seed.get(URL, headers=await _key(["admin"]))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == _expected()
    ids = [row["model_id"] for row in body]
    assert {"PT-P750W", "QL-820NWB", "PT-P900W"} <= set(ids)
    pt = next(r for r in body if r["model_id"] == "PT-P750W")
    assert (pt["tape_widths_mm"], pt["max_tape_mm"], pt["untested"]) == (
        [4, 6, 9, 12, 18, 24],
        24,
        False,
    )
    ql = next(r for r in body if r["model_id"] == "QL-820NWB")
    assert (ql["max_tape_mm"], ql["backend"], ql["family"]) == (62, "brother_ql", "ql")
    assert next(r for r in body if r["model_id"] == "PT-P900W")["untested"] is True


async def test_printer_models_needs_admin(api_client_with_seed) -> None:
    for scopes in (["read"], ["print"]):
        resp = await api_client_with_seed.get(URL, headers=await _key(scopes))
        assert resp.status_code == 403, (scopes, resp.text)
    assert (await api_client_with_seed.get(URL)).status_code == 401
