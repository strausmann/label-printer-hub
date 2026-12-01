# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The SNMP community is a D5 secret (#412, ADR 0017 amendment, D36).

``connection.snmp`` stores ``community_sealed`` (a ``SecretBox`` token bound to the printer id)
instead of ``community``. Every reader opens it through ``app.services.snmp_secret``; a row that
still holds a plaintext ``community`` is refused, never used. A write never needs the old token:
a new value is sealed fresh when the stored token does not open, a keep with such a token is
``snmp_community_required``.

Every community here is an obviously fake value; no assertion message prints one.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from app.config import Settings, check_secret_key, load_secret_key
from app.config_legacy import LEGACY_ENV_PREFIX
from app.models.printer import Printer
from app.security.secret_box import SecretBox, UndecryptableSecret
from app.services.printer_admin_service import (
    SnmpCommunityRequiredError,
    merge_snmp_community,
    snmp_view,
)
from app.services.printer_runtime import wiring_key
from app.services.snmp_secret import (
    community_aad,
    open_community,
    seal_community,
    snmp_community,
)

FAKE = "fake-community-412"
OTHER = "fake-community-other"
HOST = "192.0.2.41"


def _key(label: bytes) -> bytes:
    """A 32-byte key derived from readable text (no high-entropy literal)."""
    return (label * 32)[:32]


BOX = SecretBox(_key(b"unit-key-a-"))
OTHER_BOX = SecretBox(_key(b"unit-key-b-"))


def _sealed_conn(
    printer_id: UUID,
    value: str = FAKE,
    *,
    box: SecretBox = BOX,
    host: str = HOST,
    port: int = 9100,
    discover: bool = True,
) -> dict[str, Any]:
    return {
        "host": host,
        "port": port,
        "snmp": {"discover": discover, "community_sealed": seal_community(box, printer_id, value)},
    }


def _request(community: str | None, *, host: str = HOST, port: int = 9100) -> dict[str, Any]:
    """The connection as a request carries it (``model_dump``: ``community`` is always there)."""
    return {"host": host, "port": port, "snmp": {"discover": True, "community": community}}


def _token(conn: dict[str, Any]) -> str:
    return str(conn["snmp"]["community_sealed"])


# --- seal and open ---------------------------------------------------------------------------


def test_seal_and_open_round_trip() -> None:
    pid = uuid4()
    for value in (FAKE, "", "public"):
        conn = _sealed_conn(pid, value)
        assert "community" not in conn["snmp"]
        assert open_community(BOX, pid, conn) == value
    assert community_aad(pid) == f"printers.{pid}.snmp.community"


def test_token_of_another_printer_does_not_open() -> None:
    first, second = uuid4(), uuid4()
    copied = _sealed_conn(first)  # the token of the first printer, copied into the second row
    with pytest.raises(UndecryptableSecret):
        open_community(BOX, second, copied)


def test_no_community_key_is_public() -> None:
    pid = uuid4()
    assert open_community(BOX, pid, {"host": HOST, "snmp": {"discover": False}}) == "public"
    assert open_community(BOX, pid, {"host": HOST}) == "public"
    assert open_community(BOX, pid, {}) == "public"


def test_plaintext_community_row_is_refused_not_used() -> None:
    """A row a failed migration left with ``community``: no plaintext fallback."""
    pid = uuid4()
    with pytest.raises(UndecryptableSecret):
        open_community(BOX, pid, {"host": HOST, "snmp": {"discover": True, "community": FAKE}})


def test_snmp_community_opens_a_printer_row() -> None:
    pid = uuid4()
    printer = Printer(
        id=pid,
        name="p",
        slug="p",
        model="PT-P750W",
        backend="ptouch",
        connection=_sealed_conn(pid),
    )
    assert snmp_community(printer, box=BOX) == FAKE
    with pytest.raises(UndecryptableSecret):
        snmp_community(printer, box=OTHER_BOX)


# --- writes ----------------------------------------------------------------------------------


def _printer(pid: UUID, connection: dict[str, Any]) -> Printer:
    return Printer(
        id=pid, name="p", slug="p", model="PT-P750W", backend="ptouch", connection=connection
    )


def test_unchanged_save_keeps_the_token() -> None:
    pid = uuid4()
    stored = _sealed_conn(pid)
    for community in (FAKE, None):
        merged = merge_snmp_community(_request(community), stored, printer_id=pid, box=BOX)
        assert _token(merged) == _token(stored)
        assert "community" not in merged["snmp"]
        assert wiring_key(_printer(pid, merged)) == wiring_key(_printer(pid, stored))


def test_changed_value_reseals() -> None:
    pid = uuid4()
    stored = _sealed_conn(pid)
    merged = merge_snmp_community(_request(OTHER), stored, printer_id=pid, box=BOX)
    assert _token(merged) != _token(stored)
    assert open_community(BOX, pid, merged) == OTHER


def test_none_keeps_the_stored_token() -> None:
    pid = uuid4()
    stored = _sealed_conn(pid)
    request = _request(None)
    del request["snmp"]["community"]  # omitted is the same as null
    merged = merge_snmp_community(request, stored, printer_id=pid, box=BOX)
    assert _token(merged) == _token(stored)


def test_no_stored_value_seals_public() -> None:
    pid = uuid4()
    merged = merge_snmp_community(_request(None), None, printer_id=pid, box=BOX)
    assert open_community(BOX, pid, merged) == "public"
    assert "community" not in merged["snmp"]


def test_the_sealed_key_takes_the_position_of_community() -> None:
    pid = uuid4()
    request = {"host": HOST, "snmp": {"discover": True, "community": FAKE, "extra": 1}}
    merged = merge_snmp_community(request, None, printer_id=pid, box=BOX)
    assert list(merged["snmp"]) == ["discover", "community_sealed", "extra"]


def test_target_change_without_community_still_refused() -> None:
    """Guard (R-296-5a): a kept community never follows the printer to another target."""
    pid = uuid4()
    stored = _sealed_conn(pid)
    for host, port in (("198.51.100.7", 9100), (HOST, 9101)):
        with pytest.raises(SnmpCommunityRequiredError):
            merge_snmp_community(
                _request(None, host=host, port=port), stored, printer_id=pid, box=BOX
            )


def test_new_value_with_an_unopenable_token_is_sealed_fresh() -> None:
    """The recovery path after a key change: the old token is never needed."""
    pid = uuid4()
    stored = _sealed_conn(pid, box=OTHER_BOX)  # sealed under a key the hub no longer has
    merged = merge_snmp_community(_request(OTHER), stored, printer_id=pid, box=BOX)
    assert open_community(BOX, pid, merged) == OTHER
    plaintext_row = {"host": HOST, "snmp": {"discover": True, "community": FAKE}}
    merged = merge_snmp_community(_request(OTHER), plaintext_row, printer_id=pid, box=BOX)
    assert open_community(BOX, pid, merged) == OTHER


def test_keep_with_an_unopenable_token_is_422() -> None:
    pid = uuid4()
    for stored in (
        _sealed_conn(pid, box=OTHER_BOX),
        {"host": HOST, "snmp": {"discover": True, "community": FAKE}},
    ):
        with pytest.raises(SnmpCommunityRequiredError):
            merge_snmp_community(_request(None), stored, printer_id=pid, box=BOX)


def test_discover_with_an_empty_kept_value_is_refused() -> None:
    pid = uuid4()
    stored = _sealed_conn(pid, "", discover=False)
    with pytest.raises(SnmpCommunityRequiredError):
        merge_snmp_community(_request(None), stored, printer_id=pid, box=BOX)


# --- responses ---------------------------------------------------------------------


def test_snmp_view_never_shows_the_token() -> None:
    pid = uuid4()
    conn = _sealed_conn(pid)
    view = snmp_view(conn, printer_id=pid, box=BOX)
    assert view == {"host": HOST, "port": 9100, "snmp": {"discover": True, "community_set": True}}
    assert _token(conn) not in repr(view)
    empty = snmp_view(_sealed_conn(pid, ""), printer_id=pid, box=BOX)
    assert empty["snmp"] == {"discover": True, "community_set": False}
    none = snmp_view({"host": HOST, "snmp": {"discover": False}}, printer_id=pid, box=BOX)
    assert none["snmp"] == {"discover": False, "community_set": False}


def test_snmp_view_counts_an_unopenable_token_as_set() -> None:
    pid = uuid4()
    view = snmp_view(_sealed_conn(pid, "", box=OTHER_BOX), printer_id=pid, box=BOX)
    assert view["snmp"] == {"discover": True, "community_set": True}


# --- the key rule for the migration ----------------------------------------------------------


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def test_load_secret_key_ignores_other_missing_settings(
    clean_settings_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)  # no .env next to the test
    raw = _key(b"migration-key-")
    monkeypatch.setenv("LABELYARD_SECRET_KEY", _b64(raw))
    assert "LABELYARD_PUBLIC_URL" not in os.environ
    assert load_secret_key() == raw


def test_load_secret_key_reads_the_legacy_prefix_and_dotenv(
    clean_settings_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    raw = _key(b"legacy-key-")
    monkeypatch.setenv(LEGACY_ENV_PREFIX + "SECRET_KEY", _b64(raw))
    assert load_secret_key() == raw
    monkeypatch.delenv(LEGACY_ENV_PREFIX + "SECRET_KEY")
    dotenv_raw = _key(b"dotenv-key-")
    (tmp_path / ".env").write_text(
        f"LABELYARD_SECRET_KEY={_b64(dotenv_raw)}\nLABELYARD_SOME_OTHER=1\n", encoding="utf-8"
    )
    assert load_secret_key() == dotenv_raw


def test_load_secret_key_refuses_missing_and_malformed(
    clean_settings_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="LABELYARD_SECRET_KEY"):
        load_secret_key()
    monkeypatch.setenv("LABELYARD_SECRET_KEY", _b64(b"too-short"))
    with pytest.raises(ValueError, match="exactly 32 bytes"):
        load_secret_key()


@pytest.mark.parametrize(
    "text",
    [
        _b64(_key(b"ok-")),
        f"  {_b64(_key(b'ok-'))}\n",
        _b64(b"too-short"),
        _b64(_key(b"long-") + b"x"),
        "",
        "not*base64*at*all",
    ],
)
def test_check_secret_key_matches_the_settings_rule(text: str) -> None:
    """Guard: the extracted rule refuses exactly what ``Settings`` refuses, with its message."""
    settings_error: str | None = None
    try:
        Settings(secret_key=text, public_url="http://localhost:8000", _env_file=None)  # type: ignore[arg-type,call-arg]
    except ValueError as exc:
        settings_error = str(exc)
    try:
        check_secret_key(text)
        rule_error: str | None = None
    except ValueError as exc:
        rule_error = str(exc)
    assert (settings_error is None) == (rule_error is None)
    if rule_error is not None:
        assert settings_error is not None
        assert rule_error in settings_error


def test_a_null_community_is_no_community() -> None:
    """``community: null`` (1.7.x read it as ``public``; E2 leaves it): public, never refused."""
    pid = uuid4()
    row = {"host": HOST, "snmp": {"discover": False, "community": None}}
    assert open_community(BOX, pid, row) == "public"
    assert snmp_view(row, printer_id=pid, box=BOX)["snmp"] == {
        "discover": False,
        "community_set": False,
    }
    merged = merge_snmp_community(_request(None), row, printer_id=pid, box=BOX)
    assert open_community(BOX, pid, merged) == "public"
