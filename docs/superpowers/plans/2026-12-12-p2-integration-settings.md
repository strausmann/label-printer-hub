<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# 1.9.0 P2 Integration Settings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Split Settings › Integrations into an overview plus one tabbed page per integration, add Spoolman
authentication, give item-list rows their link to the source app, and show when each recent job ran.

**Architecture:** Backend first: the settings registry learns several secrets per integration; Spoolman gets an auth
mode with sealed credentials applied through one header helper; the probe returns a structured outcome that a new
cached status route reuses; list hits carry their public deep link. Frontend: one TanStack route per tab driven by a
tab registry, the old forms move unchanged into tab components, an overview of tiles, a shared relative-time formatter.

**Tech Stack:** FastAPI, pydantic, httpx, pytest; React 19, TanStack Router 1.170, TanStack Query, Lingui 6, Tailwind,
Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-12-p2-integration-settings-design.md` (approved 2026-12-12).
**Mockups:** `docs/designs/1.9.0/` P2-1 … P2-6 (approved 2026-12-12). UI tasks build to them.

## Global Constraints

- Work on branch `feat/1.9.0-p2` off `milestone/1.9.0`; PR targets `milestone/1.9.0`.
- Commits: Conventional Commits, author `projects@strausmann.ch`, no Claude trailers, English messages; stage explicit
  paths, never `git add -A`.
- Existing settings keep their keys, validation, env locks and sealing; moved tests keep their assertions.
- Settings routes stay admin-only; `web_url` stays visible to `read` and up (ADR 0033).
- No secret value in any API answer, log line, error text or job record.
- Every new user-facing text has de and en entries (`pnpm i18n:extract`, then fill `de`), `pnpm i18n:compile --strict` passes.
- Tab ids and route paths are exactly: `/settings/integrations`, `/settings/integrations/$app`,
  `/settings/integrations/$app/$tab`; tabs `connection`, `labels`; tab sets Snipe-IT `[connection]`,
  Grocy `[connection, labels]`, Spoolman `[connection, labels]`, Paperless `[connection]`.
- Probe outcome values exactly: `connected`, `not_configured`, `access_denied`, `not_reachable`, `error`.
- Spoolman auth modes exactly: `none`, `basic`, `header`; default `none`.
- Locally run only lint, typecheck and the changed/new test files; the full suite runs in CI.
- Design skills for UI tasks: `emil-design-eng`, `taste-skill:design-taste-frontend`, `mobile-native`.

## Review Focus

1. Changing the Spoolman URL while the **active** mode's secret is saved → refused with "enter the secret again",
   for each mode; a saved but inactive secret does not block (it stays bound to its old URL and is sent nowhere)
   — on both paths, `set_many` and `resolve_probe` (Task 1 tests `test_url_change_requires_active_secret` and
   `test_probe_refuses_active_secret_on_new_url`).
2. A Spoolman 401 or an httpx error message never contains the password, header value or the Basic token
   (Task 2 test `test_spoolman_secrets_never_in_errors_or_logs`).
3. Auth mode `basic` with an empty password, or `header` with an empty header name → no credentials sent and the
   probe reports `access_denied`/`connected` honestly, never a crash (Task 2 test `test_incomplete_auth_sends_nothing`).
4. Leaving a tab with unsaved edits via the sidebar, the breadcrumb or the browser back button asks first
   (Task 6 test `blocks leaving with unsaved edits by every route change`).
5. A job timestamp exactly at local midnight, and one from 31 Dec of last year viewed on 1 Jan, land in the right
   bucket (Task 10 tests `midnight boundary` and `year change`).

---

### Task 1: Several secrets per integration and the Spoolman auth settings

**Files:**
- Modify: `backend/app/settings_store/registry.py` (`_integration`, `integration_secret_key`, new keys, `INTEGRATIONS` unchanged)
- Modify: `backend/app/settings_store/store.py:351,385,475` (iterate all secret keys)
- Modify: `backend/app/config.py` (five `Settings` fields next to `spoolman_url`: `spoolman_auth_mode: Literal["none","basic","header"] = "none"`, `spoolman_username: str = ""`, `spoolman_password: SecretStr = SecretStr("")`, `spoolman_header_name: str = ""`, `spoolman_header_value: SecretStr = SecretStr("")`)
- Test: `backend/tests/unit/settings_store/test_store.py`, `backend/tests/unit/settings_store/test_spoolman_auth_settings.py` (new)

**Interfaces:**
- Produces: `integration_secret_keys(name: str) -> tuple[str, ...]` (replaces `integration_secret_key`; empty tuple when none);
  setting keys `integrations.spoolman.auth_mode` (enum `none|basic|header`, default `none`, env `spoolman_auth_mode`),
  `.username` (str, `""`, `spoolman_username`), `.password` (secret, `spoolman_password`),
  `.header_name` (str, `""`, `spoolman_header_name`), `.header_value` (secret, `spoolman_header_value`);
  `SPOOLMAN_AUTH_MODES: tuple[str, ...] = ("none", "basic", "header")`;
  `integration_active_secret_keys(name: str, values: Mapping[str, Any]) -> tuple[str, ...]` (Spoolman: `()` for
  `none`, `(password,)` for `basic`, `(header_value,)` for `header`; other apps: all secret keys);
  `SettingsStore.resolve_probe(name, form) -> tuple[str, dict[str, str], float]` (url, secrets by key, timeout).
  **Ruling (plan review):** the URL binding check applies to the active mode's secrets only; an inactive secret
  stays bound to its old URL, `get` already returns `""` for a mismatched binding, so a later mode flip sends nothing.

- [ ] **Step 1: Write failing tests** in `test_spoolman_auth_settings.py`:
  `test_spoolman_auth_keys_registered` (all five keys in `SETTINGS`, defaults as above, both secrets `kind == "secret"`);
  `test_header_name_rejects_non_token` (`"X Api"`, `"Host"`, `"content-length"`, `"Transfer-Encoding"`, `"Connection"`,
  `"Cookie"`, `"Accept"`, `"accept-encoding"`, `"Proxy-Authorization"`, `"TE"`, `"Upgrade"`, `"Expect"`, `"Keep-Alive"`,
  a 65-char name → `InvalidSettingValueError`; `"X-Api-Key"`, `"Authorization"` accepted);
  `test_username_rejects_colon` (`"a:b"` → `InvalidSettingValueError`);
  `test_url_change_requires_active_secret` (mode `basic`, password saved, URL changed alone →
  `SecretRequiredForNewUrlError` naming `integrations.spoolman.password`; same for `header` / `header_value`;
  mode `none` with an old password saved → URL change accepted, and a later switch to `basic` sends no password);
  `test_probe_refuses_active_secret_on_new_url` (`resolve_probe` with a new URL in the form and the stored active
  secret → `SecretRequiredForNewUrlError`, for each mode);
  `test_env_locks_spoolman_auth` (env `SPOOLMAN_AUTH_MODE=basic`, `SPOOLMAN_PASSWORD=x` with `SPOOLMAN_URL` set →
  both keys locked, the secret value comes from the environment);
  `test_secret_needs_url_first_for_spoolman` (password without URL → `UrlRequiredForSecretError`);
  `test_resolve_probe_returns_all_secrets` (spoolman form with password → dict contains both secret keys).
  In `test_store.py` adapt the callers of the old helper and the `resolve_probe` unpacking at lines 395 and 433
  (the secret now comes from the dict); the asserted values stay the same. Fixtures: copy the store fixture of
  `test_store.py` or move it to a `conftest.py` in that folder.
- [ ] **Step 2: Run** `cd backend && pytest tests/unit/settings_store -q` → the new tests FAIL.
- [ ] **Step 3: Implement.** `_integration(..., secrets: tuple[str, ...] = (), secret_envs: ...)` or an extra
  Spoolman block after `_integration("spoolman", ...)` — builder's choice; header-name rule as a validator on
  `integrations.spoolman.header_name` (RFC 9110 `tchar`, ≤ 64, case-insensitive deny list above). Store paths loop over
  `integration_secret_keys`; `_url_key_for` maps every secret key to its URL key.
- [ ] **Step 4: Run** the same command → PASS; `ruff check` and `ruff format --check` on changed files; `mypy app/settings_store`.
- [ ] **Step 5: Commit** `feat(settings): several secrets per integration and the Spoolman auth settings (#172)`.

### Task 2: Spoolman requests carry the credentials; ADR

**Files:**
- Create: `backend/app/integrations/spoolman/auth.py`
- Modify: `backend/app/integrations/spoolman/plugin.py` (both `_get` call sites, `:217` lookup and `:368` search;
  inject the auth headers once inside the Spoolman request path so no call site can forget them), `backend/app/settings_store/probes.py` (Spoolman headers)
- Create: `docs/decisions/0073-spoolman-authentication-modes.md`; Modify: `docs/decisions/README.md` index (and `register.md` with the next free `D` label)
- Test: `backend/tests/unit/integrations/test_spoolman_auth.py` (new)

**Interfaces:**
- Consumes: Task 1 keys and `resolve_probe`.
- Produces: `spoolman_auth_headers(mode: str, username: str, password: str, header_name: str, header_value: str) -> dict[str, str]`
  and `spoolman_auth_from_store(store: SettingsStore) -> dict[str, str]`.

- [ ] **Step 1: Write failing tests:** `test_none_sends_nothing` (`{}`); `test_basic_header`
  (`("basic","u","p",…)` → `{"Authorization": "Basic dTpw"}`); `test_key_header` (`("header",…,"X-Api-Key","k")` →
  `{"X-Api-Key": "k"}`); `test_incomplete_auth_sends_nothing` (basic with empty password, header with empty name →
  `{}`); `test_plugin_lookup_sends_credentials` (respx: a spool lookup **and** a search carry the header, and after the store changes the
  mode the next request carries the new one without restart); `test_probe_uses_spoolman_auth` (probe request carries
  Basic); `test_spoolman_secrets_never_in_errors_or_logs` (respx 401 and `httpx.ConnectError`; `caplog` text, the probe
  `detail` and the lookup error contain neither password, header value nor the base64 token; counter-test: it must go red when a
  deliberate `_log.warning("%s", headers)` is added, because the current probe already logs only the exception
  type).
- [ ] **Step 2: Run** `pytest tests/unit/integrations/test_spoolman_auth.py -q` → FAIL.
- [ ] **Step 3: Implement** the two functions in `auth.py`; the plugin reads them in `_refresh` via `live_config`
  (snapshot like the URL) and merges them into every request it sends (there is no separate HTTP swatch fetch;
  `swatch.py` only formats); probes.py takes `extra_headers: dict[str, str]` for
  Spoolman instead of the single template. Write ADR 0073 (template in `docs/decisions/_template.md`, ≤ 60 lines): two
  modes, header-name rule, both secrets sealed and URL-bound, QR address stays `web_url` (D14). Refs #172.
- [ ] **Step 4: Run** the test file plus `tests/unit/settings_store/test_probe_bounds.py` → PASS; ruff, mypy.
- [ ] **Step 5: Commit** `feat(spoolman): send Basic or key-header credentials on every request (#172)`.

### Task 3: Probe outcome and the integrations status route

**Files:**
- Modify: `backend/app/settings_store/probes.py`, `backend/app/schemas/settings_api.py`, `backend/app/api/routes/settings_api.py`
- Create: `backend/app/settings_store/status_cache.py`
- Test: `backend/tests/unit/settings_store/test_probe_outcome.py` (new), `backend/tests/integration/api/test_integration_status.py` (new), `backend/tests/integration/api/test_settings_api.py` (test route answers `outcome`); adapt the tuple unpacking in `test_probe_bounds.py:64-147` and `test_grocy_api_suffix.py:49` to the dataclass fields with the same expected values

**Interfaces:**
- Produces: `ProbeOutcome = Literal["connected","not_configured","access_denied","not_reachable","error"]`;
  `probe_integration(...) -> ProbeResult` (dataclass `ok, status, detail, outcome`; callers updated);
  `IntegrationTestResult.outcome: ProbeOutcome`; `GET /api/v1/settings/integrations/status?refresh=false` →
  `list[IntegrationStatus]` with `name, configured: bool, state: ProbeOutcome, http_status: int | None,
  checked_at: datetime | None, web_url_set: bool | None` (`None` for Paperless); admin-only;
  `StatusCache(ttl: float = 60.0, clock: Callable[[], float] = time.monotonic)` with `get`, `put`,
  `invalidate(name: str) -> None` (the clock is injected so the TTL test needs no sleep).

- [ ] **Step 1: Write failing tests:** outcome mapping (200 → `connected`, 401/403 → `access_denied`, timeout and
  `ConnectError` → `not_reachable`, 500 and compressed body → `error`); status route: no URL → `not_configured`
  without a request; two calls within 60 s probe once (respx call count 1); `refresh=true` probes again; saving
  `integrations.grocy.url` through `PUT /settings` invalidates only Grocy; a `read` key gets 403; Paperless
  `web_url_set is None`; an env-locked secret without an env URL (`resolve_probe` raises
  `SecretRequiredForNewUrlError`) gives that tile `not_configured` while the other tiles still answer
  (each probe is caught on its own, `asyncio.gather` never fails the whole route).
- [ ] **Step 2: Run** those files → FAIL.
- [ ] **Step 3: Implement**; probes of all configured integrations run with `asyncio.gather`; the settings write path
  calls `invalidate` for every integration whose keys changed; `pnpm gen:api` refreshes `frontend/src/api/schema.gen.ts`.
- [ ] **Step 4: Run** → PASS; ruff, mypy.
- [ ] **Step 5: Commit** `feat(settings): probe outcome and a cached integrations status route (#388)`.

### Task 4: List hits carry their public link; non-admin visibility test

**Files:**
- Modify: `backend/app/schemas/lookup.py` (`LookupHit.url: str | None`, docstring no longer says "no link here"), `backend/app/integrations/spoolman/plugin.py` (internal deep link per hit; Spoolman is the only plugin with `search` today, `plugin.py:256`), `backend/app/api/routes/lookup.py` (list/search route maps every hit through `_public_link`, generic for every app so P4's #242 search inherits it)
- Test: `backend/tests/integration/api/test_lookup_list_links.py` (new); `tests/integration/api/test_lookup_links_guard.py` stays green

**Interfaces:**
- Produces: `LookupHit.url` — `None` without `web_url`, else the deep link under `web_url`.

- [ ] **Step 1: Write failing tests:** list with `web_url` set → each hit's `url` starts with the `web_url` and uses the
  spool pattern `/spool/show/{id}`; without `web_url` → `url is None`;
  `test_read_key_sees_web_url_not_api_url_or_keys` (a `read` key on the list, the item lookup and the integration
  routes: the JSON contains the `web_url` host, never the API URL host, never a key or secret value).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS, plus the guard test; `pnpm gen:api`.
- [ ] **Step 5: Commit** `feat(lookup): list hits link to the item under the public web address (#243)`.

### Task 5: Shared relative time formatter and the hub time zone

**Files:**
- Create: `frontend/src/shell/relativeTime.ts`, `frontend/src/shell/relativeTime.test.ts` (`src/lib/` does not exist; `shell/` holds shared helpers)
- Modify: `backend/app/schemas/info.py` + `backend/app/api/routes/info.py` (`time_zone: str`, the `general.time_zone` setting), `frontend/src/features/jobs/JobsPage.tsx:93`, `frontend/src/features/overview/OverviewPage.tsx` (recent jobs)
- Test: `backend/tests/integration/api/test_info.py` (the exact key-set assertion at line 60 gains `time_zone`), `JobsPage.test.tsx`, an Overview test
- **Ruling (plan review):** `/api/v1/info` is public; the hub time zone is not a secret and the response already
  carries a string (`default_language`), so `time_zone` goes there and the module docstring of `routes/info.py`
  ("booleans only, never a secret") becomes "build info, booleans and display settings, never a secret".

**Interfaces:**
- Produces: `formatRelative(iso: string, now: Date, locale: string, timeZone: string) -> { text: string; full: string }`
  and the hook `useRelativeTime(iso: string) -> { text: string; full: string }` (reads `/api/v1/info.time_zone` and the
  active Lingui locale, re-renders each minute).

- [ ] **Step 1: Write failing Vitest cases** (`now` = 2026-12-12T15:00 Europe/Berlin): under 60 s → "Just now"/"gerade eben";
  5 min → "5 min ago"/"vor 5 Min."; 2 h → "2 h ago"/"vor 2 Std."; yesterday 14:02 → "Yesterday 14:02"/"gestern 14:02";
  2026-11-28 09:15 → en "28 Nov, 09:15", de "28.11. 09:15"; 2025-12-31 23:30 viewed 2026-01-01 08:00 → includes "2025"
  (year change); a timestamp at local 00:00 today → today bucket (midnight boundary); `timeZone` "America/New_York"
  shifts the day; `full` is the full localized date-time; invalid ISO → `text === ""`.
- [ ] **Step 2: Run** `pnpm vitest run src/shell/relativeTime.test.ts` → FAIL.
- [ ] **Step 3: Implement** with `Intl.DateTimeFormat`/`Intl.RelativeTimeFormat` only; render as
  `<time dateTime={iso} title={full}>{text}</time>` on the Jobs list row and every recent-jobs entry (mockup P2-5).
  `JobDetail` and `printers/wiring.tsx` keep `formatTime`. Run `pnpm gen:api` after the Info schema change.
- [ ] **Step 4: Run** the changed test files → PASS; `pnpm lint`, `pnpm typecheck`; i18n extract + de.
- [ ] **Step 5: Commit** `feat(ui): relative job times on the overview and the jobs list (#470)`.

### Task 6: Tab routes, the tab registry and the page shell

**Files:**
- Create: `frontend/src/features/settings/integrations/tabs.ts`, `IntegrationSettingsPage.tsx`, `ConnectionTab.tsx`, `LabelsTab.tsx`, `useUnsavedGuard.tsx`
- Modify: `frontend/src/app/router.tsx` (settings children), `frontend/src/features/settings/Integrations.tsx` (connection form extracted, labels blocks moved), `frontend/src/features/integrations/IntegrationPage.tsx:103` (link to `/settings/integrations/$app/connection`)
- Test: `frontend/src/features/settings/integrations/IntegrationSettingsPage.test.tsx` (new); repoint the about ten
  tests of `frontend/src/features/settings/settings.test.tsx` (lines 78–260) that render `/settings/integrations` and
  drive connection forms to `/settings/integrations/{app}/connection`, and the e2e paths in
  `frontend/e2e/settings.spec.ts:64,93,149`, `frontend/e2e/integrations.spec.ts:137`, `frontend/e2e/shell.spec.ts`,
  `frontend/e2e/readme-screenshots.spec.ts` — same assertions, new addresses; move the per-integration assertions of `IntegrationWebUrl.test.tsx`, `SpoolmanLabelFields.test.tsx`, `integrationState.test.tsx` to the new components without weakening them; e2e `frontend/e2e/integration-settings.spec.ts` (new)

**Interfaces:**
- Produces: `INTEGRATION_TABS: Record<IntegrationApp, readonly TabDef[]>` with `TabDef = { id: "connection" | "labels"; label: MessageDescriptor; component: () => JSX.Element }`;
  `firstTab(app): TabDef["id"]`; `ConnectionTab({ app })` (url, web_url where the app has one, secret(s), timeout,
  test button showing the outcome in words); `useUnsavedGuard(dirty: boolean)`.

- [ ] **Step 1: Write failing tests:** `/settings/integrations/grocy` redirects to `/grocy/connection`; unknown tab →
  first tab; unknown app → not-found; Snipe-IT and Paperless render no tab bar, Grocy and Spoolman render both tabs;
  breadcrumb `Settings › Integrations › Grocy › Labels`; back link "Open Grocy page" → `/integrations/grocy`;
  `blocks leaving with unsaved edits by every route change` (tab click, sidebar, breadcrumb, history back → in-page
  confirm with Stay/Discard; Stay keeps the edit, Discard navigates and drops it); moved fields keep their lock and
  sealed display. e2e: reload on `/settings/integrations/spoolman/labels` stays on Labels; phone width 390: tab bar
  scrolls, focused field and Save visible at 390×500.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** to mockups P2-2/P2-3/P2-4; TanStack Router `useBlocker` for the guard (no `confirm()`);
  `Integrations.tsx` keeps only what Task 7 reshapes into the overview.
- [ ] **Step 4: Run** changed Vitest files + the e2e spec → PASS; lint, typecheck, i18n.
- [ ] **Step 5: Commit** `feat(ui): one settings page per integration with a route per tab (#388)`.

### Task 7: The integrations overview

**Files:**
- Create: `frontend/src/features/settings/integrations/IntegrationsOverview.tsx`, `useIntegrationStatus.ts`
- Modify: `router.tsx` (`/settings/integrations` → overview), `Integrations.tsx` (removed or reduced to the Clients list it hosts today)
- Test: `IntegrationsOverview.test.tsx` (new)

**Interfaces:**
- Consumes: Task 3 status route; Task 5 `useRelativeTime` for "Last check".
- Produces: `useIntegrationStatus(refresh?: boolean)`.

- [ ] **Step 1: Write failing tests** for mockup P2-1: four tiles in registry order; state badge text per outcome;
  "Not set up" tile shows "Set up" → `/settings/integrations/{app}/connection`; Paperless tile shows "Not needed" for
  the web address; env-locked URL tile says so; a long `web_url` is one line with ellipsis and the full address in
  `title`; the Clients list renders below unchanged; a "Check now" action calls `?refresh=true`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS; lint, typecheck, i18n.
- [ ] **Step 5: Commit** `feat(ui): integrations overview with state per integration (#388)`.

### Task 8: Spoolman authentication on the Connection tab

**Files:**
- Create: `frontend/src/features/settings/integrations/SpoolmanAuthFields.tsx`
- Modify: `ConnectionTab.tsx` (renders it for Spoolman)
- Test: `SpoolmanAuthFields.test.tsx` (new)

**Interfaces:**
- Consumes: Task 1 keys, Task 3 `outcome`, Task 6 `ConnectionTab`.

- [ ] **Step 1: Write failing tests** for mockup P2-2 views `connection`, `header`, `denied`, `unreachable`, `locked`:
  segmented choice None/Basic auth/Key header writes `integrations.spoolman.auth_mode`; Basic shows Username and the
  sealed Password (Saved/Replace/Clear, value never in the DOM); Key header shows Header name and sealed Header value;
  a header name the backend rejects shows its 422 text at the field; test result texts "Connected", "Access denied —
  check username/password or key", "Not reachable" with the check time; env-locked fields read-only.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS; lint, typecheck, i18n.
- [ ] **Step 5: Commit** `feat(ui): Spoolman authentication on the connection tab (#172)`.

### Task 9: Item-list links

**Files:**
- Modify: `frontend/src/features/integrations/ItemList.tsx` (row link), `ItemList.test.tsx`
- Test: e2e `frontend/e2e/integration-settings.spec.ts` (link case) or the existing item-list e2e

**Interfaces:**
- Consumes: Task 4 `LookupHit.url`.

- [ ] **Step 1: Write failing tests** for mockup P2-6 (only Spoolman lists items today; the row component takes the
  app name so Grocy/Snipe-IT rows get the same link once P4 adds their search): a hit with `url` renders an icon link
  with accessible name "Open in Spoolman" (and "Open in Grocy" for a Grocy-app render of the component), `href === url`, `target="_blank"`, `rel="noopener noreferrer"`;
  a hit without `url` renders no link; a non-http(s) `url` renders no link (reuse `safeHref`); e2e checks `href`,
  `target`, `rel`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS; lint, typecheck, i18n.
- [ ] **Step 5: Commit** `feat(ui): item list rows open the item in its app (#243)`.

### Task 10: Docs and cleanup

**Files:**
- Modify: the user docs page for integrations (find under `docs/` by grepping "Settings › Integrations"), `README.md` env table for the five new `SPOOLMAN_*` variables if the README lists env variables, `CHANGELOG` is produced by release tooling (do not edit)
- Test: the docs link checker if the repo has one

- [ ] **Step 1:** grep the repo for "Settings › Integrations", `integration_secret_key`, "one page" promises and the old
  route; update every place this plan made stale (code-review-lenses rule 2b).
- [ ] **Step 2:** run the docs checks the repo defines (if any) → PASS.
- [ ] **Step 3: Commit** `docs: integration settings pages and Spoolman authentication (#388, #172)`.
