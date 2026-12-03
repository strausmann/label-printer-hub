<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0045 — The OpenAPI document is the API contract; `/docs` is Scalar; the UI types are generated

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `backend/app/main.py` (OpenAPI settings), `backend/app/web/api_docs.py` (`/docs`), `backend/scripts/export_openapi.py`, `frontend/src/api/` (`schema.gen.ts`, `client.ts`), `website/openapi/labelyard.json`, the paths `/openapi.json` and `/docs`
- **Supersedes:** 0011
- **Related:** 0051 (what may change inside `/api/v1`), 0047 (one process serves UI, API and docs), 0048 (the React UI consumes the contract), 0037 (FastAPI generates the document)

## Decision

1. The OpenAPI 3.1 document the backend generates is the single, authoritative description of the HTTP API. It is served at `/openapi.json`; the version is pinned (`OPENAPI_VERSION = "3.1.0"`), `info.title` is "Labelyard API" and `info.version` is the running release (`HUB_VERSION`).
2. Every operation has a tag, every JSON response a schema, request and response bodies are explicit Pydantic models, and errors use the named component schema `ProblemDetail`. Webhook routes declare the `X-API-Key` header; path segments are lowercase (`[a-z0-9_-]`).
3. `/docs` renders the document with Scalar (`@scalar/api-reference`, MIT, pinned), served by the hub itself: the frontend build copies the standalone bundle into `dist/scalar/`, the hub serves it at `/docs/scalar.js`. No script, font or other resource comes from a CDN.
4. The docs page has its own Content-Security-Policy, not the app's: `'self'` for scripts and connections, inline styles only (Scalar injects style elements), no inline script. Scalar's telemetry, hosted request proxy, hosted agent and MCP promotion stay off. Without the bundle `/docs` answers 503, never a broken page.
5. Swagger UI and ReDoc do not exist; `/redoc` behaves like any other unknown address.
6. The web UI's client types are generated from the document: `pnpm gen:api` exports it with `backend/scripts/export_openapi.py` and writes `frontend/src/api/schema.gen.ts` with `openapi-typescript` (pinned). CI regenerates and fails when the committed file differs.
7. `frontend/src/api/client.ts` is a thin `fetch` transport that takes its types from the generated file and defines no endpoint shapes of its own. No other hand-written client of the hub's own API is allowed: schema drift must not be possible.
8. The document is not committed as `backend/openapi.json`. A copy for the website's API reference is committed as `website/openapi/labelyard.json`, written by `website/scripts/export-openapi.mjs`; the website workflow fails when the committed copy differs. Contract changes show up in a pull request as a diff of the generated types and of this copy.
9. A change that would break an existing client does not ship under `/api/v1`; the rules for what may change are 0051.

## Context

The hub's API is consumed by the web UI, integrations (Spoolman, Grocy and Snipe-IT webhooks), scripts and contributors' tests. They need one machine-readable source of truth for endpoint shapes, status codes and error schemas, with no second description that can drift. FastAPI produces such a document from the Pydantic models and route declarations for free, and the UI is a React app that can generate its types from it. The interactive reference has to work on isolated networks.

## Rejected alternatives

- Hand-written client and an ad-hoc doc page: drift is inevitable and refactors break the UI only at runtime.
- gRPC: too heavy for the API's size, no native browser or curl access.
- Swagger UI and ReDoc: both load their scripts from a CDN, which fails on isolated networks.
- `oapi-codegen` for a Go client: the Go frontend no longer exists (0047).

## Consequences

- A backend model change that alters the document needs a regenerated `schema.gen.ts` and website copy in the same pull request.
- The image carries the Scalar bundle (about 5 MB), which is kept out of the app's offline cache (0048).
- Third parties inspect the contract at `/openapi.json` and `/docs` without reading backend code.

## Enforced by

- `backend/tests/integration/test_healthz.py::TestAppMetadata::test_openapi_endpoint_available` (3.1.0), `::test_openapi_title`, `::test_redoc_is_gone`
- `backend/tests/integration/api/test_api_docs.py`: `test_openapi_info_version_is_the_hub_version`, `test_hub_version_env_reaches_openapi_info_in_a_fresh_process`, `test_docs_page_is_scalar_from_the_hub`, `test_docs_page_has_no_external_urls_and_no_inline_script`, `test_docs_page_disables_third_party_features`, `test_docs_csp_allows_only_the_hub_and_inline_styles`, `test_docs_bundle_is_served_by_the_hub`, `test_docs_without_bundle_is_an_explicit_503_not_a_broken_page`, `test_redoc_is_no_longer_a_docs_page`
- `backend/tests/integration/api/test_spa_serving.py::test_docs_has_its_own_csp_not_the_spa_one`, `::test_redoc_behaves_like_any_unknown_address`
- `backend/tests/api/test_openapi_completeness.py`: `test_every_route_has_tags`, `test_json_responses_have_schemas`, `test_webhooks_require_api_key`, `test_path_segments_are_lowercase`, `test_problem_detail_schema_in_components`
- `frontend/src/build.test.ts` ("ships the Scalar API reference bundle and its licence, kept out of the offline cache")
- CI step "API types are up to date" (`.github/workflows/ci.yml`) and the website workflow step "The committed files are current" (`.github/workflows/website.yml`)
- Not enforced: that `client.ts` defines no endpoint shapes of its own (review).

## Revisit when

The UI stops generating its types from the document, or Scalar needs a looser policy than `'self'` scripts with inline styles.

## References

- Supersedes ADR 0011, which holds the history.
- Issue #171 (Scalar instead of Swagger UI and ReDoc): https://github.com/strausmann/labelyard/issues/171
