# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Spool label layouts: the way back turns the new types into spool_swatch

Revision ID: 20261203s1
Revises: 20261121e2
Create Date: 2026-12-03 00:01:00.000000

#493 (ADR 0034): 1.8.0 adds the content types ``spool_classic`` and ``spool_tower`` and the
optional ``SpoolSwatch.material``. Neither needs a schema change (``jobs.payload`` is JSON), so the
upgrade is a no-op.

1.7.1 knows neither: its frozen ``ContentType`` has no such value and its ``SpoolSwatch`` is
``extra="forbid"``. The downgrade therefore rewrites every ``jobs`` payload that carries one of
them: ``spool_classic``, ``spool_tower``, ``spool_line`` and ``spool_two_lines`` become
``spool_swatch`` and ``spool_basic`` becomes ``qr_two_lines`` (#503) in ``content_type`` and
``requested_content_type`` (a tape job's top level, and every cell of a sheet page job), and
``material`` is removed from every ``swatch`` object. A Tower job comes back as the old spool label
on 1.7.x. The rewrite runs in Python (``json.loads``, walk, ``json.dumps``), not ``json_set``: the
production SQLite is 3.40. A row whose payload is not JSON is left alone (the same guard as the
other downgrades). ``sheet_cells.label`` needs nothing: the downgrade of ``20261121d1`` drops that
column. The migration logs counts, never contents.
"""

import json
import logging
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261203s1"
down_revision: str | Sequence[str] | None = "20261121e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_log = logging.getLogger("alembic.runtime.migration")

_WAY_BACK = {
    "spool_classic": "spool_swatch",
    "spool_tower": "spool_swatch",
    "spool_line": "spool_swatch",
    "spool_two_lines": "spool_swatch",
    "spool_basic": "qr_two_lines",
}
"""The 1.7.1 content type for each one 1.8.0 added: the spool layouts come back as the swatch
label, the spool without spool data as the general QR layout with two lines (#503)."""
_TYPE_KEYS = ("content_type", "requested_content_type")


def upgrade() -> None:
    """No-op: the content type and the swatch live in the job payload, which is JSON."""


def rewrite_for_1_7_1(node: Any) -> bool:
    """Rewrite ``node`` (a parsed payload) in place for 1.7.1; whether anything changed."""
    changed = False
    if isinstance(node, dict):
        for key in _TYPE_KEYS:
            if node.get(key) in _WAY_BACK:
                node[key] = _WAY_BACK[node[key]]
                changed = True
        swatch = node.get("swatch")
        if isinstance(swatch, dict) and "material" in swatch:
            del swatch["material"]
            changed = True
        for value in node.values():
            changed = rewrite_for_1_7_1(value) or changed
    elif isinstance(node, list):
        for item in node:
            changed = rewrite_for_1_7_1(item) or changed
    return changed


def downgrade() -> None:
    """Make every stored job payload readable by 1.7.1 again."""
    bind = op.get_bind()
    # json_valid guard: a broken payload must not fail the downgrade (SQLite before 3.45 raises).
    rows = bind.execute(
        sa.text(
            "SELECT id, payload FROM jobs WHERE json_valid(payload) AND ("
            "payload LIKE '%spool_classic%' OR payload LIKE '%spool_tower%' "
            "OR payload LIKE '%spool_line%' OR payload LIKE '%spool_two_lines%' "
            "OR payload LIKE '%spool_basic%' "
            "OR payload LIKE '%\"material\"%')"
        )
    ).fetchall()
    rewritten = 0
    for job_id, text in rows:
        payload = json.loads(text)
        if rewrite_for_1_7_1(payload):
            bind.execute(
                sa.text("UPDATE jobs SET payload = :payload WHERE id = :id"),
                {"payload": json.dumps(payload), "id": job_id},
            )
            rewritten += 1
    _log.info("S1 downgrade: %d job payload(s) rewritten for 1.7.1", rewritten)
