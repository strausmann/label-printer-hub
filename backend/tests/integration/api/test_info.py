# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""GET /api/v1/info (public) and GET /api/v1/system/logs (admin)."""

from __future__ import annotations

import base64
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import app.models  # noqa: F401
import bcrypt
import pytest
from app.config import get_settings
from app.models.api_key import ApiKey
from sqlalchemy import select

FAKE_BOOTSTRAP = "fake-bootstrap-key-for-tests-0123456789ab"
FAKE_TRUST = "fake-trust-token-for-tests-0123456789abcdef"
FAKE_SECRET_KEY = base64.urlsafe_b64encode(b"k" * 32).decode()  # valid 32-byte fake key
FAKE_WEBHOOK = "fake-webhook-key-for-tests-0123456789abcdef"
FAKE_PAPERLESS = "fake-paperless-token-for-tests-xyz"

FEATURE_KEYS = {"jobs", "lookup", "scan", "parts", "sheets", "calibration", "asn", "kept"}


def _factory():
    import app.db.engine as _engine_module

    return _engine_module.async_session


async def _insert_admin_key(
    *,
    enabled: bool = True,
    expires_in: timedelta | None = None,
    scopes: list[str] | None = None,
) -> None:
    plaintext = f"lh_pat_{uuid4().hex}"
    async with _factory()() as s:
        s.add(
            ApiKey(
                name=f"admin-{uuid4().hex[:6]}",
                key_hash=bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode(),
                key_prefix=plaintext[:16],
                scopes=scopes if scopes is not None else ["admin"],
                enabled=enabled,
                expires_at=(datetime.now(UTC) + expires_in) if expires_in else None,
            )
        )
        await s.commit()


async def test_info_shape(api_client_with_seed) -> None:
    resp = await api_client_with_seed.get("/api/v1/info")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {
        "version",
        "revision",
        "build_date",
        "default_language",
        "display_name",
        "auth",
        "features",
        "integrations",
        "license",
        "source_url",
    }
    assert set(body["auth"]) == {"sso_configured", "bootstrap_open", "first_run"}
    assert set(body["features"]) == FEATURE_KEYS
    assert [k for k, v in body["features"].items() if v] == [
        "jobs",
        "lookup",
        "scan",
        "sheets",
        "calibration",
    ]
    assert body["default_language"] == "en"
    assert body["display_name"] == "Labelyard"
    assert body["auth"] == {"sso_configured": False, "bootstrap_open": False, "first_run": True}
    # The drawing numbers of the calibration page are behind sign-in (the calibration routes).
    assert "calibration_scale" not in body


async def test_info_sso_configured_follows_trust_token(
    api_client_with_seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LABELYARD_SSO_TRUST_TOKEN", FAKE_TRUST)
    get_settings.cache_clear()
    body = (await api_client_with_seed.get("/api/v1/info")).json()
    assert body["auth"]["sso_configured"] is True


async def test_bootstrap_open_reflects_admin_keys(
    api_client_with_seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def bootstrap_open() -> bool:
        resp = await api_client_with_seed.get("/api/v1/info")
        return resp.json()["auth"]["bootstrap_open"]

    # No bootstrap key configured -> closed.
    assert await bootstrap_open() is False

    monkeypatch.setenv("LABELYARD_BOOTSTRAP_ADMIN_KEY", FAKE_BOOTSTRAP)
    get_settings.cache_clear()
    assert await bootstrap_open() is True

    # A disabled admin key does not close it.
    await _insert_admin_key(enabled=False)
    assert await bootstrap_open() is True

    # An enabled admin key does.
    await _insert_admin_key()
    assert await bootstrap_open() is False


async def test_info_never_contains_secrets(
    api_client_with_seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in {
        "BOOTSTRAP_ADMIN_KEY": FAKE_BOOTSTRAP,
        "SSO_TRUST_TOKEN": FAKE_TRUST,
        "SECRET_KEY": FAKE_SECRET_KEY,
        "WEBHOOK_API_KEY": FAKE_WEBHOOK,
        "PAPERLESS_TOKEN": FAKE_PAPERLESS,
    }.items():
        monkeypatch.setenv(f"LABELYARD_{name}", value)
    get_settings.cache_clear()
    resp = await api_client_with_seed.get("/api/v1/info")
    assert resp.status_code == 200
    for value in (FAKE_BOOTSTRAP, FAKE_TRUST, FAKE_SECRET_KEY, FAKE_WEBHOOK, FAKE_PAPERLESS):
        assert value not in resp.text


async def test_system_logs_admin_only_and_capped(client, api_client_with_seed) -> None:
    from app.observability.log_buffer import LOG_BUFFER_CAPACITY

    # Without credentials the endpoint is closed.
    assert (await api_client_with_seed.get("/api/v1/system/logs")).status_code in (401, 403)

    log = logging.getLogger("app.test.logbuffer")
    log.warning("first %s", "warning")
    log.info("below threshold")
    for i in range(LOG_BUFFER_CAPACITY + 100):
        log.error("filler %d", i)

    resp = await client.get("/api/v1/system/logs?limit=200")
    assert resp.status_code == 200
    # Other loggers (e.g. session setup) may add records of their own; look at ours.
    items = [i for i in resp.json() if i["logger"] == "app.test.logbuffer"]
    assert len(resp.json()) == 200
    assert set(items[0]) == {"ts", "level", "logger", "message"}
    assert items[-1]["message"] == f"filler {LOG_BUFFER_CAPACITY + 99}"
    assert items[-1]["level"] == "ERROR"
    assert items[-1]["logger"] == "app.test.logbuffer"

    everything = (await client.get("/api/v1/system/logs?limit=100000")).json()
    assert len(everything) == LOG_BUFFER_CAPACITY
    assert all(item["message"] != "below threshold" for item in everything)
    assert all(item["message"] != "first warning" for item in everything)  # evicted


async def test_info_integrations_follow_is_configured(
    api_client_with_seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.integrations.registry import IntegrationRegistry

    # Nothing is bound in this app (no lifespan), so every integration reads as not set up.
    body = (await api_client_with_seed.get("/api/v1/info")).json()
    assert body["integrations"] == [
        {"name": "snipeit", "configured": False, "searchable": False},
        {"name": "grocy", "configured": False, "searchable": False},
        # #242/#383: Spoolman lists and searches its spools.
        {"name": "spoolman", "configured": False, "searchable": True},
    ]

    monkeypatch.setattr(IntegrationRegistry.get("grocy"), "is_configured", lambda: True)
    body = (await api_client_with_seed.get("/api/v1/info")).json()
    assert {i["name"]: i["configured"] for i in body["integrations"]} == {
        "snipeit": False,
        "grocy": True,
        "spoolman": False,
    }


async def test_info_integrations_leak_no_url_or_key(
    api_client_with_seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.integrations.registry import IntegrationRegistry

    url, key = "https://snipe-it.example.invalid", "fake-snipeit-key-for-tests-0123456789"
    plugin = IntegrationRegistry.get("snipeit")
    monkeypatch.setattr(plugin, "is_configured", lambda: True)
    monkeypatch.setattr(plugin, "_base_url", url, raising=False)
    monkeypatch.setattr(plugin, "_api_key", key, raising=False)
    resp = await api_client_with_seed.get("/api/v1/info")
    assert {i["name"]: i["configured"] for i in resp.json()["integrations"]}["snipeit"] is True
    assert url not in resp.text and "snipe-it.example" not in resp.text and key not in resp.text
    assert all(set(i) == {"name", "configured", "searchable"} for i in resp.json()["integrations"])


async def test_info_license_and_source(
    api_client_with_seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Public (no session): the licence and the link to the running build's source."""
    import app.main as main_module

    repo = "https://github.com/strausmann/labelyard"
    monkeypatch.setattr(main_module, "HUB_VERSION", "1.1.0")
    monkeypatch.setattr(main_module, "HUB_REVISION", "0123456789abcdef0123456789abcdef01234567")
    monkeypatch.setattr(main_module, "HUB_REPO_URL", repo)
    resp = await api_client_with_seed.get("/api/v1/info")
    assert resp.status_code == 200
    body = resp.json()
    assert body["license"] == "AGPL-3.0-or-later"
    assert body["source_url"] == f"{repo}/tree/v1.1.0"


async def test_openapi_license(api_client_with_seed) -> None:
    resp = await api_client_with_seed.get("/openapi.json")
    assert resp.json()["info"]["license"] == {
        "name": "AGPL-3.0-or-later",
        "identifier": "AGPL-3.0-or-later",
    }


# -- auth.first_run (newcomer walkthrough of 1.8.0-rc.1) --------------------------------------


async def _first_run(client) -> bool:  # type: ignore[no-untyped-def]
    resp = await client.get("/api/v1/info")
    assert resp.status_code == 200
    value = resp.json()["auth"]["first_run"]
    assert isinstance(value, bool)
    return value


async def test_first_run_is_true_until_an_enabled_admin_key_exists(api_client_with_seed) -> None:
    """The sign-in page shows the create-key command only while the hub has no admin key."""
    assert await _first_run(api_client_with_seed) is True
    await _insert_admin_key(enabled=False)  # a disabled admin key signs nobody in
    assert await _first_run(api_client_with_seed) is True
    await _insert_admin_key(expires_in=timedelta(seconds=-60))  # nor does an expired one
    assert await _first_run(api_client_with_seed) is True
    await _insert_admin_key()
    assert await _first_run(api_client_with_seed) is False


async def test_first_run_ignores_non_admin_keys_and_honours_a_future_expiry(
    api_client_with_seed,
) -> None:
    """Many print keys do not close first run; an admin key that expires later does."""
    for _ in range(25):
        await _insert_admin_key(scopes=["print"])
    assert await _first_run(api_client_with_seed) is True
    await _insert_admin_key(scopes=["print", "admin"], expires_in=timedelta(hours=1))
    assert await _first_run(api_client_with_seed) is False


async def test_first_run_does_not_need_a_bootstrap_key(
    api_client_with_seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unlike bootstrap_open it does not depend on LABELYARD_BOOTSTRAP_ADMIN_KEY."""
    monkeypatch.delenv("LABELYARD_BOOTSTRAP_ADMIN_KEY", raising=False)
    get_settings.cache_clear()
    assert await _first_run(api_client_with_seed) is True


async def test_first_run_tells_an_anonymous_caller_nothing_more(api_client_with_seed) -> None:
    """Without credentials the answer is one boolean: no count of keys, no names, no prefixes,
    and the same body for one admin key as for several."""
    await _insert_admin_key()
    first = (await api_client_with_seed.get("/api/v1/info")).json()
    assert set(first["auth"]) == {"sso_configured", "bootstrap_open", "first_run"}
    async with _factory()() as s:
        names = [k.name for k in (await s.execute(select(ApiKey))).scalars()]
    await _insert_admin_key()
    await _insert_admin_key()
    second = (await api_client_with_seed.get("/api/v1/info")).json()
    assert first == second
    text = str(second)
    assert all(name not in text for name in names)
    assert "lh_pat_" not in text
