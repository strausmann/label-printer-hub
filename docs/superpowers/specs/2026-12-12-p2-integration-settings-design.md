<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# 1.9.0 P2: Settings with a tab per integration

- **Milestone:** 1.9.0, package P2 of the [milestone design](2026-12-09-milestone-1.9.0-design.md)
- **Issues:** #388, #172, #243 (rest), #470
- **Status:** approved 2026-12-12 (design and mockups); builder check done 2026-12-12 (nine questions, all settled in the text, marked *builder's call*)
- **Mockups:** `docs/designs/1.9.0/` (P2-1 … P2-6); an approved mockup gates the UI tasks (D25)

## Intent

Settings › Integrations is one long page today (`frontend/src/features/settings/Integrations.tsx`, with
`GrocyLabelSettings.tsx` and `SpoolmanLabelFields.tsx` embedded). P5 and P6 add many settings per integration
(automatic printing, polling, list view, layouts). P2 splits the page into an overview and one page per
integration with tabs, so later packages have a place to put their settings. In the same package, Spoolman gets
authentication (#172), the item list gets its links to the source apps (#243 rest), and the overview's recent
jobs show when they ran (#470).

## Goals

1. **Overview** at `/settings/integrations`: one tile per integration (Snipe-IT, Grocy, Spoolman, Paperless) with
   its state, the time of the last check, whether a public web address is set, and a link to its page.
2. **One page per integration** with tabs; every tab has its own address
   (`/settings/integrations/{app}/{tab}`).
3. **Only tabs with content** (operator decision 2026-12-12): Snipe-IT *Connection*; Grocy *Connection*,
   *Labels*; Spoolman *Connection*, *Labels*; Paperless *Connection*. Later packages add tabs when they add
   content. No empty "coming soon" tabs.
4. **Existing settings move without changing behaviour**: same keys, same validation, same env locks, same
   sealed secrets. Their tests move with them.
5. **Spoolman authentication** (#172, D14): none, Basic auth (username + password), or a freely named key header
   (name + value). Password and header value are sealed. The connection test tells *access denied* (401/403)
   apart from *not reachable* (network error, timeout).
6. **Item list links** (#243 rest): each row whose integration has a public web address gets "Open in <App>"
   (new tab, `rel="noopener noreferrer"`).
7. **Job time** (#470): every entry of the overview's recent jobs shows when it ran, formatted like the Jobs list.

## Non-goals

- Tabs *Automation* and *List* and their settings (#384, #368, #383: P5).
- Links in search hits (#242: P4) and the Kept integration (P4).
- Changing which settings exist or how they validate, beyond the new Spoolman keys.
- OAuth or any auth scheme for Spoolman other than the two in D14.

## Anti-goals

- A move that silently changes a setting's behaviour, its env lock or its secret handling.
- A Spoolman secret that appears in an API answer, a log line, an error message or a job record.
- A tab address that can be bookmarked today and breaks when a later package adds tabs.

## Constraints

- Frontend: React, TanStack Router (the app already switches pages client-side, no reload), Lingui (`t```),
  Tailwind tokens. de/en strings for every new text.
- Backend: FastAPI, `settings_store` registry (`backend/app/settings_store/registry.py`), sealed secrets,
  env-lockable settings, the probe in `backend/app/settings_store/probes.py`.
- Settings and their API stay admin-only; `web_url` stays visible to `read` and up (ADR 0033).
- Mobile: tabs usable at 390 px; with the on-screen keyboard open the focused field and Save stay visible.
- Design skills per the project rule; mockups in the 1.8.0 format (`docs/designs/1.8.0/README.md`).

## Approaches considered (operator chose A, 2026-12-12)

| | Approach | Trade-off |
|---|---|---|
| **A** | Each tab is its own route (`/settings/integrations/{app}/{tab}`) | Deep links per tab, reload and back land on the same tab; later packages add a route. Slightly more router work. **Chosen.** |
| B | One route per integration, tab as in-page state | Quicker; reload always lands on the first tab, links cannot target a tab. |
| C | One page, one collapsible block per integration | Smallest change; the page grows long again with P5/P6, which is what #388 removes. |

## Design

### 1. Routes and the tab registry (frontend)

- `settingsRoute` children gain `integrations` (overview), `integrations/$app` (redirects to the first tab) and
  `integrations/$app/$tab`. An unknown `$app` shows the not-found state; an unknown `$tab` redirects to the
  first tab of that app.
- A small **tab registry** (`frontend/src/features/settings/integrations/tabs.ts`): per app an ordered list of
  `{ id, label, component }`. P2 fills it per goal 3; later packages append entries. Tab ids are stable
  English slugs (`connection`, `labels`); they are part of the address.
- **Single tab** *(mockup call, P2-4)*: an integration with only one tab hides the tab bar; a lone tab does
  nothing and hints at tabs that do not exist. The breadcrumb still ends in the tab name and the route keeps
  `/connection`, so a later tab breaks no link.
- **Unsaved changes:** leaving a tab or the page with edited, unsaved fields asks in-page (TanStack Router
  blocker; no browser `confirm()`), with *Stay* and *Discard*.
- **Links:** the integration work page (`/integrations/{app}`, `IntegrationPage.tsx:103`) links to
  `/settings/integrations/{app}/connection`; the settings page links back to the work page.
- **Mobile:** the tab bar scrolls horizontally, the active tab scrolls into view.
- **Drafts** *(builder's call)*: each tab owns its draft. *Stay* keeps the edits on the tab; *Discard* drops
  them and navigates. No draft survives leaving a tab.
- **Old address:** `/settings/integrations` stays valid (it becomes the overview); the old page had no
  per-integration anchors that in-app links use, so no redirect is needed.

### 2. Overview state (backend + frontend)

- New admin route `GET /api/v1/settings/integrations/status` → per integration:
  `{ name, configured, state, http_status, checked_at, web_url_set }`, with
  `state ∈ connected | not_configured | access_denied | not_reachable | error`.
- It probes the **saved** settings of every configured integration in parallel with the existing
  `probe_integration` and each integration's timeout. Results are cached in memory for 60 s; `?refresh=true`
  bypasses the cache. `checked_at` is the probe time.
- Outcome mapping, shared with the connection test: 2xx → `connected`; 401/403 → `access_denied`;
  timeout or connection error → `not_reachable`; anything else → `error` (with `http_status`).
- Admin-only like every settings route *(builder's call)*. Saving any setting of an integration drops that
  integration's cache entry, so the tile reflects the save on the next load.
- Paperless has no `web_url` setting; its tile omits the web-address line *(builder's call; no new setting)*.
- `probe_integration` returns a structured outcome alongside `(ok, status, detail)` instead of the callers
  parsing `detail`; the compressed-body refusal maps to `error` *(builder's call)*. Existing probe tests are
  adapted, not removed.
- `IntegrationTestResult` gains an additive field `outcome` with the same values; `ok`, `status`, `detail`
  stay as they are.

### 3. Spoolman authentication (#172, D14)

New settings (registry, all env-lockable, admin-only):

| Key | Kind | Default | Env |
|---|---|---|---|
| `integrations.spoolman.auth_mode` | choice `none` / `basic` / `header` | `none` | `spoolman_auth_mode` |
| `integrations.spoolman.username` | string | `""` | `spoolman_username` |
| `integrations.spoolman.password` | secret | `""` | `spoolman_password` |
| `integrations.spoolman.header_name` | string | `""` | `spoolman_header_name` |
| `integrations.spoolman.header_value` | secret | `""` | `spoolman_header_value` |

Rules:

1. `none` sends no credentials (today's behaviour; existing installations keep working unchanged).
2. `basic` sends `Authorization: Basic …` from username and password; `header` sends `<header_name>: <header_value>`.
   Only the fields of the chosen mode are used; the others are kept but ignored.
3. `header_name` must be an HTTP token (RFC 9110 `tchar`), at most 64 characters, and not one of `Host`,
   `Content-Length`, `Transfer-Encoding`, `Connection`, `Cookie`; otherwise 422.
4. Every request to Spoolman uses the credentials: the connection probe, the plugin's lookups and the swatch
   fetch. One helper builds the headers; nothing else reads the secrets. The plugin reads them through
   `live_config` like the URL (it subscribes to settings changes), so a change applies without a restart.
5. **Both secrets are URL-bound** like every integration secret today (`store.py`: a secret goes only to the
   URL it was saved with). The single-secret helper `integration_secret_key(name)` becomes
   `integration_secret_keys(name) -> tuple[str, ...]` and the binding, sealing and probe paths iterate it
   *(builder's call: generalize, not a Spoolman special case, so the binding protection cannot be skipped)*.
   Changing the Spoolman URL without re-entering a set secret is refused, as for the others.
6. Secrets are sealed like the other integration secrets: answers show only "set", never the value; error
   texts and logs never contain them (redaction test on the 401 path and on an httpx error).
7. The public address in printed QR codes stays `integrations.spoolman.web_url` (D14).
8. An ADR records the two auth modes, the header-name rule and the sealing (written in the implementing PR).

### 4. Item list links (#243 rest)

- `ItemList` rows get "Open in <App>" from the item's existing `url` field (lookup schema: the deep link built
  by `web_link_for` from `web_url`, already redacted for non-admins per ADR 0033). If the list route does not
  fill `url` yet, it fills it the same way the item route does *(builder's call: backend builds the link; the
  frontend never combines `web_url` with an id, and the API URL never leaves the server)*. Without a `url` the
  row shows no link.
- Tests: a non-admin (`read` key) JSON test on the integration and lookup routes asserts `web_url` is present
  and the API URL and keys are absent; an e2e test checks `href`, `target="_blank"` and
  `rel="noopener noreferrer"`.

### 5. Job time (#470)

- Today and yesterday relative ("5 min ago", "yesterday 14:02"); older as date and time ("28.11. 09:15"), with
  the year once it is not the current year; hub time zone and language; the full timestamp in `datetime` and
  `title`.
- One formatter shared by the Jobs list and the overview, so both agree: **both use the relative format** (operator
  decision 2026-12-12); the Jobs list changes with it. Job detail history and printer wiring keep the absolute time.
  The hub time zone reaches the frontend through `/api/v1/info`. Vitest: today, yesterday, older, other year, time zone.

## Order and gates

1. Backend first (may start before the mockup approval, D25): Spoolman auth settings and header helper; outcome
   mapping and the status route; non-admin JSON test.
2. UI tasks after the mockup approval: routes and tab registry with the moved settings; overview tiles;
   Spoolman connection tab; item list links; job time.
3. ADR for Spoolman auth before the merge that needs it.

## Left to the builder

- Component split inside `features/settings/integrations/`; how the moved forms share the save/lock widgets.
- Exact cache implementation of the status route (module-level dict with timestamps is enough).
- Copy wording within the mockups' intent; German translations.
