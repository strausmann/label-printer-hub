<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0051 — Every API route lives under `/api/v1`, and `/api/v1` only grows

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D31
- **Applies to:** every route of the backend (`backend/tests/integration/api/test_route_versioning.py` holds the allow-list), `backend/app/api/pagination.py`, `GET /api/v1/sheets`, `frontend/src/api/client.ts` (`fetchAllPages`), upgrade notes under `website/src/content/docs/admin/upgrades/`
- **Supersedes:** 0021
- **Related:** 0045 (the contract), 0047 (the app shell and its catch-all), 0060 (catalog routes), 0033 (QR payloads), 0034 (the way back)

## Decision

1. We serve every API route under `/api/v1/`, except the fixed list below. The route guard test is the enforcement.
2. The unversioned list is exactly `ALLOWED_UNVERSIONED` of the guard test: `/healthz` and `/readiness` (probes), `/openapi.json` (the contract), `/docs` and `/docs/scalar.js` (the interactive documentation), `/loc/{entity_id}`, `/asset/{entity_id}`, `/spool/{entity_id}` and `/product/{entity_id}` (scan targets printed into QR codes, valid for labels already stuck on things) and `/{full_path:path}` (the app shell's catch-all, present only when a built UI exists).
3. A route that moves under `/api/v1` leaves no alias, redirect or duplicate behind. A client on the old path gets a plain 404, or the app shell for a browser path.
4. A new route outside `/api/v1` fails the guard until it is moved or added to the list in a reviewed change. The guard also fails for a list entry that is no route, so the list cannot rot, and it walks the real route table including included routers. The end-to-end control routes of browser tests live in a separate ASGI wrapper that does not exist in production.
5. **Within `/api/v1` responses only grow (D31).** No response field is removed or renamed. A new field is additive and has a default. Where a field's meaning would change, a new field is added, the old one keeps its meaning and its description points to the new one.
6. **A bounded list keeps its body.** It stays a plain JSON array and names the next page in `Link: <…>; rel="next"` (RFC 8288), a relative reference that keeps the other query parameters; `limit` and `offset` are query parameters (`backend/app/api/pagination.py`). `GET /api/v1/sheets` is bounded: at most 500 rows per request, which is both the default and the largest `limit`, with order and every filter applied in SQL before the page is cut. The bound is a default, not an opt-in, because it protects the hub for every caller; 500 lies above the default per-type cap of active sheets (200), so an ordinary installation never sees a second page.
7. Three changes break no client that follows the OpenAPI document (0045) and are allowed in a minor release, each with an upgrade note in English and German: a **loosening** (accepts what was refused, or bounds an answer), a **tolerated change** (a part of a request is ignored in favour of the server's own value) and a **tightening** (refuses a value the document never allowed or that is unsafe). A tightening is released as a `fix`.
8. **Nothing that breaks a client following the document ever ships under `/api/v1`**, in no minor and in no major release: a removed or renamed response field, a changed body shape, a changed meaning of an existing field, a value the document allowed that is now refused. Such a change is a new route or `/api/v2`, beside `/api/v1`.
9. The generated client types and the OpenAPI document describe the `Link` header of a bounded list; the web UI follows `Link` where it needs every row (`fetchAllPages`).

## Context

Until 1.4 the API grew without a prefix: some routes under `/api/v1`, others under `/api` or at the root. Clients could not tell what was contract, there was no room for a `v2`, and the app shell's catch-all had no short list of paths it must never swallow. Once the contract sits under one prefix, the question remains how a route may change while it stays at `v1`: the sheet list had to be bounded (20,000 sheets were reported) and several requests had to be tightened.

## Rejected alternatives

- Keep the old paths as aliases: two contracts per route, aliases that never get removed, and no test could say "this is the whole surface".
- Leave the layout mixed and document it: every new route reopens the question.
- Bound the list by changing its body to an envelope: breaks every client that reads the array.
- Bound the list only on opt-in: the hub stays exposed for every caller that does not opt in.
- Allow a break under `/api/v1` in a major release: clients pinned to `/api/v1` would break on an upgrade they cannot see in the path.

## Consequences

- QR links on printed labels keep working: the scan targets are on the list.
- A future `v2` can live beside `v1` without moving anything.
- The old paths are gone for good: clients on them had to change once.
- A change that is not a growth, a loosening, a tolerated change or a tightening needs a new route or `/api/v2`, not a quiet edit and not a major release.

## Enforced by

- `backend/tests/integration/api/test_route_versioning.py`: `test_every_api_route_is_versioned`, `test_allow_list_has_no_dead_entries`, `test_route_walk_is_not_vacuous`, `test_walk_helper_beats_the_naive_walk`, `test_spa_owns_former_legacy_job_path`
- `backend/tests/unit/test_e2e_control_not_in_production.py`
- `backend/tests/unit/api/test_pagination.py`: `test_last_page_has_no_link`, `test_next_page_keeps_other_parameters_and_moves_the_offset`
- `backend/tests/integration/api/test_sheets_pagination.py`: `test_list_returns_at_most_500_and_a_next_link`, `test_limit_is_bounded`
- Not enforced: "responses only grow" (rule 5) and the upgrade note for a loosening, tolerated change or tightening (rule 7); both are checked in review.

## Revisit when

A change that cannot be a growth, loosening, tolerated change or tightening is needed, which is the day `/api/v2` starts.

## References

- Supersedes ADR 0021, which holds the history.
- #226 (routes under `/api/v1`), #204 (sheet list bound): https://github.com/strausmann/labelyard/issues/204
- Design spec 1.8.0, section 3.2 (compatibility rules)
