# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration S1 (20261203s1, #493, ADR 0034): the way back from the spool label layouts.

The upgrade changes nothing. The downgrade turns ``spool_classic`` and ``spool_tower`` into
``spool_swatch`` and removes ``swatch.material`` in every stored job payload (tape jobs and the
cells of sheet page jobs), so 1.7.1 can read them again. Tested on a populated database: a 1.7.1
installation migrated to S1 with tape and sheet page jobs of every spool type (with and without a
material) and a payload that is not JSON, a downgrade to 1.7.1 where every payload validates with
the frozen 1.7.1 models, and an upgrade again.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from tests.fixtures import models_1_7_1 as v171
from tests.helpers.db_1_7_1 import HEAD_1_7_1, build_db_1_7_1, migrate

_REV = "20261203s1"
_PREV = "20261121e2"
_NOW = "2026-12-03 10:00:00"
_VERSIONS = Path(__file__).parents[2] / "alembic" / "versions"


def _walker() -> Any:
    (path,) = _VERSIONS.glob(f"*{_REV}*.py")
    spec = importlib.util.spec_from_file_location("s1_migration", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.rewrite_for_1_7_1


def _swatch(material: str | None) -> dict[str, Any]:
    swatch: dict[str, Any] = {"spool_id": 12, "vendor": "Bambu Lab", "title": "PETG"}
    if material is not None:
        swatch["material"] = material
    return swatch


def _label(material: str | None) -> dict[str, Any]:
    return {
        "source_app": "spoolman",
        "qr_payload": "https://labels.example.org/spool/show/12",
        "swatch": _swatch(material),
    }


def _tape(content_type: str, material: str | None) -> str:
    return json.dumps(
        {
            "content_type": content_type,
            "label_data": _label(material),
            "rendered_tape_mm": 62,
            "tape_mm": 62,
            "options": {"copies": 1},
        }
    )


def _sheet(content_type: str, material: str | None) -> str:
    cell = {
        "cell": 1,
        "content_type": content_type,
        "requested_content_type": content_type,
        "label_data": _label(material),
        "mapped": False,
    }
    return json.dumps(
        {
            "kind": "sheet_page",
            "media": "A4",
            "tray": "auto",
            "render_dpi": 300,
            "job_name": "sheet",
            "detail": {"cells": [cell], "id_cell": {**cell, "cell": 2}},
        }
    )


_TYPES = (
    "spool_swatch",
    "spool_classic",
    "spool_tower",
    "spool_line",
    "spool_two_lines",
    "spool_basic",
)
_JOBS: dict[str, str] = {
    # not JSON, but it contains what the downgrade looks for: only the json_valid guard keeps it out
    "broken": '{"content_type": "spool_tower", "material": ',
    "other": json.dumps(
        {"content_type": "qr_only", "label_data": {"title": "Drill"}, "rendered_tape_mm": 12}
    ),
}
for _ct in _TYPES:
    for _m in (None, "PETG-CF"):
        _JOBS[f"tape-{_ct}-{_m}"] = _tape(_ct, _m)
        _JOBS[f"sheet-{_ct}-{_m}"] = _sheet(_ct, _m)


def _rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    with sqlite3.connect(db) as con:
        return [tuple(r) for r in con.execute(sql).fetchall()]


async def _populated(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _REV)
    pid = uuid.uuid4().hex
    ids = {name: uuid.uuid4().hex for name in _JOBS}
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO printers (id, name, slug, model, backend, connection, enabled, created_at,"
            " updated_at) VALUES (?, 'Office', 'office-s1', 'm', 'ipp', ?, 1, ?, ?)",
            (pid, json.dumps({"uri": "ipp://printer.example.invalid/ipp"}), _NOW, _NOW),
        )
        for name, payload in _JOBS.items():
            con.execute(
                "INSERT INTO jobs (id, printer_id, state, payload, created_at, updated_at)"
                " VALUES (?, ?, 'done', ?, ?, ?)",
                (ids[name], pid, payload, _NOW, _NOW),
            )
        con.commit()
    return db, ids


def _validate_1_7_1(payload: str) -> None:
    data = json.loads(payload)
    if "kind" in data:
        for cell in [*data["detail"]["cells"], data["detail"]["id_cell"]]:
            v171.SheetCellPayload.model_validate(cell)
    else:
        v171.TapeJobPayload.model_validate(data)


async def test_s1_upgrade_changes_nothing(tmp_path: Path) -> None:
    db = await build_db_1_7_1(tmp_path / "hub.db")
    await migrate(db, _PREV)
    schema = _rows(db, "SELECT type, name, sql FROM sqlite_master ORDER BY name")
    jobs = _rows(db, "SELECT * FROM jobs ORDER BY id")
    await migrate(db, _REV)
    assert _rows(db, "SELECT type, name, sql FROM sqlite_master ORDER BY name") == schema
    assert _rows(db, "SELECT * FROM jobs ORDER BY id") == jobs


async def test_s1_downgrade_makes_every_payload_readable_by_1_7_1(tmp_path: Path) -> None:
    db, ids = await _populated(tmp_path)
    await migrate(db, f"-{HEAD_1_7_1}")
    by_id = {r[0]: str(r[1]) for r in _rows(db, "SELECT id, payload FROM jobs")}
    for name, job_id in ids.items():
        payload = by_id[job_id]
        if name == "broken":
            assert payload == _JOBS[name]  # left alone, not failed on
            continue
        for new in ("spool_classic", "spool_tower", "spool_line", "spool_two_lines", "spool_basic"):
            assert new not in payload, name
        assert '"material"' not in payload, name
        _validate_1_7_1(payload)
    # a Tower comes back as the old spool label; a job without spool data is untouched
    assert json.loads(by_id[ids["tape-spool_tower-PETG-CF"]])["content_type"] == "spool_swatch"
    for narrow in ("spool_line", "spool_two_lines"):
        assert json.loads(by_id[ids[f"tape-{narrow}-PETG-CF"]])["content_type"] == "spool_swatch"
        sheet = json.loads(by_id[ids[f"sheet-{narrow}-None"]])["detail"]["cells"][0]
        assert (sheet["content_type"], sheet["requested_content_type"]) == ("spool_swatch",) * 2
    basic = json.loads(by_id[ids["tape-spool_basic-None"]])
    assert basic["content_type"] == "qr_two_lines"  # 1.7.1 has no spool label without spool data
    assert by_id[ids["other"]] == _JOBS["other"]
    await migrate(db, _REV)  # and up again
    assert {r[0] for r in _rows(db, "SELECT id FROM jobs")} == set(ids.values())


def test_the_new_types_are_unreadable_before_the_downgrade() -> None:
    """Documents the break: 1.7.1 refuses both the new types and ``material``."""
    import pytest
    from pydantic import ValidationError

    for payload in (_tape("spool_classic", None), _tape("spool_swatch", "PETG")):
        with pytest.raises(ValidationError):
            v171.TapeJobPayload.model_validate(json.loads(payload))


def test_the_rewrite_leaves_everything_else_alone() -> None:
    rewrite = _walker()
    payload = json.loads(_tape("spool_tower", "PETG"))
    before = copy.deepcopy(payload)
    assert rewrite(payload) is True
    expected = {**before, "content_type": "spool_swatch"}
    del expected["label_data"]["swatch"]["material"]
    assert payload == expected
    assert rewrite(payload) is False  # idempotent
    plain = {"content_type": "qr_two_lines", "label_data": {"title": "Drill"}}
    assert rewrite(plain) is False and plain["label_data"] == {"title": "Drill"}
