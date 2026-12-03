<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0044 — The web app is an installable PWA that works without any PWA feature and never caches the API

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `frontend/pwa.config.ts`, `frontend/public/manifest.webmanifest`, `frontend/index.html`, `frontend/src/app/updates.ts`, `frontend/src/main.tsx`, `frontend/src/features/scan/`
- **Supersedes:** 0010
- **Related:** 0048 (React UI stack), 0052 (design system and layout), 0047 (the backend serves the app shell), 0043 (live updates)

## Decision

1. The UI is a **progressively enhanced PWA**: the app is fully usable in a plain browser tab, and installability, the offline shell and update handling are layered on top. A browser without service worker support, or with it blocked, loses only those layers.
2. **Installable:** a web app manifest (`public/manifest.webmanifest`, a plain file linked from `index.html` with `crossorigin="use-credentials"` so it also loads behind an authenticating proxy), `display: standalone`, `start_url` and `scope` `/`, icons of 192 and 512 px plus a maskable icon, an `apple-touch-icon` and `apple-mobile-web-app-capable`.
3. **The service worker precaches only the app shell** (HTML, scripts, styles, fonts, icons, the code reader's WebAssembly). It has **no runtime caching** and its navigation fallback excludes `/api/`, `/docs`, `/openapi.json`, `/licenses/` and `/frontend.cdx.json`. A cached answer from the hub (a job, a printer, an item behind a sign-in) is worse than none, and the licence texts must reach the browser (AGPL section 13).
4. **Updates wait for the person.** `registerType: "prompt"` and `skipWaiting: false`: a new version never replaces files an open tab still loads; the user sees an update prompt and reloads when ready, so an open cart or form is not lost. A hub running another version than the page is shown the same way (the `hello` frame, 0043).
5. **Every capability beyond the baseline has a fallback.** The service worker is registered only where it exists; the camera scanner falls back from the browser's `BarcodeDetector` to a WebAssembly decoder in a web worker and to choosing a photo of the code, which works without a secure context.
6. The hub sends **no operating-system or push notifications**; status reaches the person through the open app (0043).

## Context

The hub is used from a desktop browser (administration) and from a phone (scan a code, print a label), where an installed, full-screen app feels right. A common PWA failure is to require the modern features and break where one is missing (a private window, a blocked service worker, an unsupported browser) or to serve stale data from a cache.

## Rejected alternatives

- A PWA that requires its features: breaks in private windows, on browsers without service workers and when registration fails.
- A plain website: misses the install-once phone use.
- Caching API responses for offline use: shows stale job and printer state as if it were current.

## Consequences

- Offline use means the shell opens; no hub data is available without the hub.
- A new feature that needs a browser capability states its fallback in the pull request.
- Push notifications (VAPID) are not built; adding them is a new decision.

## Enforced by

- `frontend/src/pwa.test.ts::pwa service worker never caches /api`, `::serves its manifest as a plain file, not a generated one`, `::leaves the licence texts to the server: the About page's licence link opens the text, not the app` (rules 2 and 3)
- `frontend/src/build.test.ts`: "pwa: the generated service worker never caches /api", "pwa: the built shell links the manifest with credentials and the manifest makes the app installable" (rules 2 and 3 on the built output)
- `frontend/src/manifest-link.test.ts::manifest link is fetched with credentials`
- `frontend/src/app/updates.test.tsx` (rule 4); `frontend/src/features/scan/CameraScanner.test.tsx` (rule 5)
- Rule 6: not enforced.

## Revisit when

Background notifications (Web Push) are wanted, or a cached offline view of hub data becomes a requirement.

## References

- Supersedes ADR 0010, which holds the history (original 2026-05-10 HTMX baseline and the two-phase notification plan; restated for the React stack in ADR 0016).
- Issues [#15](https://github.com/strausmann/labelyard/issues/15) (manifest and service worker), [#5](https://github.com/strausmann/labelyard/issues/5) (browser notifications, not built).
- [MDN: Progressive Web Apps](https://developer.mozilla.org/docs/Web/Progressive_web_apps)
