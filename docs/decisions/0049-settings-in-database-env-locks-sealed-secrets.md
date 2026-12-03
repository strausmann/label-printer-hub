<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0049 — Settings live in the database; the environment locks fields; secrets are sealed and write-only

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D4, D5, D6, D7, D25, D36, D41
- **Applies to:** `backend/app/settings_store/` (store, registry), `backend/app/security/secret_box.py`, `backend/app/config.py` (settings, placeholder check), `backend/app/services/snmp_secret.py` and `printer_admin_service.py`, `backend/app/auth/sessions.py`, `backend/app/api/routes/auth_session.py`, `backend/app/api/routes/info.py` (`auth.first_run`), `backend/app/cli.py`, migration `20261121e2`, settings and printer forms in the UI
- **Supersedes:** 0017
- **Related:** 0047 (single process), 0019 (proxy header trust), 0058 (environment prefix), 0034 (the way back for migrations), 0056 (`wiring_reason`, D29)

## Decision

1. Runtime settings live in the database and are edited through the settings API and the UI. The environment prefix is `LABELYARD_`; the old `PRINTER_HUB_` names are read as a fallback (0058).
2. **Environment wins and locks (D4).** A non-empty environment value overrides the stored one and the field is reported locked, shown read-only with the reason. An empty value does not lock. `LABELYARD_PUBLIC_URL` is always locked.
3. **Secrets are sealed and write-only (D5).** A secret is stored with AES-256-GCM under `LABELYARD_SECRET_KEY` (base64url, exactly 32 bytes; the hub refuses to start otherwise), with associated data naming its record, so a token cannot be moved to another key. No API returns a secret; the UI can only set or clear it. A secret is bound to the normalised URL effective when it was saved: when the URL changes it must be entered again, and it is sent only to that URL. A secret with no effective URL is refused (`url_required_for_secret`). An environment secret is used only with an environment URL; otherwise the integration counts as unconfigured and says why.
4. **Printers are managed in the UI (D6).** There is no `printers.yaml`.
5. **Bootstrap key and recovery (D7).** No migration seeds an admin key and the hub never generates or prints a bootstrap key. `LABELYARD_BOOTSTRAP_ADMIN_KEY` (empty disables it, else at least 32 characters) signs in only while no enabled, unexpired admin key exists; its session may only create an unrestricted admin key that is not already expired. Once an admin key exists the bootstrap key is refused (`bootstrap_disabled`). If all admin access is lost, `labelyard admin create-key` (alias `printer-hub`) run inside the container creates a key.
6. **Placeholders never start the hub.** A value that starts with `CHANGE_ME` (any case, after trimming) for `LABELYARD_WEBHOOK_API_KEY`, `LABELYARD_SSO_TRUST_TOKEN` or `LABELYARD_BOOTSTRAP_ADMIN_KEY` is refused at start: exit 78, the message names the variable and never the value. The UI refuses a placeholder webhook key, and `examples/.env.example` ships no active placeholder.
7. **SNMP community of a tape printer (D25, D36).** It is a D5 secret: responses show `connection.snmp.community_set` only; it is bound to its SNMP host and port (a changed target without a new community is `422 snmp_community_required`); it is stored sealed as `connection.snmp.community_sealed` (a `SecretBox` token, `v1.<nonce>.<ciphertext>`) with the printer id as associated data, so a token copied to another printer does not open. Every value is sealed, the empty string and the default `public` included; no stored community (`null`, or no key) is read as `public`. A token that does not open counts as set in responses. `community_sealed` never leaves the hub and the audit trail redacts it. The runtime keeps only a SHA-256 digest of the wiring key, never the key.
8. **No plaintext fallback.** Every reader opens the token through `snmp_secret`. A token that does not open, or a row that still holds a plaintext community, leaves the printer not wired with `wiring_reason = "secret_undecryptable"` (D29); the log names the printer slug and the error class only. The way out never needs the old key: a save with a new community seals it fresh, a save that keeps the community while the token does not open is `422 snmp_community_required`, and a save with the same value keeps the stored token byte for byte.
9. **The migration is symmetric.** Revision `20261121e2` seals every stored community in place; its downgrade writes the plaintext back byte for byte. It reads only the secret key (`load_secret_key()`, the same rule as `Settings`), and both directions check every token first and change nothing when the key is missing, malformed or does not open a token already present.
10. **First-run disclosure (D41).** `GET /api/v1/info` answers `auth.first_run` to an anonymous caller: exactly one boolean, true while no enabled, unexpired admin key exists. No names, counts or prefixes. This is an accepted disclosure: it grants nothing, since acting on it needs shell access to the container.

## Context

Before the web UI redesign the hub was configured only through environment variables and a file. Operators need to change integrations and printers in the UI, yet deployments that pin values in compose must not be overridden silently, secrets must not sit in the database in plain text, and a fresh install needs a way in without a well-known default key. Example files that ship placeholder values must never be able to open a secret-protected path.

## Rejected alternatives

- Environment only: no in-app configuration, every change is a redeploy.
- UI overrides the environment: silently defeats operators who pin configuration in compose.
- Seeding a default admin key: a known credential on every fresh install.
- Keeping the SNMP community in plain text: a copy or backup of the database would hold every community string.

## Consequences

- Losing `LABELYARD_SECRET_KEY` makes stored secrets unreadable; they must be entered again, and every tape printer shows "Not wired" until its community is. Rotating the master key is not part of this decision.
- A copied `.env.example` can no longer start a hub with a published key.
- The sign-in page can tell a fresh hub from a used one, and so can anyone who asks `/api/v1/info`.

## Enforced by

- `backend/tests/unit/settings_store/test_store.py`: `test_locked_when_env_set`, `test_empty_env_value_does_not_lock`, `test_public_url_is_always_locked`, `test_secret_stored_encrypted_and_never_described`, `test_secret_cannot_be_moved_to_another_key`, `test_changing_url_requires_secret`, `test_secret_without_url_rejected`, `test_env_secret_with_ui_url_is_never_sent`, `test_env_secret_with_env_url_is_usable`
- `backend/tests/integration/api/test_auth_session.py`: `test_bootstrap_only_until_admin_key_exists`, `test_bootstrap_session_can_only_create_an_unrestricted_admin_key`, `test_bootstrap_admin_key_with_future_expiry_is_allowed_and_closes_bootstrap`; `backend/tests/unit/test_cli.py::test_cli_create_key_prints_once_and_key_works`
- `backend/tests/unit/test_placeholder_secrets.py`: `test_env_example_webhook_key_refused_at_start`, `test_env_example_sso_trust_token_refused_at_start`, `test_placeholder_bootstrap_key_refused_at_start`, `test_startup_names_the_placeholder_without_echoing_it` (exit 78), `test_ui_refuses_a_placeholder_webhook_key`, `test_env_example_ships_no_active_placeholder_secret`
- `backend/tests/unit/services/test_snmp_secret.py` (`test_token_of_another_printer_does_not_open`, `test_plaintext_community_row_is_refused_not_used`, `test_unchanged_save_keeps_the_token`, `test_new_value_with_an_unopenable_token_is_sealed_fresh`, `test_keep_with_an_unopenable_token_is_422`, `test_snmp_view_never_shows_the_token`), `backend/tests/integration/api/test_admin_printers_snmp.py`, `backend/tests/unit/services/test_printer_runtime_wiring.py`
- `backend/tests/integration/test_migration_20261121e2.py`: `test_e2_upgrade_seals_every_community_on_a_populated_db`, `test_e2_upgrade_without_key_changes_nothing`, `test_e2_downgrade_restores_rows_byte_for_byte`
- `backend/tests/integration/api/test_info.py`: `test_first_run_is_true_until_an_enabled_admin_key_exists`, `test_first_run_does_not_need_a_bootstrap_key`, `test_first_run_tells_an_anonymous_caller_nothing_more`
- Not enforced: that no `printers.yaml` reader returns (rule 4), that the hub never prints a bootstrap key (rule 5), and that the runtime keeps only the wiring-key digest (rule 7).

## Revisit when

The master key must be rotated without re-entering secrets, or `auth.first_run` is shown to disclose more than the existence of an admin key.

## References

- Supersedes ADR 0017, which holds the history.
- #296 and #412 (sealed SNMP community): https://github.com/strausmann/labelyard/issues/412 · #475 (placeholders, `first_run`): https://github.com/strausmann/labelyard/issues/475
- Spec: `docs/superpowers/specs/2026-11-03-web-ui-redesign-design.md` (sections 8 and 10)
