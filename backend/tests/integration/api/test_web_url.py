# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The public web address through the real app: lookup link, setting, job answers (#247).

ADR 0033. Harness: ``tests/helpers/web_url_hub.py`` (real plugins, ``respx`` upstreams, a mock tape
printer). Every address is an invented ``example.invalid`` host.
"""

from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID, uuid4

import app.models  # noqa: F401
import httpx
import pytest
from app.config import get_settings
from app.models.job import Job as DbJob
from httpx import AsyncClient
from sqlalchemy import update

from tests.helpers.web_url_hub import (
    GROCY,
    INTERNAL,
    ITEM,
    PATH,
    SNIPE,
    WEB,
    Hub,
    Keys,
    assert_no_internal,
    h,
    hub,
)

pytestmark = pytest.mark.asyncio
__all__ = ["hub"]


# -- lookup link ------------------------------------------------------------------------


async def test_lookup_url_is_null_without_web_url(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        r = await client.get("/api/v1/lookup/snipeit/A-1", headers=h(keys.read))
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Laptop Nine"
    assert r.json()["url"] is None


async def test_lookup_url_uses_web_url(hub: Hub) -> None:
    hub.web("snipeit", "grocy", "spoolman")
    async with hub.running() as (client, keys):
        for app_name in INTERNAL:
            r = await client.get(
                f"/api/v1/lookup/{app_name}/{ITEM[app_name]}", headers=h(keys.read)
            )
            assert r.status_code == 200, r.text
            assert r.json()["url"] == WEB[app_name].rstrip("/") + PATH[app_name]


async def test_web_url_env_locked_cannot_be_changed_through_the_api(hub: Hub) -> None:
    hub.web("snipeit")
    async with hub.running() as (client, keys):
        view = await client.get("/api/v1/settings", headers=h(keys.admin))
        assert view.status_code == 200, view.text
        row = next(s for s in view.json() if s["key"] == "integrations.snipeit.web_url")
        assert row["locked"] is True
        r = await client.put(
            "/api/v1/settings",
            json={"values": {"integrations.snipeit.web_url": "https://other.example.invalid"}},
            headers=h(keys.admin),
        )
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_code"] == "setting_locked"


async def test_web_url_can_be_set_and_refuses_user_info(hub: Hub) -> None:
    async with hub.running() as (client, keys):
        bad = await client.put(
            "/api/v1/settings",
            json={"values": {"integrations.snipeit.web_url": "https://u:pw@inv.example.invalid"}},
            headers=h(keys.admin),
        )
        assert bad.status_code == 422, bad.text
        assert "pw@" not in bad.text
        ok = await client.put(
            "/api/v1/settings",
            json={"values": {"integrations.snipeit.web_url": WEB["snipeit"]}},
            headers=h(keys.admin),
        )
        assert ok.status_code == 200, ok.text
        r = await client.get("/api/v1/lookup/snipeit/A-1", headers=h(keys.read))
    assert r.json()["url"] == WEB["snipeit"] + PATH["snipeit"]


# -- job answers ------------------------------------------------------------------------


async def _sheet_job(printer_id: UUID, owner: UUID) -> UUID:
    """A stored sheet job whose cells and ID cell carry internal addresses (state done)."""
    import app.db.engine as eng

    job_id = uuid4()

    def cell(n: int, app_name: str) -> dict[str, Any]:
        return {
            "cell": n,
            "content_type": "qr_two_lines",
            "label_data": {
                "source_app": app_name,
                "title": "Cell",
                "primary_id": str(n),
                "qr_payload": INTERNAL[app_name] + PATH[app_name],
                "items": [],
            },
        }

    payload = {
        "kind": "sheet_page",
        "media": "A4",
        "tray": "auto",
        "render_dpi": 600,
        "job_name": "Sheet · test",
        "calibration": None,
        "detail": {"cells": [cell(1, "grocy"), cell(2, "spoolman")], "id_cell": cell(3, "snipeit")},
    }
    async with eng.async_session() as s:
        s.add(
            DbJob(
                id=job_id,
                printer_id=printer_id,
                template_key=None,
                state="done",
                payload=payload,
                api_key_id=owner,
            )
        )
        await s.commit()
    return job_id


async def _queued_job(printer_id: UUID, owner: UUID) -> UUID:
    """A queued tape job (stored only: the worker never sees it), for the printer's queue read."""
    import app.db.engine as eng

    job_id = uuid4()
    label = {
        "source_app": "snipeit",
        "title": "Queued",
        "primary_id": "A-1",
        "qr_payload": SNIPE + PATH["snipeit"],
        "items": [],
    }
    async with eng.async_session() as s:
        s.add(
            DbJob(
                id=job_id,
                printer_id=printer_id,
                template_key=None,
                state="queued",
                payload={"label_data": label, "content_type": "qr_two_lines"},
                api_key_id=owner,
            )
        )
        await s.commit()
    return job_id


async def _printed_jobs(client: AsyncClient, keys: Keys, hub: Hub) -> list[str]:
    """A looked-up tape item per integration, a listing label with nested items, a sheet job."""
    ids: list[str] = []
    for app_name in INTERNAL:
        r = await client.post(
            "/api/v1/print",
            json={
                "content_type": "qr_two_lines",
                "lookup": {"app": app_name, "identifier": ITEM[app_name]},
            },
            headers=h(keys.print),
        )
        assert r.status_code == 202, r.text
        ids.append(r.json()["job_id"])
    listing = await client.post(
        "/api/v1/print",
        json={
            "content_type": "qr_with_listing",
            "data": {
                "primary_id": "Shelf 1",
                "qr_payload": SNIPE + "/locations/3",
                "items": [
                    {"item": "A - screws", "qr_payload": SNIPE + "/hardware/1"},
                    {"item": "B - nails", "qr_payload": GROCY + "/product/2"},
                ],
            },
        },
        headers=h(keys.print),
    )
    assert listing.status_code == 202, listing.text
    ids.append(listing.json()["job_id"])
    ids.append(str(await _sheet_job(hub.printer_id, keys.print_id)))
    ids.append(str(await _queued_job(hub.printer_id, keys.print_id)))
    return ids


def _qr_payloads(node: Any) -> list[Any]:
    found: list[Any] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "qr_payload":
                found.append(value)
            found.extend(_qr_payloads(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_qr_payloads(value))
    return found


@pytest.mark.parametrize("with_web", [False, True])
async def test_read_key_responses_contain_no_internal_base_url(hub: Hub, with_web: bool) -> None:
    if with_web:
        hub.web("snipeit", "spoolman")  # Grocy stays without one: its codes become null
    async with hub.running() as (client, keys):
        ids = await _printed_jobs(client, keys, hub)

        async def responses(key: str) -> list[tuple[str, httpx.Response]]:
            out = [
                ("lookup", await client.get("/api/v1/lookup/snipeit/A-1", headers=h(key))),
                ("lookup grocy", await client.get("/api/v1/lookup/grocy/7", headers=h(key))),
                ("settings", await client.get("/api/v1/settings", headers=h(key))),
                ("info", await client.get("/api/v1/info", headers=h(key))),
                ("jobs", await client.get("/api/v1/jobs?limit=200", headers=h(key))),
                (
                    "queue",
                    await client.get(f"/api/v1/printers/{hub.printer_id}/queue", headers=h(key)),
                ),
            ]
            for job_id in ids:
                out.append(
                    (f"job {job_id}", await client.get(f"/api/v1/jobs/{job_id}", headers=h(key)))
                )
            return out

        # The print key (it submitted the jobs) and the read key (made their owner).
        checked = await responses(keys.print)
        import app.db.engine as eng

        async with eng.async_session() as s:
            await s.execute(
                update(DbJob)
                .where(DbJob.id.in_([UUID(i) for i in ids]))  # type: ignore[attr-defined]
                .values(api_key_id=keys.read_id)
            )
            await s.commit()
        checked += await responses(keys.read)

    jobs_seen = queued_seen = 0
    for where, r in checked:
        assert r.status_code in (200, 403), f"{where}: {r.status_code}"
        assert_no_internal(where, r.text)
        if where == "queue":
            assert r.status_code == 200, r.text
            for job in r.json():
                queued_seen += 1
                for value in _qr_payloads(job["payload"]):
                    if value is not None:
                        assert any(value.startswith(w.rstrip("/")) for w in WEB.values()), where
        if where.startswith("job") and r.status_code == 200:
            body = r.json()
            jobs = body if isinstance(body, list) else [body]
            for job in jobs:
                jobs_seen += 1
                for value in _qr_payloads(job["payload"]):
                    if value is not None:
                        assert any(value.startswith(w.rstrip("/")) for w in WEB.values()), where
    # Each key: 6 jobs in the list plus 6 single reads; without the walk nothing would be checked.
    assert jobs_seen == 24
    assert queued_seen >= 2  # the queued job, once per key


async def test_admin_job_detail_keeps_the_payload(hub: Hub) -> None:
    """Guard: the stored payload is what an admin sees."""
    hub.web("snipeit")
    async with hub.running() as (client, keys):
        ids = await _printed_jobs(client, keys, hub)
        r = await client.get(f"/api/v1/jobs/{ids[-2]}", headers=h(keys.admin))
        listing = await client.get(f"/api/v1/jobs/{ids[-3]}", headers=h(keys.admin))
    assert r.status_code == 200, r.text
    detail = r.json()["payload"]["detail"]
    assert detail["cells"][0]["label_data"]["qr_payload"] == GROCY + PATH["grocy"]
    assert detail["id_cell"]["label_data"]["qr_payload"] == SNIPE + PATH["snipeit"]
    items = listing.json()["payload"]["label_data"]["items"]
    assert items[0]["qr_payload"] == SNIPE + "/hardware/1"


async def _until_done(client: AsyncClient, key: str, job_id: str) -> None:
    async with asyncio.timeout(10):
        while True:
            r = await client.get(f"/api/v1/jobs/{job_id}", headers=h(key))
            if r.json()["state"] in ("done", "failed"):
                return
            await asyncio.sleep(0.05)


async def test_batch_read_and_retry_answers_are_redacted(hub: Hub) -> None:
    """Every route that answers a job, not only the list and the detail (ADR 0033)."""
    async with hub.running() as (client, keys):
        batch = await client.post(
            "/api/v1/print/tape-1/batch",
            json={
                "items": [
                    {"content_type": "qr_two_lines", "lookup": {"app": a, "identifier": ITEM[a]}}
                    for a in ("snipeit", "grocy")
                ]
            },
            headers=h(keys.print),
        )
        assert batch.status_code == 202, batch.text
        read = await client.get(
            f"/api/v1/batches/{batch.json()['batch_id']}", headers=h(keys.print)
        )
        single = await client.post(
            "/api/v1/print",
            json={"content_type": "qr_two_lines", "lookup": {"app": "spoolman", "identifier": "3"}},
            headers=h(keys.print),
        )
        job_id = single.json()["job_id"]
        await _until_done(client, keys.print, job_id)
        retry = await client.post(f"/api/v1/jobs/{job_id}/retry", headers=h(keys.print))
    assert read.status_code == 200, read.text
    assert len(read.json()["jobs"]) == 2
    assert all(j["payload"]["label_data"]["qr_payload"] is None for j in read.json()["jobs"])
    assert_no_internal("batch read", read.text)
    assert 200 <= retry.status_code < 300, retry.text
    assert retry.json()["payload"]["label_data"]["qr_payload"] is None
    assert_no_internal("retry", retry.text)


async def test_a_test_print_job_names_no_printer_address(hub: Hub) -> None:
    """The test label's code is the hub's own page of the printer (``public_url``), not the
    printer's connection address: a print key's job answer carries neither that address nor an
    integration base."""
    async with hub.running() as (client, keys):
        r = await client.post(
            f"/api/v1/printers/{hub.printer_id}/test-print", headers=h(keys.print)
        )
        assert r.status_code == 202, r.text
        job = await client.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=h(keys.print))
    assert job.status_code == 200, job.text
    assert "198.51.100.10" not in job.text  # the printer's connection host (fixture)
    stored = job.json()["payload"]
    assert stored["label_data"].get("qr_payload") is None  # the label data carries no code
    code = stored["test_label"]["qr_payload"]  # services/test_print.py: the hub's printer page
    assert code == f"{get_settings().public_url}".rstrip("/") + f"/printers/{hub.printer_id}"
    assert_no_internal("test print", job.text)


# -- the stored label of a sheet cell (#248) ---------------------------------------------

_CELL_TYPE = "web-cells"


async def _labelled_sheet() -> str:
    """A sheet whose cells carry stored labels with internal addresses, one per integration,
    plus a listing label whose rows name internal addresses too."""
    import app.db.engine as eng
    from app.models.sheet import SheetCell
    from app.sheets import sheet_service as ss
    from app.sheets import type_service as ts
    from app.sheets.geometry import Geometry

    geometry = Geometry(
        "A4", 21000, 29700, 4570, 2120, 4, 12, 4820, 2120, 2130, 985, None, "rectangle"
    )

    def stored(app_name: str, **label_data: Any) -> dict[str, Any]:
        return {
            "source": app_name,
            "ref": ITEM.get(app_name),
            "purpose": "Cell",
            "content_type": "qr_two_lines",
            "label_data": {
                "source_app": app_name,
                "title": "Cell",
                "primary_id": ITEM.get(app_name, "Shelf 1"),
                "qr_payload": INTERNAL.get(app_name, SNIPE) + PATH.get(app_name, "/locations/3"),
                "items": [],
                **label_data,
            },
            "layout": {"requested_content_type": "qr_two_lines", "mapped": False},
        }

    listing = stored(
        "manual",
        items=[
            {"item": "A - screws", "qr_payload": SNIPE + "/hardware/1"},
            {"item": "B - nails", "qr_payload": GROCY + "/product/2"},
        ],
    )
    listing["content_type"] = "qr_with_listing"
    labels = [stored(name) for name in INTERNAL] + [listing]
    async with eng.async_session() as s:
        await ts.create_type(
            s, ts.TypeFields(_CELL_TYPE, "WEBC", "Acme", ["W-1"], None, True), geometry, actor="t"
        )
        sheet = await ss.create_sheet(
            s,
            type_key=_CELL_TYPE,
            version=None,
            id_placement="manual",
            used_cells=[],
            note=None,
            actor="t",
        )
        for n, label in enumerate(labels, start=1):
            s.add(
                SheetCell(
                    sheet_id=sheet.id,
                    cell_no=n,
                    state="used",
                    source=label["source"],
                    purpose="Cell",
                    ref=label["ref"],
                    marked_by_hand=False,
                    label=label,
                )
            )
        await s.commit()
        return sheet.code


def _cell_names() -> list[str]:
    return [*INTERNAL, "listing"]


@pytest.mark.parametrize("with_web", [False, True])
async def test_cell_label_has_no_internal_base_url_for_a_read_key(hub: Hub, with_web: bool) -> None:
    """Extends the job-answer walk to the cell-label read (ADR 0033, S9, S16)."""
    if with_web:
        hub.web("snipeit", "spoolman")  # Grocy stays without one: its codes become null
    async with hub.running() as (client, keys):
        code = await _labelled_sheet()
        answers = [
            (name, await client.get(f"/api/v1/sheets/{code}/cells/{n}", headers=h(keys.read)))
            for n, name in enumerate(_cell_names(), start=1)
        ]
        sheet = await client.get(f"/api/v1/sheets/{code}", headers=h(keys.read))
        admin = await client.get(f"/api/v1/sheets/{code}/cells/2", headers=h(keys.admin))

    seen = 0
    for name, r in [*answers, ("sheet", sheet)]:
        assert r.status_code == 200, f"{name}: {r.text}"
        assert_no_internal(name, r.text)
    for name, r in answers:
        for value in _qr_payloads(r.json()["label"]):
            seen += 1
            if value is not None:
                assert any(value.startswith(w.rstrip("/")) for w in WEB.values()), name
    assert seen == 6  # 3 single codes, the listing's code and its 2 rows: the walk ran
    # Guard: an admin sees the stored payload.
    assert admin.json()["label"]["label_data"]["qr_payload"] == INTERNAL["grocy"] + PATH["grocy"]


@pytest.mark.parametrize("with_web", [False, True])
async def test_cell_label_url_uses_web_url(hub: Hub, with_web: bool) -> None:
    if with_web:
        hub.web("snipeit")
    async with hub.running() as (client, keys):
        code = await _labelled_sheet()
        r = await client.get(f"/api/v1/sheets/{code}/cells/1", headers=h(keys.read))  # Snipe-IT

    assert r.status_code == 200, r.text
    # the link is built from the stored internal code and the web address, else there is none
    assert r.json()["url"] == (WEB["snipeit"] + PATH["snipeit"] if with_web else None)


async def test_cell_preview_withholds_the_internal_code_from_a_read_key(hub: Hub) -> None:
    """The preview draws what the read key may see: without a web address a stand-in of the same
    size, never the internal code (ADR 0033, ``preview_qr_for``)."""
    async with hub.running() as (client, keys):
        code = await _labelled_sheet()
        url = f"/api/v1/sheets/{code}/cells/1/preview.png"
        read = await client.get(url, headers=h(keys.read))
        printer = await client.get(url, headers=h(keys.print))
        admin = await client.get(url, headers=h(keys.admin))

    assert read.status_code == printer.status_code == admin.status_code == 200
    assert printer.content == admin.content  # a print key could print it and read the paper
    assert read.content != admin.content  # the internal code is not drawn for a read key


async def _sheet_with_codes(*codes: str) -> str:
    """A sheet of the cell type whose cells 1.. carry a stored Snipe-IT label with ``codes``."""
    import app.db.engine as eng
    from app.models.sheet import SheetCell
    from app.sheets import sheet_service as ss

    code = await _labelled_sheet()  # creates the type; its cells 1-4 are taken
    async with eng.async_session() as s:
        sheet = (await ss.get_sheet(s, code)).sheet
        for n, qr in enumerate(codes, start=10):
            label = {
                "source": "snipeit",
                "ref": "A-1",
                "purpose": "Cell",
                "content_type": "qr_two_lines",
                "label_data": {
                    "source_app": "snipeit",
                    "title": "Cell",
                    "primary_id": "A-1",
                    "qr_payload": qr,
                    "items": [],
                },
                "layout": {"requested_content_type": "qr_two_lines", "mapped": False},
            }
            s.add(
                SheetCell(
                    sheet_id=sheet.id,
                    cell_no=n,
                    state="used",
                    source="snipeit",
                    purpose="Cell",
                    ref="A-1",
                    marked_by_hand=False,
                    label=label,
                )
            )
        await s.commit()
    return code


async def test_cell_label_url_never_names_an_internal_host(hub: Hub) -> None:
    """I2 (review of #461): ``url`` passes the internal-address check of ``qr_payload``."""
    hub.web("snipeit")
    codes = (
        SNIPE + PATH["snipeit"] + "?back=" + SNIPE + "/x",
        WEB["snipeit"] + PATH["snipeit"] + "?back=" + SNIPE + "/x",
    )
    async with hub.running() as (client, keys):
        code = await _sheet_with_codes(*codes)
        answers = [
            (
                f"{who} cell {n}",
                await client.get(f"/api/v1/sheets/{code}/cells/{n}", headers=h(key)),
            )
            for who, key in (("read", keys.read), ("print", keys.print))
            for n in (10, 11)
        ]
    for where, r in answers:
        assert r.status_code == 200, f"{where}: {r.text}"
        assert r.json()["recorded"] is True, where
        assert r.json()["url"] is None, where
        assert_no_internal(where, r.text)


async def test_cell_label_url_from_a_real_print_with_web_url(hub: Hub) -> None:
    """I1 (review of #461): a print made after ``web_url`` was set stores the code in web form;
    the cell still links to the item. A real reservation, not a hand-stored row."""
    import app.db.engine as eng
    from app.schemas.label_data import LabelData
    from app.schemas.sheet_print import (
        PlacementInModel,
        PrintLookupRequest,
        SheetItem,
        SheetPrintRequest,
    )
    from app.sheets import print_service

    from tests.unit.sheets.test_print_service_preview import make_printer, record
    from tests.unit.sheets.test_print_service_print import FakeQueue

    class _Plugin:
        """Answers as the Snipe-IT plugin does: the code under the internal base."""

        async def lookup(self, source_app: str, identifier: str) -> LabelData:
            return LabelData(
                source_app=source_app,
                title="Laptop Nine",
                primary_id=identifier,
                qr_payload=SNIPE + PATH["snipeit"],
            )

    hub.web("snipeit")
    async with hub.running() as (client, keys):
        code = await _labelled_sheet()
        async with eng.async_session() as s:
            printer = await make_printer(s, record())
        item = SheetItem(
            content_type="qr_two_lines",  # type: ignore[arg-type]
            lookup=PrintLookupRequest(app="snipeit", identifier="A-1"),
        )
        out = await print_service.print_sheets(
            eng.async_session,
            printer=printer,
            request=SheetPrintRequest(items=[item], placements=[PlacementInModel(sheet=code)]),
            lookup=_Plugin(),
            queue=FakeQueue(),
            actor="t",
            api_key_id=None,
            source_ip=None,
            language="en",
            bus=None,
        )
        (page,) = out.pages
        (n,) = page.cells
        read = await client.get(f"/api/v1/sheets/{code}/cells/{n}", headers=h(keys.read))
        admin = await client.get(f"/api/v1/sheets/{code}/cells/{n}", headers=h(keys.admin))

    link = WEB["snipeit"] + PATH["snipeit"]
    assert admin.json()["label"]["label_data"]["qr_payload"] == link  # stored in web form
    assert read.json()["url"] == link
    assert admin.json()["url"] == link
