# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Runtime configuration via Pydantic Settings.

All settings are read from environment variables prefixed with ``LABELYARD_``
(e.g. ``LABELYARD_DATABASE_URL``). The former ``PRINTER_HUB_`` prefix is still read as a
deprecated fallback (see :mod:`app.config_legacy`). A ``.env`` file in the working directory
is loaded automatically when present. The prefix decides first, the source second::

    LABELYARD_ env -> LABELYARD_ .env -> PRINTER_HUB_ env -> PRINTER_HUB_ .env

So a ``LABELYARD_`` value always wins, even one from ``.env`` over a ``PRINTER_HUB_``
process variable; within one prefix the process environment beats ``.env``.

Printers are managed in the database (UI/API); there is no printer configuration
file and no printer-specific setting here.

``extra="forbid"`` rejects unknown CONSTRUCTOR KWARGS at instantiation time —
NOT unknown environment variables. pydantic-settings silently ignores unknown
process environment variables, so leftovers of removed settings are dropped on
startup. Operators should rely on the changelog (or ``Settings(...)``-based init
in tests) to detect leftover config. Unknown keys in a ``.env`` file are different:
a key that matches no field is rejected at startup, whatever its prefix.

Usage::

    from app.config import get_settings

    settings = get_settings()
    print(settings.server_port)

:func:`get_settings` is cached with :func:`functools.lru_cache` so that
settings are only parsed once per process. Tests that instantiate
:class:`Settings` directly bypass the cache and get a fresh read each time —
this is intentional and safe. To keep tests hermetic and independent of any
local ``.env`` file, pass ``_env_file=None`` when constructing
:class:`Settings` in test code.
"""

from __future__ import annotations

import base64
import binascii
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from app.config_legacy import (
    ENV_PREFIX,
    LegacyPrefixDotEnvSource,
    LegacyPrefixEnvSource,
    PrefixFilteredDotEnvSource,
)
from app.render_limits import (
    DEFAULT_MAX_CONCURRENT_RENDERS,
    MAX_CONCURRENT_RENDERS_LIMIT,
    MIN_CONCURRENT_RENDERS,
)
from app.services.errors import DEFAULT_LOOKUP_BATCH_DEADLINE_S

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


MAX_HELD_RUNS_PER_PRINTER = 5
"""#277: held tape runs (stopped, or waiting for a confirmation) one printer keeps; a sixth
discards the oldest. Defined here so the settings can check the queued-run cap against it."""

MAX_HELD_RUNS_PER_KEY_PER_PRINTER = 2
"""Security review 3: held tape runs one API key keeps on one printer (its share of
``MAX_HELD_RUNS_PER_PRINTER``); a third discards that key's oldest. All callers without a key
(browser sessions, SSO) count as one key."""


def is_placeholder_secret(value: str) -> bool:
    """Whether *value* is a placeholder from the examples, never a real secret.

    ``examples/.env.example`` ships ``CHANGE_ME`` values; one of them was long enough to pass the
    length check of the webhook key, so a copied ``.env`` opened the webhooks with a key published
    in the repository. Any value that starts with ``CHANGE_ME`` (any case) is a placeholder.
    """
    return value.strip().upper().startswith("CHANGE_ME")


def _placeholder_message(env_name: str, how: str) -> str:
    """Why a placeholder is refused; never repeats the value."""
    return (
        f"{env_name} still holds the placeholder from .env.example. "
        f"Set a real value ({how}) or leave it empty."
    )


def check_secret_key(text: str) -> bytes:
    """The D5 key rule: base64url text that decodes to exactly 32 bytes (AES-256).

    Returns the raw key. ``Settings`` and ``load_secret_key`` both use it, so a migration
    refuses exactly what the hub refuses. The messages never contain the value.
    """
    text = text.strip()
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("LABELYARD_SECRET_KEY must be base64url text") from exc
    if len(raw) != 32:
        raise ValueError(
            "LABELYARD_SECRET_KEY must decode to exactly 32 bytes "
            "(generate with: python3 -c 'import secrets;print(secrets.token_urlsafe(32))')"
        )
    return raw


def _settings_sources(
    settings_cls: type[BaseSettings],
    init_settings: PydanticBaseSettingsSource,
    env_settings: PydanticBaseSettingsSource,
    dotenv_settings: PydanticBaseSettingsSource,
    file_secret_settings: PydanticBaseSettingsSource,
) -> tuple[PydanticBaseSettingsSource, ...]:
    """Order: init, LABELYARD_ env/.env, PRINTER_HUB_ env/.env, secrets.

    The two ``.env`` readers are rebuilt with the same file settings as the default one
    (so ``Settings(_env_file=...)`` keeps working) but filter the other prefix's keys.
    """
    assert isinstance(dotenv_settings, DotEnvSettingsSource)
    env_file = dotenv_settings.env_file
    encoding = dotenv_settings.env_file_encoding
    return (
        init_settings,
        env_settings,
        PrefixFilteredDotEnvSource(settings_cls, env_file=env_file, env_file_encoding=encoding),
        LegacyPrefixEnvSource(settings_cls),
        LegacyPrefixDotEnvSource(settings_cls, env_file=env_file, env_file_encoding=encoding),
        file_secret_settings,
    )


class Settings(BaseSettings):
    """Application-wide runtime configuration.

    Every field maps to an environment variable with the ``LABELYARD_``
    prefix.  See ``.env.example`` in the ``backend/`` directory for the full
    list of supported variables and their defaults.
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        # An empty value (``${X:-}`` in a compose file) counts as not set for BOTH prefixes,
        # so an empty LABELYARD_X never hides a PRINTER_HUB_X that is set.
        env_ignore_empty=True,
        env_file=".env",
        extra="forbid",
    )

    # Database
    database_url: str = "sqlite+aiosqlite:////data/printer-hub.db"

    # D5: key for secrets stored in the database (base64url of exactly 32 bytes).
    secret_key: SecretStr

    # Public base URL of the hub (used for links and cookie scope).
    public_url: AnyHttpUrl

    # D7: one-time bootstrap key; empty disables bootstrap, otherwise >= 32 chars.
    bootstrap_admin_key: SecretStr = SecretStr("")

    # D1: directory with the built web UI served by this process.
    web_dist_dir: Path = Path("/opt/app/web")

    # Paperless integration (optional)
    paperless_url: str = ""
    paperless_token: SecretStr = SecretStr("")
    paperless_timeout: float = 5.0

    # Webhook authentication
    webhook_api_key: SecretStr = SecretStr("")

    webhook_limit_per_minute: int = Field(default=120, gt=0)
    """Webhook calls per minute and webhook key, Spoolman and Grocy together (default 120).
    Neither app retries a refused call, so a bulk event must fit; over the limit the webhook
    answers 429 with ``Retry-After``."""

    # Snipe-IT integration (optional)
    snipeit_url: str = ""
    snipeit_web_url: str = ""
    snipeit_api_key: SecretStr = SecretStr("")
    snipeit_timeout: float = 5.0

    # Grocy integration (optional)
    grocy_url: str = ""
    grocy_web_url: str = ""
    grocy_api_key: SecretStr = SecretStr("")
    grocy_timeout: float = 5.0

    # Spoolman integration (no API key needed)
    spoolman_url: str = ""
    spoolman_web_url: str = ""
    spoolman_timeout: float = 5.0
    spoolman_label_title_source: Literal["material", "name"] = "material"
    """Which of the filament's ``material`` (default) or ``name`` the ``title`` field of the spool
    label data carries (#346): the black bar of the Swatch label (the colour line under it shows
    the other one). The Classic and Tower labels do not follow it: they always show the filament
    name on line 2 and the material on line 3."""

    lookup_batch_deadline_s: float = Field(
        default=DEFAULT_LOOKUP_BATCH_DEADLINE_S, gt=0, le=300, allow_inf_nan=False
    )
    """Seconds the integration lookups of one batch print, sheet print or render check may take
    together (#405); an item not looked up by then fails with ``lookup-timeout``. At most 300
    (the settings store's bound for numbers); ``inf`` and ``nan`` are refused."""

    # Server
    server_port: int = 8000
    log_level: LogLevel = "INFO"
    """Python-Loglevel — auf die fünf dokumentierten Werte beschränkt
    (Issue #46). Ungültige Werte (Tippfehler, lowercase) erzeugen einen
    ValidationError beim Startup statt lautlos defaulten."""

    access_log: bool = True
    """#366: one line per HTTP request on stdout in nginx combined format (for CrowdSec and
    other log tools). Off: no access log at all, uvicorn's lines stay off too."""

    access_log_probes: bool = False
    """#366: also log successful ``/healthz`` and ``/readiness`` calls (2xx or 503; left out by
    default). A refused key on ``/readiness`` is logged either way."""

    sign_in_limit_per_minute: int = Field(default=10, gt=0)
    """Browser sign-in attempts per minute and client address (default 10). Keep the default
    in production; the browser-test harness raises it because every test signs in from one
    address. Behind a proxy all clients share the proxy's address."""

    # SSE EventBus — configurable resource limits
    sse_queue_size: int = Field(default=32, gt=0)
    """Per-subscriber asyncio.Queue depth. Drop-oldest when full.
    Must be > 0; asyncio.Queue(maxsize=0) is unbounded."""

    sse_idle_timeout_s: float = Field(default=300.0, gt=0)
    """Seconds of inactivity before the server closes an SSE connection.
    Must be > 0."""

    sse_max_subscribers: int = Field(default=100, gt=0)
    """Max concurrent SSE subscribers per printer. Returns 429 when exceeded.
    Must be > 0."""

    sse_heartbeat_s: float = Field(default=30.0, gt=0)
    """Interval between SSE keepalive comment frames when no events flow.
    Must be > 0; heartbeat_s=0 creates a tight busy-loop."""

    sse_probe_interval_s: float = Field(default=30.0, gt=0)
    """SNMP probe interval for StatusProbeProducer (seconds). Must be > 0."""

    # 263-76: tape runs (batches) a printer and an API key may have in the queue at once. A run
    # counts from the request until it is over; a held run (waiting for ``/continue`` or a
    # reprint) counts against its key only. Over a cap the batch answers 429
    # ``too-many-queued-runs``.
    max_queued_runs_per_printer: int = Field(default=5, gt=0)
    max_queued_runs_per_key: int = Field(default=20, gt=0)

    render_max_concurrent: int = Field(
        default=DEFAULT_MAX_CONCURRENT_RENDERS,
        ge=MIN_CONCURRENT_RENDERS,
        le=MAX_CONCURRENT_RENDERS_LIMIT,
    )
    """#405: page renders at once, process-wide (sheet previews, calibration pages, page jobs), 2
    to 16. Every owner keeps all slots but one; with the default 2 every caller without a key
    shares one slot, from 3 two signed-in users render side by side."""

    render_timeout_s: float = Field(default=60.0, gt=0, le=600, allow_inf_nan=False)
    """#293: seconds one page may take to draw (sheet preview page, page job). Past it the
    preview answers 504 ``render-timeout`` and the page job fails ``render_timeout``. The
    thread cannot be stopped: it keeps its render slot until it ends and counts as stuck
    (readiness check ``render_slots``). At most 600; ``inf`` and ``nan`` are refused."""

    @model_validator(mode="after")
    def _queued_runs_cover_held_runs(self) -> Settings:
        """The printer's queued-run cap must not be below the runs it may hold (#277)."""
        if self.max_queued_runs_per_printer < MAX_HELD_RUNS_PER_PRINTER:
            raise ValueError(
                "LABELYARD_MAX_QUEUED_RUNS_PER_PRINTER must be at least "
                f"{MAX_HELD_RUNS_PER_PRINTER} (the held runs a printer keeps), "
                f"got {self.max_queued_runs_per_printer}"
            )
        return self

    # D10: proxy headers are trusted only with the SSO trust token. The two legacy
    # paths below are opt-in (default off) and never mint a browser session.
    # Legacy ``X-Pangolin-User`` header without a trust token.
    trust_legacy_pangolin_user: bool = False
    # Pangolin ``Authorization: Basic`` bypass (claude-automation credential).
    trust_pangolin_basic_bypass: bool = False
    # When True, the Basic bypass (if trusted at all) is limited to ``read`` scope.
    pangolin_bypass_scope_downgrade: bool = False

    # Pangolin-SSO Standard-Header-Konfiguration (analog Hangar).
    # Pangolin setzt nach erfolgreicher SSO-Authentifizierung folgende Headers:
    #   Remote-User  — Benutzername / E-Mail-Adresse
    #   X-Pangolin-Token — statischer Trust-Token, der in der Pangolin-Resource
    #                      konfiguriert wird (Resource → Header-Injection)
    # Das Backend vertraut den Remote-* Headers NUR wenn der Trust-Token
    # übereinstimmt. Ein leeres sso_trust_token deaktiviert diesen Pfad.
    sso_user_header: str = "Remote-User"
    sso_trust_header: str = "X-Pangolin-Token"
    sso_trust_token: str = ""  # leer = SSO via Remote-User deaktiviert

    # Phase 2: Job-Retention für CleanupTask
    job_retention_days: int = Field(
        default=30,
        ge=1,
        description=(
            "Terminal Jobs (DONE/FAILED/FAILED_RESTART/CANCELLED) werden nach diesem Zeitraum "
            "vom CleanupTask gelöscht"
        ),
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Order: init, LABELYARD_ env/.env, PRINTER_HUB_ env/.env, secrets (see below)."""
        return _settings_sources(
            settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
        )

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, v: SecretStr) -> SecretStr:
        """Require base64url text that decodes to exactly 32 bytes (AES-256)."""
        text = v.get_secret_value().strip()
        check_secret_key(text)
        return SecretStr(text)

    @field_validator("bootstrap_admin_key")
    @classmethod
    def validate_bootstrap_key(cls, v: SecretStr) -> SecretStr:
        """Empty disables bootstrap; otherwise at least 32 non-whitespace characters."""
        value = v.get_secret_value().strip()
        if is_placeholder_secret(value):
            raise ValueError(
                _placeholder_message("LABELYARD_BOOTSTRAP_ADMIN_KEY", "openssl rand -hex 32")
            )
        if value and len(value) < 32:
            raise ValueError("bootstrap_admin_key must be empty or at least 32 characters")
        return SecretStr(value)

    @field_validator("webhook_api_key")
    @classmethod
    def validate_api_key_length(cls, v: SecretStr) -> SecretStr:
        """Reject keys whose effective length (after stripping whitespace) is < 32.

        An empty string is accepted so that the hub can start without
        webhook authentication configured (the webhook endpoint will
        refuse all requests at runtime, but startup succeeds).

        Issue #46: whitespace-only keys (e.g. accidentally pasted as
        ``\"                                \"``) sind faktisch leere Keys —
        sie schützen nichts und sollten beim Startup fehlschlagen statt
        eine trügerische Sicherheit zu suggerieren.

        Gemini-Review (#116): die alte Implementierung verglich `len(secret) < 32`
        gegen die **Rohlänge**. Das liess ``" " * 31 + "a"`` durch — 32 Zeichen
        formal, aber effektiv 1 Zeichen Auth-Material. Wir messen die Stripped-
        Länge und geben den getrimmten Wert als neuen SecretStr zurück, damit
        spätere Vergleiche konsistent gegen den effektiven Key laufen.
        """
        secret = v.get_secret_value()
        if not secret:
            return v
        stripped = secret.strip()
        if is_placeholder_secret(stripped):
            raise ValueError(
                _placeholder_message("LABELYARD_WEBHOOK_API_KEY", "openssl rand -hex 32")
            )
        if len(stripped) < 32:
            raise ValueError(
                "LABELYARD_WEBHOOK_API_KEY must be at least 32 non-whitespace characters"
            )
        return SecretStr(stripped)

    @field_validator("sso_trust_token")
    @classmethod
    def refuse_placeholder_trust_token(cls, v: str) -> str:
        """A published placeholder would let anyone who sends the trust header pass as the proxy."""
        if is_placeholder_secret(v):
            raise ValueError(
                _placeholder_message("LABELYARD_SSO_TRUST_TOKEN", "openssl rand -hex 32")
            )
        return v


@lru_cache
def get_settings() -> Settings:
    """Return the application settings, cached for the process lifetime.

    Call ``get_settings.cache_clear()`` in tests that need a fresh read after
    mutating environment variables.
    """
    return Settings()  # type: ignore[call-arg]  # required fields come from the environment


class _SecretKeySettings(BaseSettings):
    """Only ``secret_key``, from the same sources as ``Settings`` (``load_secret_key``).

    ``extra="ignore"``: the other ``LABELYARD_`` keys of a ``.env`` belong to ``Settings``.
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, env_ignore_empty=True, env_file=".env", extra="ignore"
    )

    secret_key: SecretStr | None = None

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return _settings_sources(
            settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
        )


def load_secret_key() -> bytes:
    """The raw D5 key (``LABELYARD_SECRET_KEY``) without building the full ``Settings``.

    For the data migrations (#412): an unrelated missing setting (``LABELYARD_PUBLIC_URL``) must
    not stop them, and no ``get_settings()`` cache is involved. Same env prefix, legacy prefix
    and ``.env`` sources as ``Settings``; the same rule (``check_secret_key``). Raises
    ``ValueError`` when the key is missing or malformed, never with the value in the message.
    """
    value = _SecretKeySettings().secret_key
    if value is None or not value.get_secret_value().strip():
        raise ValueError("LABELYARD_SECRET_KEY is not set")
    return check_secret_key(value.get_secret_value())
