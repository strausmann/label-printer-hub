# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""#405: the calibration PDF download holds no database transaction while it draws.

The page is drawn under the render slots and can take up to ``LABELYARD_RENDER_TIMEOUT_S``. The
read transaction of ``build_payload`` is ended before that, as the other bounded renders do, so
a slow drawing never keeps a SQLite read snapshot (and its WAL growth) open.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from app.api.routes import calibration as calibration_routes
from app.calibration import page as page_module
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.api.test_calibration_page_api import _factory, _key, _printer, _type

pytestmark = pytest.mark.asyncio


async def test_calibration_download_releases_the_db_session_before_render(
    api_client_with_seed: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _type(_factory(), "dl-session")
    pid = await _printer(_factory())
    seen: dict[str, Any] = {}
    real_build = page_module.build_payload
    real_render = calibration_routes.render_slots.render_bounded

    async def build(session: AsyncSession, *args: Any, **kwargs: Any) -> Any:
        seen["session"] = session
        payload = await real_build(session, *args, **kwargs)
        seen["in_transaction_after_build"] = session.in_transaction()
        return payload

    async def render(*args: Any, **kwargs: Any) -> Any:
        seen["in_transaction_at_render"] = seen["session"].in_transaction()
        return await real_render(*args, **kwargs)

    monkeypatch.setattr(calibration_routes.page, "build_payload", build)
    monkeypatch.setattr(calibration_routes.render_slots, "render_bounded", render)
    r = await api_client_with_seed.get(
        f"/api/v1/printers/{pid}/calibration/auto/page/pdf?type=dl-session",
        headers=await _key(["read"]),
    )
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"%PDF")
    # The build read the database (the transaction began), the render saw it ended.
    assert seen["in_transaction_after_build"] is True
    assert seen["in_transaction_at_render"] is False


async def test_the_page_layout_summary_is_drawn_under_the_render_slots(
    api_client_with_seed: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Audit run 31, R31-2: the layout summary measures every text of the page. It runs in a
    render slot, after the read transaction ended, like the PDF downloads, and not on the event
    loop."""
    await _type(_factory(), "layout-slot")
    pid = await _printer(_factory())
    seen: dict[str, Any] = {}
    real_build = page_module.build_payload
    real_render = calibration_routes.render_slots.render_bounded

    async def build(session: AsyncSession, *args: Any, **kwargs: Any) -> Any:
        seen["session"] = session
        return await real_build(session, *args, **kwargs)

    async def render(fn: Any, *args: Any, **kwargs: Any) -> Any:
        seen["fn"] = fn
        seen["owner"] = kwargs.get("owner")
        seen["in_transaction_at_render"] = seen["session"].in_transaction()
        return await real_render(fn, *args, **kwargs)

    monkeypatch.setattr(calibration_routes.page, "build_payload", build)
    monkeypatch.setattr(calibration_routes.render_slots, "render_bounded", render)
    r = await api_client_with_seed.get(
        f"/api/v1/printers/{pid}/calibration/auto/page/layout?type=layout-slot",
        headers=await _key(["read"]),
    )
    assert r.status_code == 200, r.text
    assert r.json()["page_codes"] >= 1
    assert seen["fn"] is page_module.payload_layout
    assert seen["owner"] is not None
    assert seen["in_transaction_at_render"] is False


async def test_the_page_layout_summary_answers_503_without_a_render_slot(
    api_client_with_seed: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R31-2: with every render slot taken the summary is refused like a download (503)."""
    await _type(_factory(), "layout-busy")
    pid = await _printer(_factory())

    def busy(*args: Any, **kwargs: Any) -> Any:
        raise calibration_routes.render_slots.RenderUnavailableError()

    monkeypatch.setattr(calibration_routes.render_slots, "render_bounded", busy)
    r = await api_client_with_seed.get(
        f"/api/v1/printers/{pid}/calibration/auto/page/layout?type=layout-busy",
        headers=await _key(["read"]),
    )
    assert r.status_code == 503, r.text
    assert r.json()["detail"]["error_code"] == "render-unavailable"
