# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""what was printed on each sheet cell: label and print time

Revision ID: 20261121d1
Revises: 20261121c2
Create Date: 2026-11-21 00:07:00.000000

#248 (design 8.1, ADR 0034): two nullable columns on ``sheet_cells``. ``label`` (JSON) holds what
the hub printed into the cell, written at reservation; ``printed_at`` the time the cell turned
``used``. Every existing cell keeps ``NULL`` in both: cells printed before 1.8.0 show "not
recorded".

The downgrade drops both columns; every cell stays with its state, source, purpose and ref. The
labels are lost on the way back, which 1.7.x never had. Job payloads are not touched: the label
lives on the cell, not in the job.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261121d1"
down_revision: str | Sequence[str] | None = "20261121c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("sheet_cells") as batch:
        batch.add_column(sa.Column("label", sa.JSON, nullable=True))
        batch.add_column(sa.Column("printed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("sheet_cells") as batch:
        batch.drop_column("printed_at")
        batch.drop_column("label")
