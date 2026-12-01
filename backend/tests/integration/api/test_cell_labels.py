# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""HTTP tests of what was printed on each cell (#248, design 8.1).

The full app with its lifespan and the fake IPP printer (``running``): a print settles its cells
as ``used`` and stamps ``printed_at``; the sheet answer carries a short summary per cell, the
full label is its own read, and its preview renders under the render slots without printing.
The internal addresses of a stored label are covered in ``test_web_url.py``.
"""

from __future__ import annotations

import asyncio
import io
import threading
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from app.models.job import Job
from app.models.sheet import SheetCell
from app.services import render_slots
from app.sheets import cell_label
from app.sheets import sheet_service as ss
from app.sheets.cell_render import box_px, content_box
from app.sheets.sheet_service import HUB_SOURCE, ID_CELL_PURPOSE
from PIL import Image

from tests.integration.api.test_sheet_print_api import (
    G48,
    _body,
    _count,
    _sheet,
    _used,
    running,
)
from tests.integration.api.test_sheet_types_api import _factory, _insert_key

pytestmark = pytest.mark.asyncio


async def _row(code: str, n: int, **kw: Any) -> None:
    """A cell row as a 1.7.x hub, the hub's own ID label or a hand mark leaves it."""
    async with _factory()() as s:
        detail = await ss.get_sheet(s, code)
        s.add(
            SheetCell(
                sheet_id=detail.sheet.id,
                cell_no=n,
                state=kw.pop("state", "used"),
                source=kw.pop("source", "api"),
                purpose=kw.pop("purpose", "Old print"),
                ref=kw.pop("ref", None),
                marked_by_hand=kw.pop("marked_by_hand", False),
                updated_at=datetime.now(UTC),
                **kw,
            )
        )
        await s.commit()


def _cells(sheet: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {c["cell"]: c for c in sheet["cells"]}


async def test_printed_at_set_when_used_and_the_sheet_carries_only_a_summary() -> None:
    # test_printed_at_set_when_used + test_sheet_response_carries_summary_not_the_full_label
    async with running() as rig:
        code = await _sheet(used=2)
        before = datetime.now(UTC)
        resp = await rig.print(_body(code, 2))
        assert resp.status_code == 202, resp.text

        sheet = await rig.until_sheet(code, _used(3, 4))

    cells = _cells(sheet)
    for n, i in ((3, 0), (4, 1)):
        stamp = datetime.fromisoformat(cells[n]["printed_at"])
        assert stamp >= before.replace(microsecond=0)
        assert cells[n]["summary"] == {"first_line": f"R-{i}", "content_type": "qr_two_lines"}
    for n in (1, 2):  # marked by hand: nothing printed by the hub, nothing recorded
        assert cells[n]["printed_at"] is None and cells[n]["summary"] is None
    raw = str(sheet)
    assert "label_data" not in raw and "r.example.invalid" not in raw  # no full label, no code


async def test_cell_label_read_returns_the_stored_label() -> None:
    async with running() as rig:
        code = await _sheet()
        await rig.print(_body(code, 1))
        await rig.until_sheet(code, _used(1))

        r = await rig.client.get(f"/api/v1/sheets/{code}/cells/1", headers=rig.reader)

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "used" and body["recorded"] is True
    assert body["marked_by_hand"] is False and body["is_id_cell"] is False
    assert body["url"] is None  # raw data, no integration
    label = body["label"]
    assert label["source"] == "api" and label["purpose"] == "Item 0"
    assert label["content_type"] == "qr_two_lines"
    assert label["label_data"]["primary_id"] == "R-0"
    assert label["label_data"]["qr_payload"] == "https://r.example.invalid/0"
    assert body["printed_at"] is not None


async def test_old_cell_has_no_label_and_says_not_recorded() -> None:
    async with running() as rig:
        code = await _sheet()
        await _row(code, 7)  # printed by 1.7.x: no label column value
        r = await rig.client.get(f"/api/v1/sheets/{code}/cells/7", headers=rig.reader)
        png = await rig.client.get(f"/api/v1/sheets/{code}/cells/7/preview.png", headers=rig.reader)
        sheet = await rig.sheet(code)

    assert r.status_code == 200, r.text
    assert r.json() == {
        "cell": 7,
        "state": "used",
        "recorded": False,
        "label": None,
        "marked_by_hand": False,
        "is_id_cell": False,
        "printed_at": None,
        "url": None,
    }
    assert _cells(sheet)[7]["summary"] is None
    assert png.status_code == 404, png.text
    assert png.json()["detail"]["error_code"] == "cell_label_not_recorded"


async def test_hand_marked_and_id_cells_have_their_state() -> None:
    async with running() as rig:
        code = await _sheet(used=1)
        await _row(code, 2, source=HUB_SOURCE, purpose=ID_CELL_PURPOSE)

        async def read(n: int) -> dict[str, Any]:
            r = await rig.client.get(f"/api/v1/sheets/{code}/cells/{n}", headers=rig.reader)
            assert r.status_code == 200, r.text
            out: dict[str, Any] = r.json()
            return out

        hand, id_cell, free = await read(1), await read(2), await read(3)
        outside = await rig.client.get(f"/api/v1/sheets/{code}/cells/49", headers=rig.reader)
        missing = await rig.client.get("/api/v1/sheets/AT1-9999/cells/1", headers=rig.reader)

    assert (hand["marked_by_hand"], hand["recorded"], hand["state"]) == (True, False, "used")
    assert (id_cell["is_id_cell"], id_cell["recorded"]) == (True, False)
    assert (free["state"], free["recorded"], free["label"]) == ("free", False, None)
    assert outside.status_code == 422, outside.text
    assert outside.json()["detail"]["error_code"] == "cell_out_of_range"
    assert missing.status_code == 404, missing.text


async def test_cell_label_read_needs_only_sheet_read_scope() -> None:
    async with running() as rig:
        code = await _sheet()
        await rig.print(_body(code, 1))
        await rig.until_sheet(code, _used(1))
        restricted = {
            "X-Label-Hub-Key": await _insert_key(["read"], allowed_printer_ids=[str(UUID(int=7))])
        }
        urls = (f"/api/v1/sheets/{code}/cells/1", f"/api/v1/sheets/{code}/cells/1/preview.png")
        answers = {
            (url, who): (await rig.client.get(url, headers=headers)).status_code
            for url in urls
            for who, headers in (
                ("read", rig.reader),
                ("print", rig.key),
                ("restricted", restricted),  # sheets carry no printer restriction (OC-37)
                ("none", {}),
            )
        }

    for url in urls:
        assert answers[(url, "read")] == 200
        assert answers[(url, "print")] == 200
        assert answers[(url, "restricted")] == 200
        assert answers[(url, "none")] == 401


async def test_preview_png_renders_at_cell_size_and_never_prints() -> None:
    async with running() as rig:
        code = await _sheet()
        await rig.print(_body(code, 1))
        await rig.until_sheet(code, _used(1))
        jobs = await _count(Job)
        prints = sum(1 for r in rig.fake.received if r.operation == "Print-Job")

        r = await rig.client.get(f"/api/v1/sheets/{code}/cells/1/preview.png", headers=rig.reader)
        await asyncio.sleep(0.2)  # a print would have reached the fake printer by now

        assert await _count(Job) == jobs
        assert sum(1 for x in rig.fake.received if x.operation == "Print-Job") == prints

    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/png"
    image = Image.open(io.BytesIO(r.content))
    box = content_box(G48, 1)
    assert image.size == box_px(box.w / 100, box.h / 100, cell_label.PREVIEW_DPI)


async def test_preview_png_render_timeout_504(monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()
    seen: dict[str, Any] = {}

    def hung(*_args: Any) -> bytes:
        release.wait(10.0)
        return b""

    async with running() as rig:
        code = await _sheet()
        await rig.print(_body(code, 1))
        await rig.until_sheet(code, _used(1))
        real_get = ss.get_sheet

        async def get_sheet(session: Any, sheet_code: str) -> Any:
            seen["session"] = session
            return await real_get(session, sheet_code)

        def watched(*args: Any) -> bytes:
            seen.setdefault("in_transaction_at_render", seen["session"].in_transaction())
            return hung(*args)

        monkeypatch.setattr(ss, "get_sheet", get_sheet)
        monkeypatch.setattr(cell_label, "render_cell_preview", watched)
        monkeypatch.setattr(render_slots, "default_timeout_s", lambda: 0.05)
        url = f"/api/v1/sheets/{code}/cells/1/preview.png"
        try:
            r = await rig.client.get(url, headers=rig.reader)
            assert r.status_code == 504, r.text
            assert r.json()["detail"]["error_code"] == "render-timeout"
            # No read transaction stayed open while the label drew (#405).
            assert seen["in_transaction_at_render"] is False
            monkeypatch.setattr(render_slots, "default_timeout_s", lambda: 30.0)
            again = await rig.client.get(url, headers=rig.reader)
            assert again.status_code == 429, again.text
        finally:
            release.set()
        async with asyncio.timeout(10):
            while render_slots.stuck_renders():
                await asyncio.sleep(0.01)


@pytest.mark.parametrize(
    "label",
    [
        {"label_data": "not a dict", "content_type": "qr_two_lines"},
        {"label_data": {"title": "no source_app"}, "content_type": "qr_two_lines"},
        {"label_data": {"source_app": "api", "primary_id": "P"}, "content_type": "no_such_type"},
        ["not", "a", "dict"],
    ],
)
async def test_a_malformed_stored_label_reads_as_not_recorded(label: Any) -> None:
    """Review minor 6 of #461: neither the read nor the preview answers 500."""
    async with running() as rig:
        code = await _sheet()
        await _row(code, 5, label=label)
        r = await rig.client.get(f"/api/v1/sheets/{code}/cells/5", headers=rig.reader)
        png = await rig.client.get(f"/api/v1/sheets/{code}/cells/5/preview.png", headers=rig.reader)
        sheet = await rig.sheet(code)

    assert r.status_code == 200, r.text
    assert (r.json()["recorded"], r.json()["label"]) == (False, None)
    assert png.status_code == 404, png.text
    assert png.json()["detail"]["error_code"] == "cell_label_not_recorded"
    assert _cells(sheet)[5]["summary"] is None


@pytest.mark.parametrize(
    "label",
    [
        # a code no QR symbol holds: it cannot be drawn at any resolution
        {
            "content_type": "qr_only",
            "label_data": {
                "source_app": "api",
                "qr_payload": "https://r.example.invalid/" + "a" * 3500,
            },
        },
        # data the drawn content type needs is missing
        {"content_type": "qr_two_lines", "label_data": {"source_app": "api", "qr_payload": "x"}},
    ],
)
async def test_preview_that_cannot_draw_answers_422_not_500(label: Any) -> None:
    """N2 (re-review of #461): a render failure of a stored label is a clean answer."""
    async with running() as rig:
        code = await _sheet()
        await _row(code, 6, label=label)
        png = await rig.client.get(f"/api/v1/sheets/{code}/cells/6/preview.png", headers=rig.reader)
        read = await rig.client.get(f"/api/v1/sheets/{code}/cells/6", headers=rig.reader)

    assert png.status_code == 422, png.text
    assert png.json()["detail"]["error_code"] == "cell_preview_unavailable"
    assert "r.example.invalid" not in png.text  # no value is echoed
    assert read.status_code == 200 and read.json()["recorded"] is True
