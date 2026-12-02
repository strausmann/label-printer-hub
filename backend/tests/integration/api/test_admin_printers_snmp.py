# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The SNMP community is write-only (#296, R-296-5).

No printer response (admin or read routes) carries ``connection.snmp.community``; it reports
``connection.snmp.community_set`` instead. On create and update, a ``snmp`` object without a
``community`` key, or with ``null``, keeps the stored community (``"public"`` on create); a
non-empty string replaces it. The audit trail keeps redacting it.

The planted community is an obviously fake value; every check also greps the raw response
text and the captured logs for it. Hosts are TEST-NET addresses; every SNMP query the printer
runtime would send is patched, so no network is touched.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import app.models  # noqa: F401
import bcrypt
import pytest
from app.config import get_settings
from app.models.api_key import ApiKey
from app.models.printer import Printer, PrinterAudit
from app.printer_backends.snmp_helper import PreflightStatus
from app.security.secret_box import SecretBox, UndecryptableSecret, secret_box_from_settings
from app.services.snmp_secret import open_community, seal_community
from sqlalchemy import select, text

from tests.integration.api import test_printer_live_wiring as _live_wiring
from tests.integration.api.test_printer_live_wiring import Live

pytestmark = pytest.mark.asyncio

PLANTED = "s3cret-t1-community"
ADMIN = "/api/v1/admin/printers"


@pytest.fixture(autouse=True)
def snmp_calls() -> Iterator[dict[str, AsyncMock]]:
    """The runtime wires printers with ``snmp.discover``; keep every SNMP query local.

    Yields the stubs, so a test can assert that no SNMP request was made at all.
    """
    stubs = {
        "model": AsyncMock(return_value="PT-P750W"),
        "probe_preflight": AsyncMock(
            return_value=PreflightStatus(hr_printer_status="idle", loaded_tape_mm=12)
        ),
        "identity": AsyncMock(return_value=None),
        "print_preflight": AsyncMock(
            return_value=PreflightStatus(hr_printer_status="idle", loaded_tape_mm=12)
        ),
    }
    with (
        patch("app.services.printer_runtime._resolve_model_id_from_config", stubs["model"]),
        patch(
            "app.services.producers.status_probe_producer.query_preflight",
            stubs["probe_preflight"],
        ),
        patch("app.services.producers.status_probe_producer.query_identity", stubs["identity"]),
        patch("app.printer_backends.ptouch_backend.query_preflight", stubs["print_preflight"]),
    ):
        yield stubs


def _factory():
    import app.db.engine as _engine_module

    return _engine_module.async_session


async def _key(scopes: list[str]) -> dict[str, str]:
    plaintext = f"lh_pat_{uuid4().hex}"
    hashed = bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode()
    async with _factory()() as s:
        s.add(
            ApiKey(
                name=f"snmp-{uuid4().hex[:6]}",
                key_hash=hashed,
                key_prefix=plaintext[:16],
                scopes=scopes,
                allowed_printer_ids=[],
                enabled=True,
                rate_limit_per_minute=600,
            )
        )
        await s.commit()
    return {"X-Label-Hub-Key": plaintext}


live = _live_wiring.live  # the real lifespan with an admin caller, for the key-change tests


def _box() -> SecretBox:
    return secret_box_from_settings(get_settings())


async def _insert_printer(
    community: str | None = PLANTED, discover: bool = True, box: SecretBox | None = None
) -> Printer:
    """A tape printer row as 1.8.0 stores it: the community sealed (#412)."""
    slug = f"snmp-{uuid4().hex[:8]}"
    printer_id = uuid4()
    snmp: dict[str, Any] = {"discover": discover}
    if community is not None:
        snmp["community_sealed"] = seal_community(box or _box(), printer_id, community)
    async with _factory()() as s:
        printer = Printer(
            id=printer_id,
            name=slug,
            slug=slug,
            model="PT-P750W",
            backend="ptouch",
            connection={"host": "192.0.2.41", "port": 9100, "snmp": snmp},
        )
        s.add(printer)
        await s.commit()
        await s.refresh(printer)
        return printer


async def _stored_connection(printer_id: UUID) -> dict[str, Any]:
    async with _factory()() as s:
        row = (await s.execute(select(Printer).where(Printer.id == printer_id))).scalar_one()
        return dict(row.connection or {})


async def _stored_community(printer_id: UUID) -> str:
    """The stored community, opened with the hub's key (never printed)."""
    return open_community(_box(), printer_id, await _stored_connection(printer_id))


async def _raw_connection(printer_id: UUID) -> str:
    """The ``printers.connection`` column as the database holds it."""
    async with _factory()() as s:
        row = await s.execute(
            text("SELECT connection FROM printers WHERE id = :id"), {"id": printer_id.hex}
        )
        return str(row.scalar_one())


def _assert_no_community(snmp: dict[str, Any]) -> None:
    assert "community" not in snmp
    assert snmp["community_set"] is True


async def test_admin_read_has_community_set_not_value(api_client_with_seed, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    printer = await _insert_printer()
    headers = await _key(["admin"])

    one = await api_client_with_seed.get(f"{ADMIN}/{printer.slug}", headers=headers)
    assert one.status_code == 200, one.text
    assert one.json()["connection"]["snmp"] == {"discover": True, "community_set": True}
    assert PLANTED not in one.text

    listed = await api_client_with_seed.get(ADMIN, headers=headers)
    assert listed.status_code == 200, listed.text
    row = next(p for p in listed.json() if p["slug"] == printer.slug)
    assert row["connection"]["snmp"] == {"discover": True, "community_set": True}
    assert PLANTED not in listed.text
    assert PLANTED not in caplog.text


async def test_admin_read_without_stored_community_reports_false(api_client_with_seed) -> None:
    printer = await _insert_printer(community=None, discover=False)
    headers = await _key(["admin"])
    resp = await api_client_with_seed.get(f"{ADMIN}/{printer.slug}", headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["connection"]["snmp"] == {"discover": False, "community_set": False}


async def test_printer_read_key_never_sees_community(api_client_with_seed, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    printer = await _insert_printer()
    for scopes in (["read"], ["admin"]):
        headers = await _key(scopes)
        # A read key gets no tape connection at all (#234); only an admin sees the snmp block,
        # and never with the community in it (#296).
        admin = scopes == ["admin"]
        listed = await api_client_with_seed.get("/api/v1/printers", headers=headers)
        assert listed.status_code == 200, listed.text
        row = next(p for p in listed.json() if p["id"] == str(printer.id))
        if admin:
            _assert_no_community(row["connection"]["snmp"])
        else:
            assert row["connection"] == {}
        assert PLANTED not in listed.text

        one = await api_client_with_seed.get(f"/api/v1/printers/{printer.id}", headers=headers)
        assert one.status_code == 200, one.text
        if admin:
            _assert_no_community(one.json()["connection"]["snmp"])
        else:
            assert one.json()["connection"] == {}
        assert PLANTED not in one.text
    assert PLANTED not in caplog.text


async def _put_snmp(
    client, slug: str, snmp: dict[str, Any], host: str = "192.0.2.41", port: int = 9100
):
    headers = await _key(["admin"])
    body = {"connection": {"host": host, "port": port, "snmp": snmp}}
    return await client.put(f"{ADMIN}/{slug}", json=body, headers=headers)


async def test_update_without_community_keeps_stored(api_client_with_seed, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    printer = await _insert_printer()
    resp = await _put_snmp(api_client_with_seed, printer.slug, {"discover": True})
    assert resp.status_code == 200, resp.text
    assert PLANTED not in resp.text
    _assert_no_community(resp.json()["connection"]["snmp"])
    stored = await _stored_connection(printer.id)
    assert list(stored["snmp"]) == ["discover", "community_sealed"]
    assert await _stored_community(printer.id) == PLANTED
    assert PLANTED not in caplog.text


async def test_update_with_null_community_keeps_stored(api_client_with_seed) -> None:
    printer = await _insert_printer()
    resp = await _put_snmp(
        api_client_with_seed, printer.slug, {"discover": False, "community": None}
    )
    assert resp.status_code == 200, resp.text
    assert await _stored_community(printer.id) == PLANTED


async def test_update_with_community_replaces_it(api_client_with_seed) -> None:
    printer = await _insert_printer()
    resp = await _put_snmp(
        api_client_with_seed, printer.slug, {"discover": True, "community": "n3w"}
    )
    assert resp.status_code == 200, resp.text
    assert "n3w" not in resp.text
    assert await _stored_community(printer.id) == "n3w"


async def test_update_of_a_row_without_community_stores_public(api_client_with_seed) -> None:
    printer = await _insert_printer(community=None, discover=False)
    resp = await _put_snmp(api_client_with_seed, printer.slug, {"discover": True})
    assert resp.status_code == 200, resp.text
    assert await _stored_community(printer.id) == "public"


async def test_update_with_empty_community_and_discover_is_refused(api_client_with_seed) -> None:
    printer = await _insert_printer()
    resp = await _put_snmp(api_client_with_seed, printer.slug, {"discover": True, "community": ""})
    assert resp.status_code == 422, resp.text
    assert PLANTED not in resp.text
    assert await _stored_community(printer.id) == PLANTED


async def test_create_without_community_stores_public(api_client_with_seed) -> None:
    headers = await _key(["admin"])
    slug = f"snmp-new-{uuid4().hex[:6]}"
    body = {
        "name": slug,
        "slug": slug,
        "model": "PT-P750W",
        "backend": "ptouch",
        "connection": {"host": "192.0.2.42", "port": 9100, "snmp": {"discover": True}},
    }
    resp = await api_client_with_seed.post(ADMIN, json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    _assert_no_community(resp.json()["connection"]["snmp"])
    pid = UUID(resp.json()["id"])
    assert list((await _stored_connection(pid))["snmp"]) == ["discover", "community_sealed"]
    assert await _stored_community(pid) == "public"


async def test_create_with_community_stores_it_and_hides_it(api_client_with_seed) -> None:
    headers = await _key(["admin"])
    slug = f"snmp-new-{uuid4().hex[:6]}"
    body = {
        "name": slug,
        "slug": slug,
        "model": "PT-P750W",
        "backend": "ptouch",
        "connection": {
            "host": "192.0.2.42",
            "port": 9100,
            "snmp": {"discover": True, "community": PLANTED},
        },
    }
    resp = await api_client_with_seed.post(ADMIN, json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    assert PLANTED not in resp.text
    assert await _stored_community(UUID(resp.json()["id"])) == PLANTED


async def test_audit_trail_still_redacts(api_client_with_seed) -> None:
    printer = await _insert_printer()
    resp = await _put_snmp(api_client_with_seed, printer.slug, {"discover": True})
    assert resp.status_code == 200, resp.text
    async with _factory()() as s:
        audit = (
            (await s.execute(select(PrinterAudit).where(PrinterAudit.printer_id == printer.id)))
            .scalars()
            .all()
        )
    assert len(audit) == 1
    assert audit[0].after_json is not None
    assert audit[0].after_json["connection"]["snmp"]["community_sealed"] == "***REDACTED***"
    assert audit[0].before_json is not None
    assert audit[0].before_json["connection"]["snmp"]["community_sealed"] == "***REDACTED***"
    assert PLANTED not in str(audit[0].after_json)
    assert PLANTED not in str(audit[0].before_json)


async def test_discovery_without_any_community_is_refused(api_client_with_seed) -> None:
    """An old row that stored ``""``: nothing to keep, so discovery cannot be switched on."""
    printer = await _insert_printer(community="", discover=False)
    resp = await _put_snmp(api_client_with_seed, printer.slug, {"discover": True})
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["error_code"] == "snmp_community_required"
    assert (await _stored_connection(printer.id))["snmp"]["discover"] is False
    assert await _stored_community(printer.id) == ""


# --- A new SNMP target needs the community again (security fix, #296) -------------------
#
# The community is write-only. Keeping it across a change of host or port would send the
# stored secret over SNMP to whatever host the request names, so a changed target without a
# community is refused before anything is saved or wired.
#
# A change of the print port alone is refused too, although SNMP always goes to port 161 and
# the community would still reach the same host. That is the deliberate, stricter rule
# (R-296-5a, the maintainer's requirement), not a leak path.


def _call_target(args: Any) -> tuple[str, int] | None:
    """The (host, port) an SNMP stub was called for: a host argument or a printer config."""
    values = [*args.args, *args.kwargs.values()]
    for value in values:
        host = getattr(value, "host", None)
        if host is not None:
            return str(host), int(getattr(value, "port", 9100))
    for value in values:
        if isinstance(value, str):
            return value, 9100  # query_preflight(host, ...): SNMP itself has no print port
    return None


@pytest.mark.parametrize(
    ("host", "port"),
    [("198.51.100.7", 9100), ("192.0.2.41", 9101)],
    ids=["host-changed", "port-changed"],
)
async def test_changed_target_without_community_is_refused(
    api_client_with_seed, snmp_calls, host: str, port: int
) -> None:
    """A new host is refused to protect the secret. A new print port alone is refused as well,
    by design: SNMP always goes to port 161, so no secret moves, but the rule is "same target"
    and the controller chose the stricter reading (R-296-5a). Do not relax it to host-only
    without a decision."""
    printer = await _insert_printer()
    resp = await _put_snmp(api_client_with_seed, printer.slug, {"discover": True}, host, port)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["error_code"] == "snmp_community_required"
    assert PLANTED not in resp.text
    stored = await _stored_connection(printer.id)
    assert (stored["host"], stored["port"]) == ("192.0.2.41", 9100)
    assert await _stored_community(printer.id) == PLANTED
    # The hub's start-up wires the stored row (old target) during the first request; what
    # must never happen is an SNMP call towards the target the refused request named.
    for name, call in snmp_calls.items():
        for args in call.await_args_list:
            assert (host, port) != _call_target(args), f"SNMP stub {name} reached {host}:{port}"
    # For the port-only case this is a policy signal, not a leak: the stub reports the print port.


async def test_changed_target_with_null_community_is_refused(api_client_with_seed) -> None:
    printer = await _insert_printer(discover=False)
    resp = await _put_snmp(
        api_client_with_seed, printer.slug, {"discover": False, "community": None}, "198.51.100.7"
    )
    assert resp.status_code == 422, resp.text
    assert (await _stored_connection(printer.id))["host"] == "192.0.2.41"


async def test_changed_target_with_community_is_saved(api_client_with_seed) -> None:
    printer = await _insert_printer()
    resp = await _put_snmp(
        api_client_with_seed,
        printer.slug,
        {"discover": True, "community": "n3w"},
        "198.51.100.7",
    )
    assert resp.status_code == 200, resp.text
    stored = await _stored_connection(printer.id)
    assert stored["host"] == "198.51.100.7"
    assert await _stored_community(printer.id) == "n3w"


async def test_same_target_after_normalisation_keeps_stored(api_client_with_seed) -> None:
    """Case and surrounding blanks of the host are not a new target."""
    async with _factory()() as s:
        slug = f"snmp-{uuid4().hex[:8]}"
        pid = uuid4()
        printer = Printer(
            id=pid,
            name=slug,
            slug=slug,
            model="PT-P750W",
            backend="ptouch",
            connection={
                "host": "Printer.Example.Invalid",
                "port": 9100,
                "snmp": {
                    "discover": True,
                    "community_sealed": seal_community(_box(), pid, PLANTED),
                },
            },
        )
        s.add(printer)
        await s.commit()
        await s.refresh(printer)
    resp = await _put_snmp(
        api_client_with_seed, printer.slug, {"discover": True}, " printer.example.invalid "
    )
    assert resp.status_code == 200, resp.text
    assert await _stored_community(printer.id) == PLANTED


async def test_changed_target_of_a_row_without_community_stores_public(
    api_client_with_seed,
) -> None:
    """Nothing stored, nothing to leak: the new target gets ``public``."""
    printer = await _insert_printer(community=None, discover=False)
    resp = await _put_snmp(api_client_with_seed, printer.slug, {"discover": False}, "198.51.100.7")
    assert resp.status_code == 200, resp.text
    assert await _stored_community(printer.id) == "public"


# --- #412: the community is stored encrypted (D5, D36) ------------------------------------


def _tape_body(slug: str, community: str | None = PLANTED) -> dict[str, Any]:
    snmp: dict[str, Any] = {"discover": True}
    if community is not None:
        snmp["community"] = community
    return {
        "name": slug,
        "slug": slug,
        "model": "PT-P750W",
        "backend": "ptouch",
        "connection": {"host": "192.0.2.42", "port": 9100, "snmp": snmp},
    }


async def test_create_stores_no_plaintext_community(api_client_with_seed) -> None:
    headers = await _key(["admin"])
    slug = f"snmp-raw-{uuid4().hex[:6]}"
    resp = await api_client_with_seed.post(ADMIN, json=_tape_body(slug), headers=headers)
    assert resp.status_code == 201, resp.text
    pid = UUID(resp.json()["id"])
    raw = await _raw_connection(pid)
    assert PLANTED not in raw
    assert '"community_sealed"' in raw
    assert '"community"' not in raw
    assert await _stored_community(pid) == PLANTED


async def test_printer_responses_unchanged_by_sealing(api_client_with_seed) -> None:
    """Guard: the sealed row reads exactly as the 1.7.x plaintext row did (``community_set``)."""
    printer = await _insert_printer()
    expected = {
        "host": "192.0.2.41",
        "port": 9100,
        "snmp": {"discover": True, "community_set": True},
    }
    headers = await _key(["admin"])
    for url in (f"{ADMIN}/{printer.slug}", f"/api/v1/printers/{printer.id}"):
        resp = await api_client_with_seed.get(url, headers=headers)
        assert resp.status_code == 200, resp.text
        connection = resp.json()["connection"]
        assert connection == expected
        assert list(connection) == ["host", "port", "snmp"]
        assert list(connection["snmp"]) == ["discover", "community_set"]
        assert "community_sealed" not in resp.text
    for url in (ADMIN, "/api/v1/printers"):
        listed = await api_client_with_seed.get(url, headers=headers)
        assert listed.status_code == 200, listed.text
        assert "community_sealed" not in listed.text
        assert PLANTED not in listed.text


_WRONG_KEY_BOX = SecretBox(b"a-key-this-hub-never-had-012345!")


async def _created_then_key_changed(live: Live, slug: str) -> UUID:
    """A printer created through the API, then its token re-sealed under another key."""
    with patch(
        "app.services.printer_runtime._resolve_model_id_from_config",
        AsyncMock(return_value="PT-P750W"),
    ):
        resp = await live.client.post(ADMIN, json=_tape_body(slug))
    assert resp.status_code == 201, resp.text
    pid = UUID(resp.json()["id"])
    async with _factory()() as s:
        row = (await s.execute(select(Printer).where(Printer.id == pid))).scalar_one()
        connection = dict(row.connection or {})
        connection["snmp"] = {
            "discover": True,
            "community_sealed": seal_community(_WRONG_KEY_BOX, pid, PLANTED),
        }
        row.connection = connection
        s.add(row)
        await s.commit()
    await live.runtime.reconcile(pid)
    return pid


async def test_resetting_the_community_after_a_key_change_works(live: Live, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    with patch(
        "app.services.printer_runtime._resolve_model_id_from_config",
        AsyncMock(return_value="PT-P750W"),
    ):
        pid = await _created_then_key_changed(live, "snmp-rekey")
        before = (await live.client.get(f"/api/v1/printers/{pid}")).json()
        assert (before["wiring"], before["wiring_reason"]) == ("not_wired", "secret_undecryptable")

        body = {
            "connection": {
                "host": "192.0.2.42",
                "port": 9100,
                "snmp": {"discover": True, "community": "fresh-fake"},
            }
        }
        resp = await live.client.put(f"{ADMIN}/snmp-rekey", json=body)
        assert resp.status_code == 200, resp.text
        assert (resp.json()["wiring"], resp.json()["wiring_reason"]) == ("wired", None)
    assert await _stored_community(pid) == "fresh-fake"
    assert "fresh-fake" not in resp.text
    assert "fresh-fake" not in caplog.text
    assert PLANTED not in caplog.text


async def test_patch_keep_after_a_key_change_is_422(live: Live) -> None:
    with patch(
        "app.services.printer_runtime._resolve_model_id_from_config",
        AsyncMock(return_value="PT-P750W"),
    ):
        pid = await _created_then_key_changed(live, "snmp-keep")
        body = {"connection": {"host": "192.0.2.42", "port": 9100, "snmp": {"discover": True}}}
        resp = await live.client.put(f"{ADMIN}/snmp-keep", json=body)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["error_code"] == "snmp_community_required"
    with pytest.raises(UndecryptableSecret):  # still the old token, sealed under the other key
        await _stored_community(pid)


async def test_a_printer_list_builds_one_secret_box(api_client_with_seed, monkeypatch) -> None:
    """Review minor (#412): ``community_set`` of a list opens every row with one D5 box."""
    import app.services.snmp_secret as snmp_secret_module

    for _ in range(3):
        await _insert_printer()
    headers = await _key(["admin"])
    built: list[int] = []
    real = snmp_secret_module.secret_box_from_settings

    def counting(settings: Any) -> SecretBox:
        built.append(1)
        return real(settings)

    monkeypatch.setattr(snmp_secret_module, "secret_box_from_settings", counting)
    for url in (ADMIN, "/api/v1/printers"):
        built.clear()
        resp = await api_client_with_seed.get(url, headers=headers)
        assert resp.status_code == 200, resp.text
        assert len(resp.json()) >= 3
        assert len(built) == 1, url
