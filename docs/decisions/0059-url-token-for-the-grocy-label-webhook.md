<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0059 — A print-scope key in the URL authenticates the Grocy label webhook, and the hub's logs never show it

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D24, D26
- **Applies to:** `POST /api/v1/webhook/grocy/label`, `backend/app/api/dependencies/token_auth.py` (`require_print_token`), `backend/app/observability/redact_query.py`, `backend/app/observability/access_log.py`, the Grocy configuration shown in Settings
- **Supersedes:** 0027
- **Related:** 0019 (header trust), 0049 (API keys and secrets)

## Decision

1. **D24 — the token.** The Grocy label webhook accepts an API key with the effective scope `print` as the value of a literal `token=` parameter of the raw query string; only the value is percent-decoded, a percent-encoded parameter name is not a token. The `X-Label-Hub-Key` header is accepted on the same route and wins over the query. No other route accepts a URL token.
2. **Scope.** A `read` key answers `403 insufficient_scope`; an `admin` key answers `403 token_scope_too_wide` (an admin key must never sit in Grocy's configuration and log). An admin key is refused before it uses a rate-limit slot and before it is marked as used.
3. **Every failure of the token itself** (missing, malformed, longer than 128 characters, unknown, disabled, expired, wrong) answers the same `401 invalid_token` with one fixed message, because Grocy forwards the answer to its user. A token over 128 characters is refused before the key is looked up.
4. **The key's own rate limit applies** (`429` with `Retry-After`).
5. **The hub answers within 1.5 s** (validate, record the job, `202`; the printer work runs afterwards). Content errors of a label answer `202` with a failed job, never an error status, so Grocy has no reason to show the URL for a malformed label.
6. **The token is hidden from the hub's logs.** A filter on `uvicorn.access` and `uvicorn.error`, installed at start, replaces the value of every `token=` parameter with `***` in the record's message and arguments before any handler sees it. It covers a superset of what the reader accepts: every look-alike the reader refuses (any case, `;` as separator, a percent-encoded name) and any value in the shape of a hub key (`lh_pat_…`) anywhere in the line.
7. **D26 — the hub writes its own access line.** One line per request in nginx combined format, on stdout, on the logger `labelyard.access`, which does not propagate (never the application log, the log buffer or stderr); uvicorn's own access line is switched off. `LABELYARD_ACCESS_LOG` turns it off; health and readiness probes are left out unless `LABELYARD_ACCESS_LOG_PROBES` is set.
8. **Its own redaction.** A URL `token` that holds a hub key is written as the key's public prefix followed by `***`; any other `token` value and the value of every parameter whose name looks like a key, token, secret or password becomes `***`; a value in the shape of a hub key anywhere in the request line, the referer or the user agent becomes `lh_pat_***`. No other header value is written.
9. **The access line format is an external interface.** Log tools read it without a parser of their own (CrowdSec `crowdsecurity/nginx-logs`); a change of the format or of what it redacts is a breaking change.
10. **The Settings page** that shows the ready-to-copy Grocy configuration warns that the key should have the print scope, be restricted to the label printer, and that Grocy logs and shows the address with the key.

## Context

Grocy calls one fixed URL from its config with a 2 s timeout and sends no headers of its own: the only place a credential can travel is the URL. Everywhere else the hub takes a key in a header. A URL is less private: Grocy logs every webhook URL and body, shows the URL to the user who pressed "print" when the hub errors or is slow, uvicorn writes the full request line, and a reverse proxy usually logs it too.

## Rejected alternatives

- A separate shared webhook secret: global, no scope, printer restriction, expiry or per-key audit; rotation breaks every caller.
- Any key scope in the URL: an admin key pasted into Grocy would leak full control to everyone who reads Grocy's log.
- A signed request (HMAC): Grocy cannot sign; a proxy in between defeats the built-in integration.

## Consequences

- The token lives in Grocy's `config.php` and log, and Grocy shows it to its user on an error; the exposure is kept low by print-scope only, the 1.5 s answer and `202` for content errors.
- A reverse proxy's access log is outside the hub: the operator redacts there or accepts the token in that log.
- The debug line for an unknown key prefix logs the first 16 characters of a presented key; for `lh_` keys that is the stored, displayed prefix and not secret.
- The route auth guardrail recognises `require_print_token` as an auth dependency.

## Enforced by

- `backend/tests/unit/api/test_token_auth.py::test_admin_key_is_403_token_scope_too_wide`, `::test_bad_token_is_one_401`, `::test_header_wins_over_query`, `::test_encoded_parameter_name_is_not_a_token`, `::test_refused_admin_key_uses_no_rate_limit_slot`
- `backend/tests/unit/observability/test_redact_query.py::test_token_look_alikes_are_redacted`, `::test_key_shaped_value_is_redacted_anywhere`
- `backend/tests/unit/observability/test_access_log.py::test_line_is_nginx_combined`, `::test_grocy_url_token_shows_only_the_key_prefix`, `::test_key_shaped_value_is_masked_anywhere`, `::test_probes_are_left_out_by_default`
- `backend/tests/integration/test_grocy_label_webhook.py::test_slow_preflight_does_not_delay_the_response`, `::test_invalid_grocycode_is_202_with_failed_job`
- Not enforced: the Settings warning (rule 10).

## Revisit when

Grocy can send a header or sign requests, or CrowdSec no longer reads the access line.

## References

- Supersedes ADR 0027, which holds the history.
- Issues: #281, #366; spec `docs/superpowers/specs/2026-11-14-milestone-1-7-0-design.md` section 6
