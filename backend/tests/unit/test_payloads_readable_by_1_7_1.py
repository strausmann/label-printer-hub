# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Guard (ADR 0034): every job payload this release writes can be read by 1.7.1.

The way back from 1.8.0 is its downgrade migrations (or the backup); after a downgrade 1.7.1
retries and re-renders the stored jobs from their payloads. So each payload kind is built here by
its **production** builder and parsed with the frozen 1.7.1 models
(``tests/fixtures/models_1_7_1.py``, which import nothing from ``app``). A task that writes a new
payload key adds a case; a new key in an ``extra="forbid"`` model of 1.7.1 fails here.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import app.models  # noqa: F401  (registers every table)
import pytest
import pytest_asyncio
from app.calibration import page as calibration_page
from app.models.printer import Printer
from app.models.printer_calibration import PrinterCalibration
from app.models.printer_tray import PrinterTray
from app.models.sheet import Sheet, SheetType, SheetTypeVersion
from app.page_render.test_page import build_test_page_payload
from app.printer_backends.snmp_helper import PreflightStatus
from app.schemas.capabilities import HardwareMargins
from app.schemas.content_type import ContentType
from app.schemas.label_data import LabelData
from app.schemas.print_request import PrintRequest, RawLabelData
from app.services.layout_engine import LayoutEngine
from app.services.print_service import PrintService
from app.sheets import print_service as sps
from app.sheets import type_service as ts
from app.sheets.back_side import loading_page_payload
from app.sheets.geometry import Geometry
from app.sheets.planner import FeedMarkPlacement, MarginPlacement
from app.sheets.reservation import CellAssignment, ItemMeta, ReservedPage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from tests.fixtures import models_1_7_1 as v171

pytestmark = pytest.mark.asyncio

# 45.7 x 21.2 mm labels, 4 x 12 on A4.
G48 = Geometry("A4", 21000, 29700, 4570, 2120, 4, 12, 4820, 2120, 2130, 985, None, "rectangle")


@pytest_asyncio.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _read_by_1_7_1(payload: dict[str, Any]) -> v171.PagePayload:
    """What 1.7.1 does first with a stored page job: parse its payload."""
    return v171.PagePayload.model_validate(payload)


async def _ipp_printer(factory: async_sessionmaker[AsyncSession]) -> Printer:
    async with factory() as s:
        p = Printer(
            id=uuid4(),
            name="Office",
            slug="office",
            model="m",
            backend="ipp",
            connection={"uri": "ipp://printer.example.invalid/ipp/print"},
        )
        s.add(p)
        s.add(PrinterTray(printer_id=p.id, tray_key="auto", label="Auto", is_default=True))
        await s.commit()
        return p


async def _sheet_type(factory: async_sessionmaker[AsyncSession], key: str) -> None:
    async with factory() as s:
        await ts.create_type(
            s, ts.TypeFields(key, "ACME48", "Acme", [], None, None), G48, actor="t"
        )


async def test_payload_fixture_matches_1_7_1_calibration_page(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    printer = await _ipp_printer(factory)
    await _sheet_type(factory, "acme-48")
    async with factory() as s:
        s.add(
            PrinterCalibration(
                printer_id=printer.id,
                tray_key="auto",
                method="manual",
                offset_x_hmm=12,
                offset_y_hmm=-7,
                scale_x_ppm=1_000_400,
                scale_y_ppm=999_800,
                rotation_udeg=150,
            )
        )
        await s.commit()
        payload = await calibration_page.build_payload(
            s, printer.id, "auto", type_key="acme-48", version=None, corrected=True, time_zone="UTC"
        )
    read = _read_by_1_7_1(payload.model_dump(mode="json"))
    assert read.kind == "calibration_page"
    assert read.calibration is not None and read.calibration.dx_hmm == 12
    v171.Geometry(**read.detail["geometry"])  # the renderer of 1.7.1 builds it from the detail


async def test_calibration_payload_with_run_validates_with_the_1_7_1_models(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """#336 (ADR 0061): the run number, time and id go into ``detail`` only; 1.7.1 ignores them
    and ``CalibrationSnapshot`` (``extra="forbid"``) is unchanged."""
    from app.calibration import runs
    from app.models.calibration_run import CalibrationRun

    printer = await _ipp_printer(factory)
    await _sheet_type(factory, "acme-48")
    async with factory() as s:
        s.add(
            PrinterCalibration(
                printer_id=printer.id,
                tray_key="auto",
                method="manual",
                offset_x_hmm=12,
                offset_y_hmm=-7,
                scale_x_ppm=1_000_400,
                scale_y_ppm=999_800,
                rotation_udeg=150,
            )
        )
        await s.commit()
        payload = await calibration_page.build_payload(
            s, printer.id, "auto", type_key="acme-48", version=None, corrected=True, time_zone="UTC"
        )
    run = CalibrationRun(
        printer_id=printer.id,
        tray="auto",
        run_no=7,
        kind="check_page",
        job_id=uuid4(),
        type_version_id=uuid4(),
        requested_tray="auto",
        created_at=datetime(2026, 11, 21, 14, 5, tzinfo=UTC),
    )
    raw = runs.stamp(payload, run, time_zone="UTC").model_dump(mode="json")
    assert raw["detail"]["run_no"] == 7 and raw["detail"]["run_id"] == str(run.id)
    assert set(raw["calibration"]) == set(v171.CalibrationSnapshot.model_fields)
    read = _read_by_1_7_1(raw)
    assert read.kind == "calibration_page" and read.calibration is not None
    v171.Geometry(**read.detail["geometry"])
    # A pass of a check sheet (#240, design 7.2): its pass, crossings and pass count go into
    # ``detail`` only, so 1.7.1 still reads (and draws the full check page from) the payload.
    payload.detail["passes_total"] = 3
    passed = run.model_copy(update={"pass_no": 2})
    stamped = runs.stamp(payload, passed, crossings=[(2, 3), (3, 3), (2, 10)], time_zone="UTC")
    stamped.detail["run_line_box"] = {"x": 1559.0, "y": 26717.4, "w": 5706.7, "h": 264.6}
    raw = stamped.model_dump(mode="json")
    assert raw["detail"]["pass_no"] == 2 and raw["detail"]["pass_crossings"][0] == [2, 3]
    assert set(raw["calibration"]) == set(v171.CalibrationSnapshot.model_fields)
    read = _read_by_1_7_1(raw)
    assert read.kind == "calibration_page" and read.detail["passes_total"] == 3


async def test_payload_with_history_id_validates_with_the_1_7_1_models(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """#336 (S7): the history entry a page was printed with goes into ``PagePayload`` as
    ``calibration_history_id``, never into ``CalibrationSnapshot`` (``extra="forbid"`` in 1.7.1)."""
    from app.calibration import service as calibration_service
    from app.calibration.model import CalibrationIn

    printer = await _ipp_printer(factory)
    await _sheet_type(factory, "acme-48")
    async with factory() as s:
        await calibration_service.put(
            s, printer.id, "auto", CalibrationIn(offset_x_mm=0.12), measured_on=None, actor="t"
        )
        payload = await calibration_page.build_payload(
            s, printer.id, "auto", type_key="acme-48", version=None, corrected=True, time_zone="UTC"
        )
    raw = payload.model_dump(mode="json")
    assert raw["calibration_history_id"] is not None
    assert set(raw["calibration"]) == set(v171.CalibrationSnapshot.model_fields)
    read = _read_by_1_7_1(raw)
    assert read.calibration is not None and read.calibration.dx_hmm == 12
    # The sheet page builder carries it the same way.
    info = sps._TypeInfo(
        key="acme-48", label="ACME48", id_title="Acme ACME48", allow_qr=True, geometry=G48
    )
    page = ReservedPage(
        job_id=uuid4(),
        sheet_id=uuid4(),
        sheet_code="ACME48-0001",
        type_version_id=uuid4(),
        assignments=[CellAssignment(cell=2, item_index=0, source="api", purpose="x", ref=None)],
        id_cell=None,
        margin_id=False,
        hw_margin_cells=[],
    )
    item = sps.ResolvedItem(
        label=LabelData(source_app="manual", title="Drill", primary_id="T-1", qr_payload="x"),
        content_type=ContentType.QR_TWO_LINES,
        meta=ItemMeta(source="api", purpose="x", ref=None),
        lookup=None,
    )
    sheet = sps._page_payload(
        page,
        [item],
        info,
        tray="auto",
        render_dpi=600,
        calibration=payload.calibration,
        calibration_history_id=payload.calibration_history_id,
        scan=lambda code: f"https://hub.example.invalid/s/{code}",
    ).model_dump(mode="json")
    assert sheet["calibration_history_id"] == raw["calibration_history_id"]
    assert set(sheet["calibration"]) == set(v171.CalibrationSnapshot.model_fields)
    _read_by_1_7_1(sheet)


async def test_payload_fixture_matches_1_7_1_sheet_page() -> None:
    info = sps._TypeInfo(
        key="acme-48", label="ACME48", id_title="Acme ACME48", allow_qr=True, geometry=G48
    )
    page = ReservedPage(
        job_id=uuid4(),
        sheet_id=uuid4(),
        sheet_code="ACME48-0001",
        type_version_id=uuid4(),
        assignments=[
            CellAssignment(cell=1, item_index=None, source="hub", purpose="id", ref=None),
            CellAssignment(cell=2, item_index=0, source="api", purpose="Drill", ref=None),
        ],
        id_cell=1,
        margin_id=True,
        hw_margin_cells=[],
        margin_placement=MarginPlacement(band="top", corner="top_left", depth_hmm=900, qr=False),
        feed_mark=FeedMarkPlacement(
            text="Feed", x_hmm=17000, baseline_y_hmm=600, size_pt=7.0, width_hmm=800
        ),
    )
    item = sps.ResolvedItem(
        label=LabelData(source_app="manual", title="Drill", primary_id="T-1", qr_payload="x"),
        content_type=ContentType.QR_TWO_LINES,
        meta=ItemMeta(source="api", purpose="Drill", ref=None),
        lookup=None,
    )
    payload = sps._page_payload(
        page,
        [item],
        info,
        tray="auto",
        render_dpi=600,
        calibration=None,
        scan=lambda code: f"https://hub.example.invalid/s/{code}",
    )
    raw = payload.model_dump(mode="json")
    # #248: the requested content type rides in the tolerant ``SheetCellPayload`` (ADR 0034)
    assert raw["detail"]["cells"][0]["requested_content_type"] == "qr_two_lines"
    read = _read_by_1_7_1(raw)
    detail = v171.SheetPageDetail.model_validate(read.detail)
    assert detail.margin_id is not None and detail.feed_mark is not None
    assert detail.id_cell is not None and [c.cell for c in detail.cells] == [2]


def _page_with(placement: MarginPlacement, mark: FeedMarkPlacement) -> dict[str, Any]:
    info = sps._TypeInfo(
        key="acme-48", label="ACME48", id_title="Acme ACME48", allow_qr=True, geometry=G48
    )
    page = ReservedPage(
        job_id=uuid4(),
        sheet_id=uuid4(),
        sheet_code="ACME48-0001",
        type_version_id=uuid4(),
        assignments=[CellAssignment(cell=2, item_index=0, source="api", purpose="x", ref=None)],
        id_cell=None,
        margin_id=True,
        hw_margin_cells=[],
        margin_placement=placement,
        feed_mark=mark,
    )
    item = sps.ResolvedItem(
        label=LabelData(source_app="manual", title="Drill", primary_id="T-1", qr_payload="x"),
        content_type=ContentType.QR_TWO_LINES,
        meta=ItemMeta(source="api", purpose="x", ref=None),
        lookup=None,
    )
    payload = sps._page_payload(
        page,
        [item],
        info,
        tray="auto",
        render_dpi=600,
        calibration=None,
        scan=lambda code: f"https://hub.example.invalid/s/{code}",
    )
    return payload.model_dump(mode="json")


async def test_1_8_sheet_page_payload_validates_with_the_1_7_1_models() -> None:
    """#246 (S2): the chosen rectangle goes into ``SheetPageDetail`` only; 1.7.1 ignores it."""
    placement = MarginPlacement(
        band="top",
        corner="top_left",
        depth_hmm=1530,
        qr=True,
        x_hmm=5085,
        y_hmm=500,
        w_hmm=4000,
        content="qr_code",
    )
    mark = FeedMarkPlacement(
        text="Feed", x_hmm=17000, baseline_y_hmm=600, size_pt=7.0, width_hmm=800
    )
    raw = _page_with(placement, mark)
    assert raw["detail"]["margin_id_rect"] == {
        "x_hmm": 5085, "y_hmm": 500, "w_hmm": 4000, "h_hmm": 1530, "content": "qr_code",
    }  # fmt: skip
    read = _read_by_1_7_1(raw)
    detail = v171.SheetPageDetail.model_validate(read.detail)
    assert detail.margin_id is not None and detail.margin_id.text == "ACME48-0001"
    assert detail.margin_id.band == "top" and detail.feed_mark is not None


async def test_mark_at_the_left_end_validates_with_the_1_7_1_models() -> None:
    """#246 (S15): a mark at the top-left end keeps ``anchor="top_right"``; its x carries it."""
    placement = MarginPlacement(
        band="top", corner="top_left", depth_hmm=900, qr=False, x_hmm=10000, y_hmm=1130,
        w_hmm=6000, content="code",
    )  # fmt: skip
    mark = FeedMarkPlacement(
        text="Feed", x_hmm=985, baseline_y_hmm=600, size_pt=7.0, width_hmm=800, end="top_left"
    )
    raw = _page_with(placement, mark)
    assert raw["detail"]["feed_mark_end"] == "top_left"
    assert raw["detail"]["feed_mark"]["x_hmm"] == 985
    detail = v171.SheetPageDetail.model_validate(_read_by_1_7_1(raw).detail)
    assert detail.feed_mark is not None and detail.feed_mark.x_hmm == 985
    assert detail.feed_mark.anchor == "top_right"


async def test_mark_in_the_bottom_band_validates_with_the_1_7_1_models() -> None:
    """#246: a mark in the bottom band (``feed_mark_end`` ``bottom``, the Avery presets) is read
    by 1.7.1 as before: the value is not typed there, the mark keeps ``anchor="top_right"``."""
    placement = MarginPlacement(
        band="top", corner="top_left", depth_hmm=900, qr=False, x_hmm=10000, y_hmm=1130,
        w_hmm=6000, content="code",
    )  # fmt: skip
    mark = FeedMarkPlacement(
        text="Feed", x_hmm=9000, baseline_y_hmm=28900, size_pt=7.0, width_hmm=800, end="bottom"
    )
    raw = _page_with(placement, mark)
    assert raw["detail"]["feed_mark_end"] == "bottom"
    assert raw["detail"]["feed_mark"]["x_hmm"] == 9000
    assert raw["detail"]["feed_mark"]["baseline_y_hmm"] == 28900
    detail = v171.SheetPageDetail.model_validate(_read_by_1_7_1(raw).detail)
    assert detail.feed_mark is not None and detail.feed_mark.x_hmm == 9000
    assert detail.feed_mark.anchor == "top_right"


async def test_payload_fixture_matches_1_7_1_sheet_back_page(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    printer = await _ipp_printer(factory)
    await _sheet_type(factory, "acme-48")
    async with factory() as s:
        t = (await s.execute(select(SheetType).where(SheetType.key == "acme-48"))).scalar_one()
        v = (
            await s.execute(select(SheetTypeVersion).where(SheetTypeVersion.type_id == t.id))
        ).scalar_one()
        sheet = Sheet(
            id=uuid4(),
            code="ACME48-0001",
            type_id=t.id,
            type_version_id=v.id,
            created_at=datetime(2026, 11, 21, tzinfo=UTC),
        )
        payload = await sps._back_payload(
            s, sheet, tray_key="auto", printer_id=printer.id, scan=lambda c: f"https://x/{c}"
        )
    read = _read_by_1_7_1(payload.model_dump(mode="json"))
    assert read.kind == "sheet_back_page"
    v171.SheetBackDetail.model_validate(read.detail)


async def test_payload_fixture_matches_1_7_1_test_page() -> None:
    printer = Printer(name="Office", slug="office", model="m", backend="ipp", connection={})
    payload = build_test_page_payload(
        printer,
        "auto",
        "A4",
        HardwareMargins(top=4.2, left=4.2, bottom=4.2, right=4.2),
        datetime(2026, 11, 21, 12, 0, tzinfo=UTC),
        "1.8.0",
        "https://hub.example.invalid/printers/office",
    )
    assert _read_by_1_7_1(payload.model_dump(mode="json")).kind == "test_page"


async def test_payload_fixture_matches_1_7_1_tray_loading_page() -> None:
    payload = loading_page_payload("auto", "A4", "de")
    assert _read_by_1_7_1(payload.model_dump(mode="json")).kind == "tray_loading_page"


async def test_payload_fixture_matches_1_7_1_tape_job() -> None:
    """A tape job has no ``kind``; 1.7.1 needs its re-render keys and a content type it knows."""
    store = MagicMock()
    store.save_queued = AsyncMock()
    queue = MagicMock()
    queue.enqueue_batch = AsyncMock()
    backend = AsyncMock()
    backend.half_cut_supported = False
    backend.preflight_check = AsyncMock(
        return_value=PreflightStatus(hr_printer_status="idle", loaded_tape_mm=12, error_flags=[])
    )
    service = PrintService(
        printer_id=uuid4(), backend=backend, queue=queue, store=store, engine=LayoutEngine()
    )
    request = PrintRequest(
        content_type=ContentType.QR_TWO_LINES,
        data=RawLabelData(title="Drill", primary_id="T-1", qr_payload="https://x.invalid/1"),
    )
    await service.submit_batch_job([request], half_cut=False)
    stored = [call.args[0].payload for call in store.save_queued.await_args_list]
    assert stored
    for payload in stored:
        assert "kind" not in payload
        assert payload.keys() >= v171.TAPE_RERENDER_KEYS
        assert payload["content_type"] in v171.ContentType.__args__  # type: ignore[attr-defined]


async def test_the_fixture_imports_nothing_from_app() -> None:
    """(guard) The frozen copy must not follow the live models."""
    import ast
    from pathlib import Path

    tree = ast.parse(Path(v171.__file__).read_text(encoding="utf-8"))
    imported = [
        n.module if isinstance(n, ast.ImportFrom) else a.name
        for n in ast.walk(tree)
        if isinstance(n, ast.Import | ast.ImportFrom)
        for a in (n.names if isinstance(n, ast.Import) else [n])
    ]
    assert [m for m in imported if m and (m == "app" or m.startswith("app."))] == []


async def test_a_new_key_in_a_forbid_model_is_refused_by_1_7_1() -> None:
    """(guard) The fixture really refuses what 1.7.1 refuses: a feed mark with a new key."""
    mark = {"text": "Feed", "x_hmm": 1, "baseline_y_hmm": 1, "size_pt": 7.0}
    v171.FeedMarkPayload.model_validate(mark)
    with pytest.raises(ValueError):
        v171.FeedMarkPayload.model_validate({**mark, "anchor": "top_left"})
    with pytest.raises(ValueError):
        v171.MarginIdPayload.model_validate({"text": "x", "usable_hmm": 1, "new": 1})


async def test_non_probe_payloads_validate_with_the_1_7_1_models(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    """(guard, #241 P1) Every page kind this release writes, except ``probe_page``, is built by
    its production builder in its 1.8.0 form (runs, run codes, printable area, the ID rectangle)
    and read by 1.7.1. A new kind fails here until it has a case or a downgrade that removes it,
    as P1 does for the probe page, which 1.7.1 refuses."""
    from app.calibration import probe, runs
    from app.models.calibration_run import CalibrationRun
    from app.services.page_jobs import PAGE_KINDS, PagePayload

    printer = await _ipp_printer(factory)
    await _sheet_type(factory, "acme-48")
    async with factory() as s:
        s.add(
            PrinterCalibration(
                printer_id=printer.id, tray_key="auto", method="manual", offset_x_hmm=12,
                offset_y_hmm=-7, scale_x_ppm=1_000_400, scale_y_ppm=999_800, rotation_udeg=150,
            )
        )  # fmt: skip
        await s.commit()
        built = [
            await calibration_page.build_payload(
                s,
                printer.id,
                "auto",
                type_key="acme-48",
                version=None,
                corrected=corrected,
                time_zone="UTC",
            )
            for corrected in (False, True)
        ]
        t = (await s.execute(select(SheetType).where(SheetType.key == "acme-48"))).scalar_one()
        v = (
            await s.execute(select(SheetTypeVersion).where(SheetTypeVersion.type_id == t.id))
        ).scalar_one()
        sheet = Sheet(
            id=uuid4(), code="ACME48-0001", type_id=t.id, type_version_id=v.id,
            created_at=datetime(2026, 11, 21, tzinfo=UTC),
        )  # fmt: skip
        back = await sps._back_payload(
            s, sheet, tray_key="auto", printer_id=printer.id, scan=lambda c: f"https://x/{c}"
        )
        probe_payload = await probe.build_probe_payload(
            s,
            printer.id,
            "auto",
            type_key="acme-48",
            version=None,
            grid=False,
            time_zone="UTC",
            language="en",
        )
    run = CalibrationRun(
        printer_id=printer.id, tray="auto", run_no=7, kind="check_page", job_id=uuid4(),
        type_version_id=v.id, requested_tray="auto",
        created_at=datetime(2026, 11, 21, 14, 5, tzinfo=UTC),
    )  # fmt: skip
    stamped = [runs.stamp(p, run, time_zone="UTC").model_dump(mode="json") for p in built]
    for raw in stamped:
        calibration_page.check_run_codes(PagePayload.model_validate(raw))
        assert raw["detail"]["printable_area"] and raw["detail"]["run_no"] == 7
    placement = MarginPlacement(
        band="top", corner="top_left", depth_hmm=1530, qr=True, x_hmm=5085, y_hmm=500,
        w_hmm=4000, content="qr_code",
    )  # fmt: skip
    mark = FeedMarkPlacement(
        text="Feed", x_hmm=17000, baseline_y_hmm=600, size_pt=7.0, width_hmm=800, end="top_left"
    )
    test_page = build_test_page_payload(
        printer, "auto", "A4", HardwareMargins(top=4.2, left=4.2, bottom=4.2, right=4.2),
        datetime(2026, 11, 21, 12, 0, tzinfo=UTC), "1.8.0", "https://hub.example.invalid/p",
    )  # fmt: skip
    # #240, #449: every pass of a check sheet, as the page route builds them (its pass
    # count, the pass's crossings, the crossings reserved for later passes, pass 2's and 3's run
    # line box), from the production helpers.
    from app.calibration.check_sheet import check_passes

    choice = runs.CheckSheetChoice("new", v.id, check_passes(G48.cols, G48.rows))
    total = choice.passes_total
    assert total >= 2
    check = built[1].model_copy(
        update={"detail": {**built[1].detail, "passes_total": choice.passes_total}}
    )
    sheet_id = uuid4()
    passes: list[PagePayload] = []
    for pass_no in range(1, total + 1):
        pass_run = run.model_copy(update={"pass_no": pass_no, "check_sheet_id": sheet_id})
        one = runs.stamp(
            check,
            pass_run,
            crossings=choice.crossings(pass_no),
            reserved=choice.reserved(pass_no),
            time_zone="UTC",
        )
        if pass_no > 1:
            box = calibration_page.later_run_line_box(one, passes[0])
            if box is not None:
                one.detail["run_line_box"] = box
        passes.append(one)
    pass_raw = [p.model_dump(mode="json") for p in passes]
    assert [r["detail"]["pass_no"] for r in pass_raw] == list(range(1, total + 1))
    assert pass_raw[0]["detail"]["pass_crossings"] and pass_raw[0]["detail"]["reserved_crossings"]
    assert all(r["detail"]["passes_total"] == total for r in pass_raw)
    assert any("run_line_box" in r["detail"] for r in pass_raw[1:])
    written = [
        *stamped,
        *pass_raw,
        _page_with(placement, mark),
        back.model_dump(mode="json"),
        test_page.model_dump(mode="json"),
        loading_page_payload("auto", "A4", "de").model_dump(mode="json"),
    ]
    kinds = {raw["kind"] for raw in written}
    assert kinds == set(PAGE_KINDS) - {"probe_page"}
    for raw in written:
        read = _read_by_1_7_1(raw)
        if read.calibration is not None:
            assert set(raw["calibration"]) == set(v171.CalibrationSnapshot.model_fields)
        if read.kind == "sheet_page":
            v171.SheetPageDetail.model_validate(read.detail)
        elif read.kind == "sheet_back_page":
            v171.SheetBackDetail.model_validate(read.detail)
        elif read.kind == "calibration_page":
            v171.Geometry(**read.detail["geometry"])
    # The probe page is the one kind 1.7.1 refuses; the P1 downgrade removes its jobs.
    with pytest.raises(ValueError):
        _read_by_1_7_1(runs.stamp(probe_payload, run, time_zone="UTC").model_dump(mode="json"))


# ---------------------------------------------------------------- #493 spool label layouts
async def _stored_tape_payloads(
    content_type: ContentType, swatch: dict[str, Any]
) -> list[dict[str, Any]]:
    from app.schemas.spool_swatch import SpoolSwatch

    store = MagicMock()
    store.save_queued = AsyncMock()
    queue = MagicMock()
    queue.enqueue_batch = AsyncMock()
    backend = AsyncMock()
    backend.half_cut_supported = False
    backend.preflight_check = AsyncMock(
        return_value=PreflightStatus(hr_printer_status="idle", loaded_tape_mm=62, error_flags=[])
    )
    service = PrintService(
        printer_id=uuid4(), backend=backend, queue=queue, store=store, engine=LayoutEngine()
    )
    request = PrintRequest(
        content_type=content_type,
        data=RawLabelData(
            qr_payload="https://x.invalid/s/12", swatch=SpoolSwatch.model_validate(swatch)
        ),
    )
    await service.submit_batch_job([request], half_cut=False)
    return [call.args[0].payload for call in store.save_queued.await_args_list]


_OLD_SWATCH: dict[str, Any] = {"spool_id": 12, "vendor": "Bambu Lab", "title": "PETG"}


async def test_old_spool_swatch_job_payload_parses_with_1_7_1() -> None:
    """A job of the old value without a material has no ``material`` key at all (the model drops
    a ``None`` one), so 1.7.1's ``extra="forbid"`` swatch accepts it."""
    (payload,) = await _stored_tape_payloads(ContentType.SPOOL_SWATCH, _OLD_SWATCH)
    assert "material" not in payload["label_data"]["swatch"]
    v171.TapeJobPayload.model_validate(payload)


async def test_a_classic_job_without_a_material_has_no_material_key() -> None:
    (payload,) = await _stored_tape_payloads(ContentType.SPOOL_CLASSIC, _OLD_SWATCH)
    assert "material" not in payload["label_data"]["swatch"]
    dumped = LabelData(source_app="manual", swatch=_OLD_SWATCH).model_dump(mode="json")  # type: ignore[arg-type]
    assert "material" not in dumped["swatch"]


async def test_new_spool_types_unreadable_before_the_downgrade() -> None:
    from pydantic import ValidationError

    (payload,) = await _stored_tape_payloads(
        ContentType.SPOOL_TOWER, {**_OLD_SWATCH, "material": "PETG-CF"}
    )
    with pytest.raises(ValidationError):  # the content type and the material: both unknown there
        v171.TapeJobPayload.model_validate(payload)


async def test_new_spool_types_readable_after_the_downgrade() -> None:
    import importlib.util
    from pathlib import Path

    (path,) = (Path(__file__).parents[2] / "alembic" / "versions").glob("*20261203s1*.py")
    spec = importlib.util.spec_from_file_location("s1_migration", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for content_type in (ContentType.SPOOL_CLASSIC, ContentType.SPOOL_TOWER):
        (payload,) = await _stored_tape_payloads(
            content_type, {**_OLD_SWATCH, "material": "PETG-CF"}
        )
        assert module.rewrite_for_1_7_1(payload) is True
        v171.TapeJobPayload.model_validate(payload)
        assert payload["content_type"] == "spool_swatch"
