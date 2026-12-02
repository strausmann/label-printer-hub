# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration D1 (20261121d1, #248): the label and print time of each sheet cell.

Tested on a populated database (ADR 0034): a 1.7.1 installation migrated to D1, a used cell that
gets a label and a print time, then downgraded (the two columns go, every cell stays) and
upgraded again (the old cells come back without a label: "not recorded").
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from tests.helpers.db_1_7_1 import build_db_1_7_1, migrate

_REV = "20261121d1"
_PREV = "20261121c2"
_COLUMNS = {"label", "printed_at"}


def _columns(db: Path) -> set[str]:
    with sqlite3.connect(db) as con:
        return {r[1] for r in con.execute("PRAGMA table_info(sheet_cells)")}


def _one(db: Path, sql: str, *args: object) -> tuple[object, ...]:
    with sqlite3.connect(db) as con:
        row = con.execute(sql, args).fetchone()
    assert row is not None
    return tuple(row)


def _indexes(db: Path) -> set[str]:
    with sqlite3.connect(db) as con:
        return {r[1] for r in con.execute("PRAGMA index_list(sheet_cells)")}


async def test_d1_downgrade_on_a_populated_db(tmp_path: Path) -> None:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _PREV)
    assert not _columns(db) & _COLUMNS
    sheet_id = _one(db, "SELECT id FROM sheets LIMIT 1")[0]
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(db) as con:  # a cell a 1.7.x hub printed, and one marked by hand
        con.execute(
            "INSERT INTO sheet_cells (sheet_id, cell_no, state, job_id, source, purpose, ref,"
            " marked_by_hand, updated_at, updated_by) VALUES (?, 40, 'used', NULL, 'api',"
            " 'Old print', NULL, 0, ?, 't')",
            (sheet_id, now),
        )
    cells = _one(db, "SELECT count(*) FROM sheet_cells")
    indexes = _indexes(db)

    await migrate(db, _REV)

    assert _columns(db) >= _COLUMNS
    # every cell printed before 1.8.0 has no label and no print time: "not recorded"
    assert (
        _one(db, "SELECT count(*) FROM sheet_cells WHERE label IS NULL AND printed_at IS NULL")
        == cells
    )
    label = {"source": "api", "label_data": {"primary_id": "R-1", "items": []}}
    with sqlite3.connect(db) as con:
        con.execute(
            "UPDATE sheet_cells SET label = ?, printed_at = ? WHERE cell_no = 40",
            (json.dumps(label), now),
        )

    await migrate(db, f"-{_PREV}")

    assert not _columns(db) & _COLUMNS
    assert _one(db, "SELECT count(*) FROM sheet_cells") == cells
    assert _one(db, "SELECT state, purpose FROM sheet_cells WHERE cell_no = 40") == (
        "used",
        "Old print",
    )
    assert _indexes(db) == indexes  # the batch rebuild keeps the indexes

    await migrate(db, _REV)

    assert _one(db, "SELECT label, printed_at FROM sheet_cells WHERE cell_no = 40") == (
        None,
        None,
    )
