# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""the SNMP community of every printer is sealed under D5

Revision ID: 20261121e2
Revises: 20261121d1
Create Date: 2026-11-21 00:08:00.000000

#412 (ADR 0017 amendment, D36): a hub before 1.8.0 stored ``connection.snmp.community`` in
plain text. 1.8.0 stores ``community_sealed`` instead, a ``SecretBox`` token sealed with
``LABELYARD_SECRET_KEY`` whose associated data names the printer id.

**Upgrade**, check then write:

1. load the key (``load_secret_key``: only the secret key, the same sources and rule as the
   hub); missing or malformed stops here;
2. open **every** token already in the table; one that does not open means another key, so
   the migration stops before any change;
3. replace each string ``community`` by ``community_sealed``, at the same key position (the
   ``snmp`` dict is rebuilt in order), so the downgrade restores the row byte for byte.
   A ``community: null`` is left as it is: 1.7.x read it as ``public`` and so does 1.8.0
   (``snmp_secret.open_community``), and the row needs no downgrade.

**Downgrade** (the S11 way back, ADR 0034): load the key, open every token, and only then write
the plaintext ``community`` back in place. Both directions run in one transaction and change
no row when they stop. Errors name the printer id and the error class, never a value; the log
carries counts only.

The associated-data format is a frozen copy of ``app.services.snmp_secret.community_aad``: a
later change there must not change what this migration writes.
"""

import json
import logging
from collections.abc import Sequence
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from alembic import op
from app.config import load_secret_key
from app.security.secret_box import SecretBox

# revision identifiers, used by Alembic.
revision: str = "20261121e2"
down_revision: str | Sequence[str] | None = "20261121d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_log = logging.getLogger("alembic.runtime.migration")

_PLAIN = "community"
_SEALED = "community_sealed"


class SnmpCommunityMigrationError(RuntimeError):
    """E2 stopped before any change; the message names a printer id and a class, no value."""


def _aad(printer_id: UUID) -> str:
    """Frozen copy of ``app.services.snmp_secret.community_aad`` (1.8.0)."""
    return f"printers.{printer_id}.snmp.community"


def _box() -> SecretBox:
    return SecretBox(load_secret_key())  # raises ValueError without the value


_PRINTERS = sa.table("printers", sa.column("id"), sa.column("connection", sa.Text))


def _rows() -> list[tuple[str, UUID, dict[str, Any]]]:
    """Every printer whose connection has an ``snmp`` object: (raw id, id, connection)."""
    out: list[tuple[str, UUID, dict[str, Any]]] = []
    for raw_id, raw in op.get_bind().execute(sa.select(_PRINTERS.c.id, _PRINTERS.c.connection)):
        if raw is None:
            continue
        conn = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(conn, dict) and isinstance(conn.get("snmp"), dict):
            out.append((str(raw_id), UUID(str(raw_id)), conn))
    return out


def _replaced(snmp: dict[str, Any], old: str, new: str, value: str) -> dict[str, Any]:
    """*snmp* with key *old* replaced by *new* at the same position."""
    return {(new if k == old else k): (value if k == old else v) for k, v in snmp.items()}


def _open_all(box: SecretBox, rows: list[tuple[str, UUID, dict[str, Any]]]) -> dict[UUID, str]:
    """Open every token; the first that does not open stops the migration (no change yet)."""
    opened: dict[UUID, str] = {}
    for _raw_id, pid, conn in rows:
        snmp = conn["snmp"]
        if _SEALED not in snmp:
            continue
        if snmp.get(_PLAIN) is not None:
            raise SnmpCommunityMigrationError(
                f"E2: printer {pid} stores the SNMP community both sealed and in plain text"
            )
        token = snmp[_SEALED]
        try:
            if not isinstance(token, str):
                raise TypeError("token is not a string")
            opened[pid] = box.open(token, aad=_aad(pid))
        except Exception as exc:
            raise SnmpCommunityMigrationError(
                f"E2: the SNMP community of printer {pid} does not open with this "
                f"LABELYARD_SECRET_KEY ({type(exc).__name__}); nothing was changed"
            ) from None
    return opened


def _write(raw_id: str, conn: dict[str, Any]) -> None:
    op.get_bind().execute(
        sa.update(_PRINTERS).where(_PRINTERS.c.id == raw_id).values(connection=json.dumps(conn))
    )


def upgrade() -> None:
    """Seal every plaintext community; stop before any change without a usable key."""
    box = _box()
    rows = _rows()
    _open_all(box, rows)  # a key that does not open the existing tokens is another key
    writes: list[tuple[str, dict[str, Any]]] = []
    for raw_id, pid, conn in rows:
        snmp = conn["snmp"]
        value = snmp.get(_PLAIN)
        if not isinstance(value, str):
            continue
        token = box.seal(value, aad=_aad(pid))
        writes.append((raw_id, {**conn, "snmp": _replaced(snmp, _PLAIN, _SEALED, token)}))
    for raw_id, conn in writes:
        _write(raw_id, conn)
    _log.info("E2: %d SNMP communit(ies) sealed", len(writes))


def downgrade() -> None:
    """Open every token first, then write the plaintext ``community`` back in place."""
    box = _box()
    rows = _rows()
    opened = _open_all(box, rows)
    writes = [
        (raw_id, {**conn, "snmp": _replaced(conn["snmp"], _SEALED, _PLAIN, opened[pid])})
        for raw_id, pid, conn in rows
        if pid in opened
    ]
    for raw_id, conn in writes:
        _write(raw_id, conn)
    _log.info("E2: %d SNMP communit(ies) opened for 1.7.x", len(writes))
