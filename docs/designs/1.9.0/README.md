<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# Design mockups for release 1.9.0, part P2

Review page for the 1.9.0 P2 mockups: Settings › Integrations as an overview with one page per integration (#388, #172), Recent jobs with a time (#470) and item-list links to the source app (rest of #243). Each mockup is a static, self-contained HTML page (open it in a browser, or add `?theme=dark` / `?view=<name>`). They use the app's real tokens (copied from `frontend/src/design/tokens.css`, fonts from `@fontsource`). All names, printers and addresses are invented (`*.example.invalid`); times are demo values, "now" being Sat 12 Dec 2026, 14:40. UI copy is English, the app's source language; German comes through the translations.

Screenshots are quantized PNGs (the 390 px ones at 1x) in `png/`, named `<page>[-<view>]-<1280|390>-<light|dark>.png`. Views with a text field also have a `-390x500-light.png` shot that simulates the open on-screen keyboard: the focused field stays in view, the tab bar gives way and the action bar (Test connection, Save) stays above the keyboard.

Rebuild: `cd frontend && pnpm install`, then `node ../docs/designs/1.9.0/src/build.mjs`, `node ../docs/designs/1.9.0/src/shoot.mjs` and `python3 -I ../docs/designs/1.9.0/src/quantize.py`. Check for private data with `sh docs/designs/1.9.0/src/leakcheck.sh` (prints nothing when clean).

## Decisions behind the mockups

- Routes: `/settings/integrations` (overview) and `/settings/integrations/<app>/<tab>`, for example `/settings/integrations/spoolman/connection` and `/settings/integrations/grocy/labels`. The breadcrumb shows the path: Settings › Integrations › Spoolman › Connection.
- An integration shows only tabs that have content now: Snipe-IT Connection; Grocy Connection, Labels; Spoolman Connection, Labels; Paperless Connection. No empty "coming soon" tabs.
- Existing settings move without change in behaviour. One visible change: the Spoolman label fields, folded away on the old long page, are open on their own Labels tab.
- Single-tab pages show no tab bar (P2-4).
- The work page `/integrations/<app>` and the settings page link to each other: "Open Spoolman page" on the settings page, "Settings" (admin only) on the work page (#388).
- Leaving a tab with unsaved edits asks first, inside the page (view `unsaved` in P2-2): Keep editing, Save and leave, Discard changes.
- Phone: the Settings section navigation and the tab bar scroll sideways (`overflow-x: auto`, no wrapping), so more tabs fit later; with the keyboard open the focused field and the action bar stay visible.
- Time format (P2-5), one helper for the Overview and the Jobs list: under a minute `Just now`; under an hour `5 min ago`; today `2 h ago`; yesterday `Yesterday 14:02`; this year `8 Dec, 17:05`; an earlier year adds it, `30 Dec 2025, 16:20`. German view: `vor 5 Min.`, `Gestern 14:02`, `8.12. 17:05`, `30.12.2025 16:20`. The full time is in `title` and `datetime`. The Jobs list today uses `formatTime` in `frontend/src/features/jobs/model.ts` (absolute, short date and time); it would take the same helper so both pages agree.

## P2-1 Integrations overview

Settings › Integrations is now an overview: one tile per integration with its state (Connected, Access denied, Not reachable, Not set up), the time of the last check, whether a public web address is set, and a Settings link. Views: `default` (mixed states), `fresh` (nothing set up), `locked` (one address set by an environment variable). The Clients list moves here unchanged.
[![P2-1 Integrations overview, 1280 px, light](png/p2-01-integrations-overview-1280-light.png)](png/p2-01-integrations-overview-1280-light.png)
Links: [page](./p2-01-integrations-overview.html), [1280 dark](png/p2-01-integrations-overview-1280-dark.png), [390 dark](png/p2-01-integrations-overview-390-dark.png), [390 light](png/p2-01-integrations-overview-390-light.png), [fresh 1280 dark](png/p2-01-integrations-overview-fresh-1280-dark.png), [fresh 1280 light](png/p2-01-integrations-overview-fresh-1280-light.png), [fresh 390 dark](png/p2-01-integrations-overview-fresh-390-dark.png), [fresh 390 light](png/p2-01-integrations-overview-fresh-390-light.png), [locked 1280 dark](png/p2-01-integrations-overview-locked-1280-dark.png), [locked 1280 light](png/p2-01-integrations-overview-locked-1280-light.png), [locked 390 dark](png/p2-01-integrations-overview-locked-390-dark.png), [locked 390 light](png/p2-01-integrations-overview-locked-390-light.png)

## P2-2 Spoolman page

One page with the tabs Connection and Labels (route per tab, breadcrumb, link to the work page "Open Spoolman page"). New authentication choice (#172): None, Basic auth (username, sealed password) or Key header (free header name, sealed value). The connection test says Connected, Access denied — check username/password or key, or Not reachable, with the time of the check. Views: `connection`, `header`, `denied`, `unreachable`, `labels` (the moved label fields), `locked` (API URL set by an environment variable), `unsaved` (in-page confirm when leaving a tab with edits).
[![P2-2 Spoolman page, 1280 px, light](png/p2-02-spoolman-connection-1280-light.png)](png/p2-02-spoolman-connection-1280-light.png)
Links: [page](./p2-02-spoolman.html), [connection 1280 dark](png/p2-02-spoolman-connection-1280-dark.png), [connection 390 dark](png/p2-02-spoolman-connection-390-dark.png), [connection 390 light](png/p2-02-spoolman-connection-390-light.png), [connection 390x500 light](png/p2-02-spoolman-connection-390x500-light.png), [denied 1280 dark](png/p2-02-spoolman-denied-1280-dark.png), [denied 1280 light](png/p2-02-spoolman-denied-1280-light.png), [denied 390 dark](png/p2-02-spoolman-denied-390-dark.png), [denied 390 light](png/p2-02-spoolman-denied-390-light.png), [denied 390x500 light](png/p2-02-spoolman-denied-390x500-light.png), [header 1280 dark](png/p2-02-spoolman-header-1280-dark.png), [header 1280 light](png/p2-02-spoolman-header-1280-light.png), [header 390 dark](png/p2-02-spoolman-header-390-dark.png), [header 390 light](png/p2-02-spoolman-header-390-light.png), [header 390x500 light](png/p2-02-spoolman-header-390x500-light.png), [labels 1280 dark](png/p2-02-spoolman-labels-1280-dark.png), [labels 1280 light](png/p2-02-spoolman-labels-1280-light.png), [labels 390 dark](png/p2-02-spoolman-labels-390-dark.png), [labels 390 light](png/p2-02-spoolman-labels-390-light.png), [labels 390x500 light](png/p2-02-spoolman-labels-390x500-light.png), [locked 1280 dark](png/p2-02-spoolman-locked-1280-dark.png), [locked 1280 light](png/p2-02-spoolman-locked-1280-light.png), [locked 390 dark](png/p2-02-spoolman-locked-390-dark.png), [locked 390 light](png/p2-02-spoolman-locked-390-light.png), [locked 390x500 light](png/p2-02-spoolman-locked-390x500-light.png), [unreachable 1280 dark](png/p2-02-spoolman-unreachable-1280-dark.png), [unreachable 1280 light](png/p2-02-spoolman-unreachable-1280-light.png), [unreachable 390 dark](png/p2-02-spoolman-unreachable-390-dark.png), [unreachable 390 light](png/p2-02-spoolman-unreachable-390-light.png), [unreachable 390x500 light](png/p2-02-spoolman-unreachable-390x500-light.png), [unsaved 1280 dark](png/p2-02-spoolman-unsaved-1280-dark.png), [unsaved 1280 light](png/p2-02-spoolman-unsaved-1280-light.png), [unsaved 390 dark](png/p2-02-spoolman-unsaved-390-dark.png), [unsaved 390 light](png/p2-02-spoolman-unsaved-390-light.png)

## P2-3 Grocy page

Tabs Connection and Labels; Labels is the existing Grocy label settings and the config.php lines, moved unchanged.
[![P2-3 Grocy page, 1280 px, light](png/p2-03-grocy-connection-1280-light.png)](png/p2-03-grocy-connection-1280-light.png)
Links: [page](./p2-03-grocy.html), [connection 1280 dark](png/p2-03-grocy-connection-1280-dark.png), [connection 390 dark](png/p2-03-grocy-connection-390-dark.png), [connection 390 light](png/p2-03-grocy-connection-390-light.png), [connection 390x500 light](png/p2-03-grocy-connection-390x500-light.png), [labels 1280 dark](png/p2-03-grocy-labels-1280-dark.png), [labels 1280 light](png/p2-03-grocy-labels-1280-light.png), [labels 390 dark](png/p2-03-grocy-labels-390-dark.png), [labels 390 light](png/p2-03-grocy-labels-390-light.png)

## P2-4 Snipe-IT page (one tab)

A page with a single tab. Decision: no tab bar is shown (a lone tab does nothing and hints at tabs that do not exist); the breadcrumb still ends in Connection and the route keeps `/connection`, so every integration has the same addresses and adding a tab later breaks no link. Paperless looks the same.
[![P2-4 Snipe-IT page (one tab), 1280 px, light](png/p2-04-snipeit-connection-1280-light.png)](png/p2-04-snipeit-connection-1280-light.png)
Links: [page](./p2-04-snipeit.html), [connection 1280 dark](png/p2-04-snipeit-connection-1280-dark.png), [connection 390 dark](png/p2-04-snipeit-connection-390-dark.png), [connection 390 light](png/p2-04-snipeit-connection-390-light.png), [connection 390x500 light](png/p2-04-snipeit-connection-390x500-light.png)

## P2-5 Recent jobs with time (#470)

Overview, Recent jobs: each row shows when the job was made next to the printer. View `hover` draws the full time that the browser tooltip shows.
[![P2-5 Recent jobs with time (#470), 1280 px, light](png/p2-05-recent-jobs-time-1280-light.png)](png/p2-05-recent-jobs-time-1280-light.png)
Links: [page](./p2-05-recent-jobs-time.html), [1280 dark](png/p2-05-recent-jobs-time-1280-dark.png), [390 dark](png/p2-05-recent-jobs-time-390-dark.png), [390 light](png/p2-05-recent-jobs-time-390-light.png), [hover 1280 dark](png/p2-05-recent-jobs-time-hover-1280-dark.png), [hover 1280 light](png/p2-05-recent-jobs-time-hover-1280-light.png), [hover 390 dark](png/p2-05-recent-jobs-time-hover-390-dark.png), [hover 390 light](png/p2-05-recent-jobs-time-hover-390-light.png)

## P2-6 Item list: Open in the source app (#243)

Item rows on an integration's work page get an external-link button that opens the item in Grocy, Snipe-IT or Spoolman in a new tab. No public web address, no link (view `no-address`, with a hint for admins). View `spools`: Spoolman rows with swatches and a long name. The page also links to the integration's settings (#388).
[![P2-6 Item list: Open in the source app (#243), 1280 px, light](png/p2-06-item-list-links-1280-light.png)](png/p2-06-item-list-links-1280-light.png)
Links: [page](./p2-06-item-list-links.html), [1280 dark](png/p2-06-item-list-links-1280-dark.png), [390 dark](png/p2-06-item-list-links-390-dark.png), [390 light](png/p2-06-item-list-links-390-light.png), [390x500 light](png/p2-06-item-list-links-390x500-light.png), [no address 1280 dark](png/p2-06-item-list-links-no-address-1280-dark.png), [no address 1280 light](png/p2-06-item-list-links-no-address-1280-light.png), [no address 390 dark](png/p2-06-item-list-links-no-address-390-dark.png), [no address 390 light](png/p2-06-item-list-links-no-address-390-light.png), [no address 390x500 light](png/p2-06-item-list-links-no-address-390x500-light.png), [spools 1280 dark](png/p2-06-item-list-links-spools-1280-dark.png), [spools 1280 light](png/p2-06-item-list-links-spools-1280-light.png), [spools 390 dark](png/p2-06-item-list-links-spools-390-dark.png), [spools 390 light](png/p2-06-item-list-links-spools-390-light.png), [spools 390x500 light](png/p2-06-item-list-links-spools-390x500-light.png)
