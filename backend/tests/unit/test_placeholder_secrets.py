# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A placeholder from ``examples/.env.example`` is never accepted as a secret.

In 1.8.0-rc.1 ``cp .env.example .env`` set ``LABELYARD_WEBHOOK_API_KEY`` to a 43-character
placeholder. It passed the length check, so the webhooks were open with a key published in the
repository. The same file set ``LABELYARD_SSO_TRUST_TOKEN=CHANGE_ME``: with it anyone who sends
that header is trusted as the proxy. Both are now refused when the hub starts, and the web UI
refuses a placeholder webhook key.
"""

from __future__ import annotations

import pytest
from app.config import Settings, get_settings, is_placeholder_secret
from app.security.secret_box import SecretBox
from app.settings_store import InvalidSettingValueError, SettingsStore

pytestmark = pytest.mark.repo_guard

ENV_EXAMPLE_WEBHOOK = "CHANGE_ME_GENERATE_WITH_OPENSSL_RAND_HEX_32"
REAL_KEY = "0123456789abcdef0123456789abcdef"


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize(
    "value",
    [ENV_EXAMPLE_WEBHOOK, "CHANGE_ME", "change_me_please_0123456789abcdefghij", " CHANGE_ME "],
)
def test_placeholders_are_recognised(value: str) -> None:
    assert is_placeholder_secret(value)


@pytest.mark.parametrize("value", ["", REAL_KEY, "a-key-that-mentions-change_me-inside-1234"])
def test_real_values_are_not_placeholders(value: str) -> None:
    assert not is_placeholder_secret(value)


def test_env_example_webhook_key_refused_at_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_WEBHOOK_API_KEY", ENV_EXAMPLE_WEBHOOK)
    with pytest.raises(ValueError, match=r"placeholder.*openssl rand -hex 32"):
        Settings(_env_file=None)


def test_env_example_sso_trust_token_refused_at_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_SSO_TRUST_TOKEN", "CHANGE_ME")
    with pytest.raises(ValueError, match=r"LABELYARD_SSO_TRUST_TOKEN.*placeholder"):
        Settings(_env_file=None)


def test_placeholder_bootstrap_key_refused_at_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_BOOTSTRAP_ADMIN_KEY", "CHANGE_ME_" + "x" * 32)
    with pytest.raises(ValueError, match="placeholder"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "env",
    [
        {"LABELYARD_WEBHOOK_API_KEY": ENV_EXAMPLE_WEBHOOK},
        {"LABELYARD_SSO_TRUST_TOKEN": "CHANGE_ME"},
    ],
)
def test_startup_names_the_placeholder_without_echoing_it(env: dict[str, str], tmp_path) -> None:
    """The real start: exit 78 with the friendly message, the value never printed."""
    from tests.unit.test_startup_error import _run_import

    result = _run_import(env, tmp_path)
    assert result.returncode == 78, result.stderr
    (name, value) = next(iter(env.items()))
    assert name in result.stderr
    assert "placeholder from .env.example" in result.stderr
    assert value not in result.stderr
    assert "Traceback" not in result.stderr


def test_real_secrets_still_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LABELYARD_WEBHOOK_API_KEY", REAL_KEY)
    monkeypatch.setenv("LABELYARD_SSO_TRUST_TOKEN", REAL_KEY)
    settings = Settings(_env_file=None)
    assert settings.webhook_api_key.get_secret_value() == REAL_KEY
    assert settings.sso_trust_token == REAL_KEY


async def test_ui_refuses_a_placeholder_webhook_key(async_session_factory) -> None:
    store = SettingsStore(SecretBox(b"test-secret-key-0123456789abcdef"))
    async with async_session_factory() as s:
        with pytest.raises(InvalidSettingValueError) as caught:
            await store.set_many(s, {"access.webhook_api_key": ENV_EXAMPLE_WEBHOOK})
    assert "placeholder" in str(caught.value)
    assert ENV_EXAMPLE_WEBHOOK not in str(caught.value)


def test_env_example_ships_no_active_placeholder_secret() -> None:
    """Copying ``examples/.env.example`` must not switch a secret-protected path on."""
    from pathlib import Path

    text = (Path(__file__).resolve().parents[3] / "examples" / ".env.example").read_text()
    for name in ("LABELYARD_WEBHOOK_API_KEY", "LABELYARD_SSO_TRUST_TOKEN"):
        active = [line for line in text.splitlines() if line.startswith(f"{name}=")]
        assert all(line.split("=", 1)[1].strip() == "" for line in active), name
        assert not any(is_placeholder_secret(line.split("=", 1)[1]) for line in active), name
