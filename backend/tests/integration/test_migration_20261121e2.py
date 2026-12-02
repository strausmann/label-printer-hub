# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Migration E2 (20261121e2, #412): every stored SNMP community is sealed under D5.

Upgrade: ``connection.snmp.community`` becomes ``community_sealed`` (a ``SecretBox`` token bound
to the printer id) at the same key position. Downgrade: the tokens are opened and written back,
so the rows are byte for byte the rows before. Both directions check before they write: a
missing or malformed key, or a key that does not open every token already in the table, stops
the migration before any row changes.

Each wrong-key test also runs the revision's function on a connection that is committed after
the error, so a partial write cannot hide behind Alembic's transaction. Every community is an
obviously fake value.
"""

from __future__ import annotations

import base64
import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.security.secret_box import SecretBox
from sqlalchemy import create_engine, text

_BACKEND = Path(__file__).parents[2]
_ALEMBIC_INI = _BACKEND / "alembic.ini"
_REV = "20261121e2"
_PREV = "20261121d1"
_MODULE = _BACKEND / "alembic/versions/2026_11_21_0008-20261121e2_seal_snmp_community.py"

TAPE_A = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
TAPE_B = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
TAPE_EMPTY = "cccccccccccccccccccccccccccccccc"
TAPE_NO_SNMP = "dddddddddddddddddddddddddddddddd"
TAPE_NULL = "ffffffffffffffffffffffffffffffff"
IPP = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"

CONNECTIONS: dict[str, dict[str, Any]] = {
    TAPE_A: {"host": "192.0.2.41", "port": 9100, "snmp": {"discover": True, "community": "fake-a"}},
    TAPE_B: {
        "host": "192.0.2.42",
        "port": 9100,
        "snmp": {"community": "fake-b", "discover": False},
    },
    TAPE_EMPTY: {"host": "192.0.2.43", "snmp": {"discover": False, "community": ""}, "port": 9100},
    TAPE_NO_SNMP: {"host": "192.0.2.44", "port": 9100},
    TAPE_NULL: {"host": "192.0.2.45", "port": 9100, "snmp": {"discover": False, "community": None}},
    IPP: {"uri": "ipp://printer.example.invalid/ipp/print", "tls_verify": True},
}
PLAINTEXT = {TAPE_A: "fake-a", TAPE_B: "fake-b", TAPE_EMPTY: ""}


def _key(label: bytes) -> bytes:
    return (label * 32)[:32]


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


KEY = _key(b"e2-migration-key-")
WRONG_KEY = _key(b"e2-another-key-")


def _aad(printer_hex: str) -> str:
    return f"printers.{UUID(printer_hex)}.snmp.community"


def _cfg(db: Path) -> Config:
    cfg = Config(str(_ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db}")
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture
def key_env(clean_settings_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Only the secret key in the environment (no public URL), and no ``.env`` in reach."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LABELYARD_SECRET_KEY", _b64(KEY))


@pytest.fixture
def populated(key_env: None, tmp_path: Path) -> Iterator[Path]:
    """A database at the revision before E2: three tape printers with a community (one empty),
    one tape printer without an snmp block and one IPP printer."""
    db = tmp_path / "e2.db"
    command.upgrade(_cfg(db), _PREV)
    eng = create_engine(f"sqlite:///{db}")
    with eng.begin() as c:
        for n, (pid, conn) in enumerate(CONNECTIONS.items()):
            backend = "ipp" if pid == IPP else "ptouch"
            c.execute(
                text(
                    "INSERT INTO printers (id, name, slug, model, backend, connection, enabled, "
                    "queue_timeout_s, cut_defaults_half_cut, created_at, updated_at) VALUES "
                    "(:id, :n, :n, 'PT-P750W', :b, :c, 1, 30, 0, '2026-11-01 00:00:00', "
                    "'2026-11-01 00:00:00')"
                ),
                {"id": pid, "n": f"p{n}", "b": backend, "c": json.dumps(conn)},
            )
    eng.dispose()
    yield db


def _raw(db: Path) -> dict[str, str]:
    eng = create_engine(f"sqlite:///{db}")
    try:
        with eng.connect() as c:
            return {
                str(k): str(v) for k, v in c.execute(text("SELECT id, connection FROM printers"))
            }
    finally:
        eng.dispose()


def _set_raw(db: Path, printer_hex: str, connection: dict[str, Any]) -> None:
    eng = create_engine(f"sqlite:///{db}")
    try:
        with eng.begin() as c:
            c.execute(
                text("UPDATE printers SET connection = :c WHERE id = :id"),
                {"c": json.dumps(connection), "id": printer_hex},
            )
    finally:
        eng.dispose()


def _version(db: Path) -> str:
    eng = create_engine(f"sqlite:///{db}")
    try:
        with eng.connect() as c:
            return str(c.execute(text("SELECT version_num FROM alembic_version")).scalar_one())
    finally:
        eng.dispose()


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("e2_revision", _MODULE)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_committed(db: Path, fn_name: str, *, times: int = 1) -> Exception | None:
    """Run the revision's ``fn_name`` on one connection and COMMIT afterwards, error or not."""
    mod = _module()
    eng = create_engine(f"sqlite:///{db}")
    error: Exception | None = None
    try:
        with eng.connect() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                try:
                    for _ in range(times):
                        getattr(mod, fn_name)()
                except Exception as exc:
                    error = exc
            conn.commit()
    finally:
        eng.dispose()
    return error


# --- upgrade ---------------------------------------------------------------------------------


def test_e2_upgrade_seals_every_community_on_a_populated_db(populated: Path) -> None:
    before = _raw(populated)
    command.upgrade(_cfg(populated), _REV)
    after = _raw(populated)
    box = SecretBox(KEY)

    for pid, plain in PLAINTEXT.items():
        snmp = json.loads(after[pid])["snmp"]
        assert "community" not in snmp
        assert box.open(snmp["community_sealed"], aad=_aad(pid)) == plain
        original = list(CONNECTIONS[pid]["snmp"])
        assert list(snmp) == [k if k != "community" else "community_sealed" for k in original]
        if plain:
            assert plain not in after[pid]
    assert after[TAPE_NO_SNMP] == before[TAPE_NO_SNMP]
    assert after[TAPE_NULL] == before[TAPE_NULL]  # null is no community: left, read as public
    assert after[IPP] == before[IPP]
    assert all('"community"' not in raw for pid, raw in after.items() if pid != TAPE_NULL)


def test_e2_upgrade_without_key_changes_nothing(
    populated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _raw(populated)
    monkeypatch.delenv("LABELYARD_SECRET_KEY")
    with pytest.raises(Exception, match="LABELYARD_SECRET_KEY"):
        command.upgrade(_cfg(populated), _REV)
    assert _raw(populated) == before
    assert _version(populated) == _PREV
    assert isinstance(_run_committed(populated, "upgrade"), ValueError)
    assert _raw(populated) == before


def test_e2_upgrade_with_a_malformed_key_changes_nothing(
    populated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _raw(populated)
    monkeypatch.setenv("LABELYARD_SECRET_KEY", _b64(b"too-short"))
    assert isinstance(_run_committed(populated, "upgrade"), ValueError)
    assert _raw(populated) == before


def test_e2_upgrade_with_wrong_key_and_sealed_rows_changes_nothing(populated: Path) -> None:
    """Every row that is already sealed is opened, not just one: a good token first, then one
    sealed under another key, then the plaintext rows."""
    good = SecretBox(KEY).seal("fake-a", aad=_aad(TAPE_A))
    foreign = SecretBox(WRONG_KEY).seal("fake-b", aad=_aad(TAPE_B))
    _set_raw(populated, TAPE_A, {"host": "192.0.2.41", "snmp": {"community_sealed": good}})
    _set_raw(populated, TAPE_B, {"host": "192.0.2.42", "snmp": {"community_sealed": foreign}})
    before = _raw(populated)

    with pytest.raises(Exception, match=TAPE_B[:8]):
        command.upgrade(_cfg(populated), _REV)
    assert _raw(populated) == before
    assert _version(populated) == _PREV

    error = _run_committed(populated, "upgrade")
    assert error is not None
    assert "fake-" not in str(error)
    assert _raw(populated) == before


def test_e2_upgrade_twice_is_a_no_op(populated: Path) -> None:
    once = _run_committed(populated, "upgrade")
    assert once is None
    after_once = _raw(populated)
    assert _run_committed(populated, "upgrade") is None
    assert _raw(populated) == after_once


# --- downgrade -------------------------------------------------------------------------------


def test_e2_downgrade_restores_rows_byte_for_byte(populated: Path) -> None:
    before = _raw(populated)
    command.upgrade(_cfg(populated), _REV)
    assert _raw(populated) != before
    command.downgrade(_cfg(populated), _PREV)
    assert _raw(populated) == before
    command.upgrade(_cfg(populated), _REV)  # and up again
    assert all('"community"' not in raw for p, raw in _raw(populated).items() if p != TAPE_NULL)


def test_e2_downgrade_with_wrong_key_changes_nothing(
    populated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every token is opened before the first row is written back: here the first row opens
    under the downgrade's key and a later one does not."""
    command.upgrade(_cfg(populated), _REV)
    monkeypatch.setenv("LABELYARD_SECRET_KEY", _b64(WRONG_KEY))
    resealed = json.loads(_raw(populated)[TAPE_A])
    resealed["snmp"]["community_sealed"] = SecretBox(WRONG_KEY).seal("fake-a", aad=_aad(TAPE_A))
    _set_raw(populated, TAPE_A, resealed)
    sealed = _raw(populated)

    with pytest.raises(Exception, match=TAPE_B[:8]):
        command.downgrade(_cfg(populated), _PREV)
    assert _raw(populated) == sealed
    assert _version(populated) == _REV

    error = _run_committed(populated, "downgrade")
    assert error is not None
    assert "fake-" not in str(error)
    assert _raw(populated) == sealed


def test_e2_downgrade_without_key_changes_nothing(
    populated: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command.upgrade(_cfg(populated), _REV)
    sealed = _raw(populated)
    monkeypatch.delenv("LABELYARD_SECRET_KEY")
    assert isinstance(_run_committed(populated, "downgrade"), ValueError)
    assert _raw(populated) == sealed
