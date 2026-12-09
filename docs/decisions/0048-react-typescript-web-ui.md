<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0048 — The web UI is a React + TypeScript single-page app that works without PWA features

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D2, D8
- **Applies to:** `frontend/` (Vite build, `src/app/`, `src/i18n/`, `src/features/scan/`, `pwa.config.ts`, `src/app/updates.ts`), `frontend/src/api/events.ts`
- **Supersedes:** 0016
- **Related:** 0047 (the backend serves the bundle), 0044 (progressive enhancement principle), 0043 (event stream), 0045 (generated API types), 0046 (cart), 0052 (design system), 0003 (the Go and HTMX UI this replaced)

## Decision

1. The UI is a single-page app in React and TypeScript, built with Vite, routed with TanStack Router, fed by TanStack Query, built on react-aria components and styled with Tailwind on the token set of 0052 (D2). The build output is static files served by the backend (0047); the runtime image contains no Node.
2. The app is fully usable without any PWA feature. Installability, the offline shell and update handling are layered on top and never required.
3. The service worker uses `registerType: "prompt"` and `skipWaiting: false`: a new version waits until the person chooses to reload, so an open cart or form is never lost. The prompt also appears when the hub reports another version than the page runs (`X-Hub-Version`).
4. The service worker precaches the app shell (HTML, scripts, styles, fonts, icons, the code reader's WebAssembly) and never touches the API: no runtime caching, and the navigation fallback skips `/api/`, `/docs`, `/openapi.json`, `/licenses/` and the web bundle's SBOM. The 5 MB API reference bundle is not precached.
5. Barcode and QR scanning uses the browser's `BarcodeDetector` when it reads every format we need, otherwise a ZXing WebAssembly decoder in a web worker, loaded from this origin.
6. Live state (queue, printers, notices) arrives as JSON over one `EventSource` per tab at `/api/v1/events` (0043); the UI renders it, the server sends no HTML fragments.
7. Text is localised with Lingui in English and German; the language is the person's stored choice, else the hub's default from `/api/v1/info`, else English (D8).
8. API types come from the backend's OpenAPI document (0045); the UI defines no endpoint shapes of its own.
9. Within a release the API stays backward compatible (0051), because an old page may talk to a newer hub until its person accepts the update.

## Context

A client-side app fits what the UI needs and server-rendered fragments handled poorly: a cart and bulk print (0046), live queue state, a camera scanner, accessible form controls and two languages. With the Go frontend gone (0047) there is no server-side renderer to keep.

## Rejected alternatives

- Go + HTMX + Tailwind: needs the Go service we removed, and fits client-side scanning, cart state and rich forms badly.
- Another SPA framework (Svelte, Vue): a smaller ecosystem for accessible primitives and WebAssembly/worker tooling.
- A service worker that updates silently: swaps a page's files under an open tab and loses its lazily loaded old assets.

## Consequences

- A Node toolchain is part of the image build; the client bundle is larger than an HTMX page.
- An old page can meet a newer backend until the update is accepted.
- Every user-visible string goes through Lingui; a string without a German translation shows English.

## Enforced by

- `frontend/src/build.test.ts`: "pwa: the generated service worker never caches /api", "pwa: the built shell links the manifest with credentials and the manifest makes the app installable", "ships the code reader's WebAssembly from this origin, not a CDN"
- `frontend/src/app/updates.test.tsx` ("appears on needRefresh and its button calls updateSW(true)", "is true when the hub runs another version, and false again once the versions match")
- `frontend/src/features/scan/decoder.test.ts::uses BarcodeDetector when it supports every format we need`
- `frontend/src/i18n/index.test.ts`: "prefers the user's stored choice over the server default", "uses the server default when nothing is stored", "falls back to en (D8)"
- Not enforced: the choice of stack (Vite, TanStack, react-aria, Tailwind), `registerType: "prompt"` as a configuration value, and the locale list (`frontend/lingui.config.ts`).

## Revisit when

A feature needs server-side rendering, or the update prompt loses a person's work in a measured case.

## References

- Supersedes ADR 0016, which holds the history; ADR 0003 (the Go and HTMX UI) is its predecessor.
- Spec: `docs/superpowers/specs/2026-11-03-web-ui-redesign-design.md` (section 5)
