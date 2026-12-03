<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0047 — One process, one image: the backend serves the UI and the API

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D1
- **Applies to:** `backend/app/web/spa.py` (app shell, CSP, security headers), `backend/app/web/api_docs.py`, `backend/app/main.py` (mount order), the `labelyard` image, `examples/compose*.yml`, `frontend/` build output
- **Supersedes:** 0015
- **Related:** 0001 (the two-container split this replaced), 0041 (image tag scheme), 0043 (event stream), 0048 (UI stack), 0051 (path layout), 0058 (name and environment prefix), 0019 (proxy header trust)

## Decision

1. We run one process: the FastAPI backend serves the built web UI and the API from the same origin. There is no frontend container, no frontend proxy and no CORS; the event stream (`/api/v1/events`, 0043) comes straight from the backend to the browser.
2. We publish one image, `ghcr.io/strausmann/labelyard` (and `docker.io/bstrausmann/labelyard`), tagged by 0041. The deployment needs `LABELYARD_SECRET_KEY` and `LABELYARD_PUBLIC_URL`; the former `PRINTER_HUB_` names are read as a fallback (0058).
3. The static bundle is served by `backend/app/web/spa.py`: an existing file under the build directory is served as it is (`assets/` immutable, other files `no-cache`), any other GET that no API route or reserved prefix owns answers `index.html` so client routes work. Path traversal and NUL bytes never leave the directory.
4. The reserved prefixes `api/`, `docs`, `openapi.json` and `licenses/` never answer the app shell: an unknown path under them is a 404 (`licenses/` serves only the real licence files under it). The mount comes after every router (D1).
5. No API route shares a path with a client route: the API lives under `/api/v1` except the short list of 0051. The scan-target paths of QR codes (`/loc/…`, `/asset/…`, `/spool/…`, `/product/…`) are backend routes that answer the app shell. A browser opening `/jobs/<id>` therefore gets the app shell whatever its `Accept` header says, and the app then shows sign-in.
6. The app shell carries a strict Content-Security-Policy: `default-src 'self'`, scripts `'self'` plus `'wasm-unsafe-eval'` (the code reader), `connect-src 'self'`, `frame-ancestors 'none'`. Inline styles are not allowed in general; the two fixed `<style>` elements react-aria injects are allowed by `sha256` hash, and the build test fails when the built bundle holds an inline style whose hash is not in the policy. The shell also sends `Permissions-Policy: camera=(self)`; every response carries `X-Content-Type-Options: nosniff` and `Referrer-Policy: same-origin`. API responses carry no CSP; `/docs` has its own (0045).
7. If no built UI exists the hub runs API-only with one logged warning, and `/redoc` and other unknown paths answer 404.
8. CSRF protection and SSO header handling exist in the backend only (0019).

## Context

The first design split the hub into a Python backend and a Go frontend container. The frontend mostly proxied `/api/*`, duplicated CSRF and SSO header handling, and needed its own image, health check and release; every proxy hop was another place for forwarded identity headers to go wrong. The web UI is a static single-page app with no runtime of its own, so the backend can serve it directly.

## Rejected alternatives

- Two containers with a Node or nginx frontend: keeps the proxy hop, the duplicated auth handling and the two-image coordination.
- Separate static hosting (CDN or proxy rule): pushes deployment work onto every operator and breaks the self-contained single-compose setup.

## Consequences

- UI and API release together; a UI-only fix needs a new image.
- One health check, one origin, one release artifact; the session cookie is enough for the UI (no CORS, no token handling in the browser).
- A react-aria update that changes an injected style fails the build until the hash is updated.

## Enforced by

- `backend/tests/integration/api/test_spa_serving.py`: `test_root_serves_index`, `test_client_route_falls_back_to_index`, `test_unknown_api_path_is_json_404`, `test_assets_are_immutable`, `test_path_traversal_never_leaves_dist`, `test_qr_paths_serve_app`, `test_no_dist_means_api_only`, `test_missing_dist_logs_one_warning`, `test_spa_has_csp_api_endpoints_have_none`, `test_nul_byte_in_path_is_404_not_500`
- `backend/tests/integration/api/test_route_versioning.py::test_spa_owns_former_legacy_job_path` (all `Accept` values), `frontend/e2e/shell.spec.ts` ("a client route that collides with a JSON route shows sign-in, then the page")
- `frontend/src/build.test.ts` (every inline style hash of the built bundle is in the CSP)
- `backend/tests/unit/test_examples_compose.py::test_examples_have_no_frontend_service`, `::test_backend_sets_required_settings`
- Not enforced: that CSRF and SSO handling stay out of any other process (there is none).

## Revisit when

The UI needs server-side rendering or a runtime of its own, or an operator need for independent UI and API releases outweighs one image.

## References

- Supersedes ADR 0015, which holds the history; ADR 0001 (the two-container design) is its predecessor.
- Spec: `docs/superpowers/specs/2026-11-03-web-ui-redesign-design.md` (sections 9 and 10)
