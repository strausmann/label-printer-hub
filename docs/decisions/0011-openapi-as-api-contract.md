<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0011 — OpenAPI as the canonical API contract

- **Status:** Superseded by 0045
- **Amended:** 2026-11-21 — the client types are generated with `openapi-typescript` for the React UI, not with `oapi-codegen` for a Go frontend, see "Amendment — 2026-11-21"
- **Date:** 2026-05-10
- **Deciders:** maintainer

## Context

The two-container architecture (ADR 0001) means the Go frontend talks to the Python backend over HTTP/JSON. The contract between them must be:

1. **Authoritative** — there is one machine-readable source of truth for endpoint shapes, request/response types, status codes, and error schemas
2. **Type-safe in Go** — the frontend shouldn't hand-write fragile struct definitions that drift from the backend
3. **Discoverable** — third-party integrations (Spoolman/Grocy webhook payloads, future plugins, contributors writing tests) need to inspect the API without reading FastAPI source code
4. **Browseable** — humans need an interactive UI to try requests during development and debugging

FastAPI generates an OpenAPI 3.1 specification automatically from Pydantic models, type hints, and route declarations. We can lean on that.

## Decision

OpenAPI 3.1 is the **canonical API contract**. The contract surfaces in three forms, all served by the backend:

| Path | What | Used by |
|---|---|---|
| `/openapi.json` | Raw OpenAPI 3.1 spec, JSON | Tooling (codegen, contract tests, Postman, etc.) |
| `/docs` | Interactive API reference (Scalar since the amendment below; originally Swagger UI) | Developers and integrators |

The Go frontend client is **generated from `/openapi.json` using [`oapi-codegen`](https://github.com/oapi-codegen/oapi-codegen)** at frontend build time. Hand-written backend clients are not allowed — schema drift must not be possible.

**Code generation pipeline:**

```
backend (FastAPI)
   │
   │ generates at runtime
   ▼
backend exposes /openapi.json  ◄──── frontend build fetches/imports this
                                            │
                                            │ oapi-codegen
                                            ▼
                                  frontend/internal/api/client.go
                                  frontend/internal/api/types.go
                                            │
                                            │ used by
                                            ▼
                                  frontend HTTP handlers
```

The `/openapi.json` snapshot is checked into the repo at `backend/openapi.json` and refreshed by a CI step on backend changes (`task openapi:snapshot`). The frontend's `oapi-codegen` step reads this committed snapshot, not a live backend, so frontend builds are reproducible offline.

## Options considered

### Option A — OpenAPI + oapi-codegen + Swagger UI + ReDoc (chosen)
- Pros: deterministic generation; type safety in Go; rich contributor tooling; FastAPI generates the spec for free; ReDoc + Swagger UI cover both browse and try-it use cases
- Cons: requires keeping the snapshot fresh; codegen step in CI

### Option B — Hand-written Go client + ad-hoc API doc page
- Pros: no codegen tooling
- Cons: drift inevitable; refactoring backend models breaks frontend silently until runtime; doc page rots

### Option C — gRPC instead of REST
- Pros: native code generation; strict contract
- Cons: overkill for ~20 endpoints; browser fetch API doesn't speak gRPC natively (would need gRPC-Web proxy); excludes curl/Postman from the toolbox

### Option D — Use a third interactive doc tool (Scalar, Stoplight Elements, RapiDoc) instead of Swagger/ReDoc
- Pros: arguably nicer UX (Scalar, in particular)
- Cons: extra dependency; FastAPI ships Swagger UI + ReDoc out of the box; may revisit later as a separate ADR

We choose Option A. Option D may supersede via a future ADR if the maintainer wants Scalar.

## Consequences

- FastAPI app sets:
  - `openapi_url="/openapi.json"`
  - `docs_url="/docs"` (Swagger UI, default)
  - `redoc_url="/redoc"` (ReDoc, default)
  - `openapi_version="3.1.0"`
- All public endpoints have explicit Pydantic request/response models with field descriptions and examples — these become rich OpenAPI schemas
- Errors use `HTTPException` with consistent `detail` shape; documented as a single `Error` schema
- Backend CI step: `task openapi:snapshot` runs `python -c "from app.main import app; import json; json.dump(app.openapi(), open('openapi.json', 'w'), indent=2)"` and fails if the diff isn't committed (forces contributors to refresh the snapshot)
- Frontend CI step: `oapi-codegen -config oapi-codegen.yaml backend/openapi.json` regenerates `frontend/internal/api/`
- `oapi-codegen.yaml` config:
  ```yaml
  package: api
  generate:
    models: true
    client: true
    strict-server: false
  output: internal/api/api.gen.go
  ```
- `Taskfile.yml` (or Makefile) wires both steps into single commands for contributors
- The committed `backend/openapi.json` is reviewable in PR diffs — contract changes are visible
- README "Documentation" section adds links to `/docs` and `/redoc` for users running the hub locally
- API reference doc (`docs/api.md`) becomes a thin pointer to `/redoc` rather than hand-maintained Markdown
- Contract-breaking changes (renaming a field, removing an endpoint) require `feat!` Conventional Commit and explicit migration notes — the diff in `openapi.json` makes them visible

## Amendment (2026-11): Scalar replaces Swagger UI and ReDoc

Issue #171. FastAPI's Swagger UI and ReDoc load their scripts from a CDN, which does not work on
isolated networks and shows a different look than our other projects. `/docs` now renders the
spec with [Scalar](https://github.com/scalar/scalar) (`@scalar/api-reference`, MIT), served by the
hub itself: the frontend build copies the pinned standalone bundle into `dist/scalar/`, the hub
serves it at `/docs/scalar.js`, and the page runs under its own strict Content Security Policy
(`'self'` for scripts and connections; inline styles only, because Scalar injects style elements at runtime). `/openapi.json` and the pinned OpenAPI version (`3.1.0`) are unchanged.
`info.version` is the running release (`HUB_VERSION`), not the package placeholder.

## Amendment — 2026-11-21 (ADR audit): `openapi-typescript` for the React UI

The Go frontend no longer exists (ADR 0015, ADR 0016); the consumer of the contract inside the project is the React UI. Its client types are generated from the backend's OpenAPI document with [`openapi-typescript`](https://github.com/openapi-ts/openapi-typescript), not with `oapi-codegen`: `pnpm gen:api` exports the document with `backend/scripts/export_openapi.py` and writes `frontend/src/api/schema.gen.ts` (`frontend/package.json:22`, pinned at line 60). CI runs the same command and fails when the committed file differs (`.github/workflows/ci.yml:295-296`). The request wrapper `frontend/src/api/client.ts` is a thin hand-written `fetch` transport that takes its types from the generated file and defines no endpoint shapes of its own, so the rule above (no hand-written client whose shapes can drift from the backend) still holds. The document is not committed as `backend/openapi.json`; a copy for the website's API reference is committed as `website/openapi/labelyard.json` (written by `website/scripts/export-openapi.mjs`), and the generated types show contract changes in a pull request's diff.

## Future enhancements (separate ADRs if pursued)

- **Mock server** generated from OpenAPI for frontend dev without running backend (`prism mock backend/openapi.json`)
- **Contract tests** in CI — schemathesis fuzzing or dredd verification

## References

- [FastAPI OpenAPI generation](https://fastapi.tiangolo.com/tutorial/openapi/)
- [oapi-codegen](https://github.com/oapi-codegen/oapi-codegen)
- [Swagger UI](https://swagger.io/tools/swagger-ui/) (bundled with FastAPI)
- [ReDoc](https://github.com/Redocly/redoc) (bundled with FastAPI)
- [OpenAPI 3.1 spec](https://spec.openapis.org/oas/v3.1.0)
- Related: ADR 0001 (two-container — establishes the contract need), ADR 0002 (FastAPI generates the spec), ADR 0003 (Go frontend consumes the generated client)
