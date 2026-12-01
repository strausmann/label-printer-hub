# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What was printed on each cell (#248): the label is stored at reservation, bounded to 4 KiB,
and the cell keeps it until the sheet is purged; ``printed_at`` is set when a cell is resolved
by hand. The print with a real printer is in ``tests/integration/api/test_cell_labels.py``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import app.models  # noqa: F401
import pytest
import pytest_asyncio
from app.models.sheet import Sheet, SheetCell
from app.schemas.content_type import ContentType
from app.sheets import cell_label
from app.sheets import sheet_service as ss
from app.sheets import type_service as ts
from app.sheets.cell_label import CELL_LABEL_MAX_BYTES, cell_label_record
from app.sheets.errors import CellLabelTooLargeError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.unit.sheets.test_print_service_preview import (
    G48,
    KEY,
    make_printer,
    make_sheet,
    on,
    raw,
    record,
    req,
)
from tests.unit.sheets.test_print_service_print import FakeQueue, cell_rows, run_print


@pytest_asyncio.fixture
async def factory(
    async_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    async with async_session_factory() as s:
        await ts.create_type(
            s, ts.TypeFields(KEY, "L4736", "Avery", ["L4736REV-25"], None, None), G48, actor="t"
        )
    yield async_session_factory


@pytest_asyncio.fixture
async def session(factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with factory() as s:
        yield s


def _compact(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


# ---------------------------------------------------------------------------- reservation


async def test_label_stored_at_reservation(
    factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    printer = await make_printer(session, record())
    code = await make_sheet(session, used=2)
    queue = FakeQueue()  # records the job: nothing prints, the cells stay reserved

    await run_print(
        factory,
        printer,
        req([raw(0), raw(1, source="shelf-app", ref="B-7", purpose="Bin 7")], [on(code)]),
        queue=queue,
    )

    rows = {r.cell_no: r for r in await cell_rows(factory) if not r.marked_by_hand}
    assert {n: r.state for n, r in rows.items()} == {3: "reserved", 4: "reserved"}
    detail = queue.detail()
    for cell in detail.cells:
        row = rows[cell.cell]
        assert row.printed_at is None  # nothing is printed yet
        assert row.label == {
            "source": cell.source,
            "ref": cell.ref,
            "purpose": cell.purpose,
            "content_type": "qr_two_lines",
            "label_data": cell.label_data,  # the whole label the job draws
            "layout": {"requested_content_type": "qr_two_lines", "mapped": False},
        }
    assert rows[4].label is not None
    assert (rows[4].label["source"], rows[4].label["ref"]) == ("shelf-app", "B-7")
    # hand-marked cells carry no label: the hub printed nothing there
    assert all(r.label is None for r in await cell_rows(factory) if r.marked_by_hand)


async def test_mapped_content_type_is_stored_with_the_requested_one(
    session: AsyncSession, factory: async_sessionmaker[AsyncSession]
) -> None:
    await ts.create_type(
        session,
        ts.TypeFields("acme-noqr", "ANQ", "Acme", ["NQ-1"], None, False),
        G48,
        actor="t",
    )
    printer = await make_printer(session, record())
    code = await make_sheet(session, key="acme-noqr")

    await run_print(factory, printer, req([raw(0)], [on(code)]), queue=FakeQueue())

    (row,) = await cell_rows(factory)
    assert row.label is not None
    assert row.label["content_type"] == "text_two_lines"
    assert row.label["layout"] == {"requested_content_type": "qr_two_lines", "mapped": True}


async def test_listing_and_swatch_labels_keep_their_items(
    factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    from tests.helpers.spool_swatch import SAMPLE_URL, every_row, seed_geometry

    await ts.create_type(
        session,
        ts.TypeFields("acme-4737", "A4737", "Acme", ["L4737REV"], None, True),
        seed_geometry("avery-zweckform-l4737rev"),
        actor="t",
    )
    printer = await make_printer(session, record())
    code = await make_sheet(session, key="acme-4737")
    swatch = every_row()
    listing_items = [
        {"item": "A - screws", "qr_payload": "https://r.example.invalid/1"},
        {"item": "B - nails"},
    ]
    items = [
        raw(0, ContentType.QR_WITH_LISTING, items=listing_items),
        raw(1, ContentType.SPOOL_SWATCH, qr_payload=SAMPLE_URL, swatch=swatch),
    ]

    await run_print(factory, printer, req(items, [on(code)]), queue=FakeQueue())

    rows = sorted(await cell_rows(factory), key=lambda r: r.cell_no)
    listing, spool = (r.label for r in rows)
    assert listing is not None and spool is not None
    assert [i["item"] for i in listing["label_data"]["items"]] == ["A - screws", "B - nails"]
    assert listing["label_data"]["items"][0]["qr_payload"] == "https://r.example.invalid/1"
    assert listing["content_type"] == "qr_with_listing"
    assert spool["label_data"]["swatch"] == swatch.model_dump(mode="json")
    assert spool["content_type"] == "spool_swatch"


async def test_label_over_4_kib_refused(
    factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    printer = await make_printer(session, record())
    code = await make_sheet(session)
    queue = FakeQueue()
    rows = [{"item": f"{n:03d} " + "x" * 60} for n in range(80)]
    big = raw(1, ContentType.QR_WITH_LISTING, items=rows)
    assert _compact(big.model_dump(mode="json")) > CELL_LABEL_MAX_BYTES  # the label, not the cap

    with pytest.raises(CellLabelTooLargeError) as err:
        await run_print(factory, printer, req([raw(0), big], [on(code)]), queue=queue)

    assert err.value.status == 422 and err.value.error_code == "cell_label_too_large"
    assert err.value.detail == {"item_index": 1, "max_bytes": CELL_LABEL_MAX_BYTES}
    assert await cell_rows(factory) == []  # refused before anything is reserved
    assert queue.submitted == []


def test_the_bound_is_the_compact_json_of_the_stored_label() -> None:
    def record_of(text: str) -> dict[str, Any]:
        return cell_label_record(
            source="api",
            purpose="p",
            ref=None,
            content_type=ContentType.TEXT_ONE_LINE,
            label_data={"primary_id": text},
            allow_qr=True,
        )

    empty = _compact(record_of(""))
    fits = record_of("é" * ((CELL_LABEL_MAX_BYTES - empty) // 2))  # two bytes in UTF-8
    cell_label.check_size(fits, 0)
    over = record_of("é" * ((CELL_LABEL_MAX_BYTES - empty) // 2 + 1))
    with pytest.raises(CellLabelTooLargeError):
        cell_label.check_size(over, 0)


# ---------------------------------------------------------------------------- resolve by hand


async def _unconfirmed(
    session: AsyncSession, code: str, n: int, state: str = "unconfirmed"
) -> SheetCell:
    detail = await ss.get_sheet(session, code)
    row = SheetCell(
        sheet_id=detail.sheet.id,
        cell_no=n,
        state=state,
        source="api",
        purpose="Item",
        ref=None,
        marked_by_hand=False,
        updated_at=datetime.now(UTC),
        label={"source": "api", "label_data": {"primary_id": "R-9"}},
    )
    session.add(row)
    await session.commit()
    return row


async def test_printed_at_set_when_resolved_by_hand(session: AsyncSession) -> None:
    code = await make_sheet(session)
    await _unconfirmed(session, code, 5)
    await _unconfirmed(session, code, 6)
    before = datetime.now(UTC)

    detail = await ss.resolve_cells(session, code, [5], "printed", actor="t")

    cells = {c.cell_no: c for c in detail.cells}
    assert cells[5].state == "used" and cells[5].printed_at is not None
    stamp = cells[5].printed_at
    stamp = stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)
    assert stamp >= before - timedelta(seconds=1)
    assert cells[5].label == {"source": "api", "label_data": {"primary_id": "R-9"}}  # kept
    assert cells[6].printed_at is None  # still waiting


# ---------------------------------------------------------------------------- purge


async def test_purge_deletes_labels(session: AsyncSession) -> None:
    code = await make_sheet(session)
    row = await _unconfirmed(session, code, 3, state="used")
    sheet = await session.get(Sheet, row.sheet_id)
    assert sheet is not None
    sheet.state = "discarded"
    sheet.discarded_at = datetime.now(UTC) - timedelta(days=400)
    await session.commit()

    out = await ss.purge_discarded(session, older_than_days=30, limit=10, dry_run=False)

    assert out.codes == [code]
    count = (await session.execute(select(func.count()).select_from(SheetCell))).scalar_one()
    assert count == 0  # the label lived on the cell row and went with it


# ---------------------------------------------------------------------------- fix round 1


@pytest.mark.parametrize(
    ("requested", "allow_first", "allow_retry", "drawn", "mapped"),
    [
        # mapped on a type without QR; the type allows QR again before the retry
        (ContentType.QR_THREE_LINES, False, True, "text_two_lines", True),
        # drawn with QR; the type forbids QR before the retry: the job still prints the QR
        (ContentType.QR_TWO_LINES, True, False, "qr_two_lines", False),
    ],
)
async def test_retry_keeps_the_requested_and_the_drawn_content_type(
    factory: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    requested: ContentType,
    allow_first: bool,
    allow_retry: bool,
    drawn: str,
    mapped: bool,
) -> None:
    """Review minor 4 and Codex/Copilot on #461: the retry renders the stored cells as they are,
    so the label it stores keeps their drawn type and the type first asked for."""
    from app.sheets import print_service
    from app.sheets.reservation import stored_label

    key = f"acme-{int(allow_first)}"
    await ts.create_type(
        session, ts.TypeFields(key, f"AR{int(allow_first)}", "Acme", ["R"], None, allow_first),
        G48, actor="t",
    )  # fmt: skip
    printer = await make_printer(session, record())
    code = await make_sheet(session, key=key)
    queue = FakeQueue()
    await run_print(factory, printer, req([raw(0, requested)], [on(code)]), queue=queue)
    (cell,) = queue.detail().cells
    assert cell.requested_content_type is requested  # the payload keeps the request

    label = stored_label(print_service._retry_meta(cell), allow_retry)

    assert label is not None
    assert label["content_type"] == drawn
    assert label["layout"] == {"requested_content_type": requested.value, "mapped": mapped}


def test_retry_of_a_1_7_payload_falls_back_to_the_drawn_type() -> None:
    from app.sheets import print_service
    from app.sheets.reservation import stored_label
    from app.sheets.sheet_page import SheetCellPayload

    cell = SheetCellPayload(
        cell=3,
        content_type=ContentType.TEXT_TWO_LINES,
        label_data={"source_app": "api", "title": "T", "primary_id": "P"},
        mapped=True,
    )  # stored by 1.7.x: no ``requested_content_type``
    label = stored_label(print_service._retry_meta(cell), True)
    assert label is not None
    assert label["content_type"] == "text_two_lines"
    assert label["layout"] == {"requested_content_type": "text_two_lines", "mapped": True}


def test_swatch_summary_uses_the_spool_title() -> None:
    """Copilot on #461: the grid line of a swatch is what the swatch draws, not ``primary_id``."""
    swatch = {"content_type": "spool_swatch", "label_data": {"primary_id": "12", "title": "x"}}
    swatch["label_data"]["swatch"] = {"spool_id": 12, "title": "PETG Galaxy"}
    assert cell_label.summary_of(swatch) == ("PETG Galaxy", "spool_swatch")
    swatch["label_data"]["swatch"] = {"spool_id": 12}
    assert cell_label.summary_of(swatch) == ("#12", "spool_swatch")
    plain = {"content_type": "qr_two_lines", "label_data": {"primary_id": "R-1", "title": "T"}}
    assert cell_label.summary_of(plain) == ("R-1", "qr_two_lines")


def test_preview_draws_a_qr_that_fits_only_at_the_print_resolution() -> None:
    """Codex/Copilot on #461: a code printed at 600 dpi that is too dense for 300 dpi still
    previews (drawn finer, then reduced), at the size of the cell at the preview dpi."""
    import io

    from app.sheets.cell_render import _box_px, qr_fits
    from PIL import Image

    payload = "https://r.example.invalid/" + "a" * 100
    side_mm = 3.5
    assert not qr_fits(payload, side_mm, side_mm, cell_label.PREVIEW_DPI)
    assert qr_fits(payload, side_mm, side_mm, 600)

    png = cell_label.render_cell_preview(
        {"source_app": "api", "qr_payload": payload}, "qr_only", side_mm, side_mm
    )

    image = Image.open(io.BytesIO(png))
    assert image.size == _box_px(side_mm, side_mm, cell_label.PREVIEW_DPI)
