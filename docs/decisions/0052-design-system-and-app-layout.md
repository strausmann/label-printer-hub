<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0052 — One design system and one app layout: tokens, shell, wide-screen width, mobile rules

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D3, D12, D44
- **Applies to:** `frontend/src/design/tokens.css`, `tokens.ts`, `frontend/src/index.css`, `frontend/src/features/ui.ts` (`SECTION_WIDTH`), `frontend/src/shell/` (`AppShell`, `Sidebar`, `TabBar`, `TopBar`, `PhoneMenu`, `viewport.ts`), the settings, archive, cart and integration pages
- **Supersedes:** 0022
- **Related:** 0048 (the web UI stack), 0044 (progressive enhancement), 0046 (cart page), 0045 (generated types)

## Decision

**Tokens (D3, D12).**

1. Three layers: primitive values, semantic roles, use in components. The source is `frontend/src/design/tokens.css`; `tokens.ts` mirrors it, `tokens.test.ts` keeps both in step and checks contrast, `index.css` maps the roles onto Tailwind utilities. New screens use roles, never raw colours or pixel values. Changing a token value edits `tokens.css` and `tokens.ts` together.
2. Roles (light and dark): `bg`, `surface`, `sunken`, `line`, `line-strong`, `ink`, `ink-2`, `ink-3`, `accent` (amber), `accent-ink`, `accent-soft`, `link` (stamp blue), the state roles `ok`, `warn`, `bad`, and the special-purpose `cell-number`, `reserved-line`, `info-soft`. State is never carried by colour alone: text or an icon comes with it.
3. The light `ink-3` (`ink-500`) is dark enough for WCAG AA on the paper background (D12), and every text role meets AA on `bg` and `surface` in both themes. The values live only in `tokens.css`; `tokens.test.ts` checks the contrast, so a value change needs no new ADR.
4. Tape colours (`tape-white` … `tape-clear`) describe the loaded material and never mean state; clear tape has no colour, its swatch shows the surface through a dashed edge.
5. Type: Atkinson Hyperlegible for text, Atkinson Hyperlegible Mono (weight 600) for codes and IDs, both self-hosted. The type scale, the spacing grid, the radii and the focus ring (in the link colour) are token values in `tokens.css`, not part of this decision.
6. Light is the default; dark follows `prefers-color-scheme` unless the person chose a theme, stored as `data-theme` on the root element. Both themes are first-class: every screen is checked in both.

**App shell.**

7. One shell wraps every page. From 1024 px a fixed **sidebar** shows grouped navigation, hides entries of features that are off or beyond the key's scope, lists only configured integrations (none configured, no group) and shows a connection indicator. Below 1024 px a **tab bar** has five fixed slots: Overview, Printers, Scan (large, centre), Jobs, Sheets; Sheets is hidden while the feature is off and Scan stays in the centre. The active destination is shown by weight and a bar, not by colour alone.
8. A **top bar** sits above the content: the global search (from 1024 px a field with suggestions, below it a magnifier that opens a search dialog), Scan as a button from 1024 px, the notification centre (which also shows the hub's one-time notices from `GET /api/v1/notices`), the permanent cart icon (0046) and, from 1024 px, the about link, the theme switch and sign-out.
9. Below 1024 px the top bar starts with a **menu** that reaches every area, including those the tab bar leaves out (calibration, settings, integrations, printer administration). The mobile rules apply to the top bar and the menu.

**Width on large screens (D44).**

10. The shell centres the content at 1792 px at most (`max-w-[112rem]`).
11. A settings-style section sets its width once, on its container, with `SECTION_WIDTH` (`w-full max-w-4xl`). Every block inside (heading, intro, form card, list, empty state) fills it and shares its left and right edge; no block sets a maximum width of its own. Reading prose outside such sections stays `max-w-prose`.
12. Forms put related fields side by side from 640 px; a select with long options (the printer model) takes two thirds of the row; selects in grids are at least 14 rem wide.
13. The cart shows its rows and the Print panel side by side from 1280 px (between 1280 and 1535 px a row stacks the name above its controls); the sheet-archive list lines up with its filter card. Phones (below 640 px) are unchanged.

**Mobile.**

14. Form inputs use 16 px text (smaller makes iOS zoom). Touch targets are at least 44 px; the tab bar is 64 px high. Tappable elements disable the double-tap delay and the tap highlight, give a short press feedback (3 % scale, 120 ms) and cut animations under `prefers-reduced-motion`. The tab bar and full-height areas respect the safe-area inset and use dynamic viewport units.
15. The on-screen keyboard is part of every phone and tablet layout: the viewport meta tag carries `interactive-widget=resizes-content`; whatever must stay in sight is sized with `--vvh` and `--vv-top` (from `window.visualViewport`, `shell/viewport.ts`), never `vh`, `dvh` or `innerHeight`. A dialog is as tall as the visible area and scrolls inside; the focused field, its list and the main buttons stay in sight.

**Checking.**

16. The design skills are loaded before UI code is written and again at the end of the task. Playwright screenshots at 1280 and 390 px, light and dark, are review artifacts, not a pixel-diff gate. Behaviour is covered by component and end-to-end tests, contrast by the token test. A screen that breaks the 16 px / 44 px rules or works in one theme only is not finished.

## Context

The web UI needs one visual language and one layout, shared by every screen, usable on a phone at a label shelf and on a desktop. On a 1440 px screen or wider, forms, lists and the cart left most of the screen empty or stretched blocks to different widths, so the edges of one page did not line up.

## Rejected alternatives

- Tailwind's default palette: no theme roles, no tape colours, a generic look.
- A component library with its own theme: a second token system to reconcile, harder to meet the contrast and mobile rules.
- A pixel-diff gate on screenshots: turns red on every font or library update.
- A maximum width per block: each block ends on its own edge and the page looks ragged.

## Consequences

- A token value changes in `tokens.css` and `tokens.ts` without a new ADR; a change to a rule above is a new ADR.
- New screens inherit the section width and the shell; a page that needs another width says why in its code.
- The TypeScript copy of the tokens must be kept in step (the token test fails otherwise).

## Enforced by

- `frontend/src/design/tokens.test.ts`: "css custom properties equal tokens.ts", "dark values match under [data-theme=dark] and under the media query", "uses ink-500 #6B655A for the light ink-3 (D12)", "every text role meets WCAG AA on bg and surface in the light theme" and the dark one, "defines no external urls"
- `frontend/src/build.test.ts::test_no_external_font_urls`, "ships the self-hosted font files"
- `frontend/src/shell/TabBar.test.tsx` ("keeps Scan in the centre slot of five whether or not Sheets is shown"), `frontend/src/shell/Sidebar.test.tsx` (feature-gated entries, the integrations group), `frontend/src/shell/CartButton.test.tsx`
- `frontend/src/features/settings/sections.test.tsx`: "sets the content width once, on the section container", "does not cap the intro text on its own"
- `frontend/src/shell/viewport.test.tsx`; `frontend/e2e/short-viewport.spec.ts` (field, first option and main buttons stay in sight with a short viewport and a keyboard that covers only the visual viewport); `frontend/e2e/shell.spec.ts` (sidebar on desktop, tab bar at 390 px, phone menu)
- Not enforced: rules 11 to 13 beyond the section container (checked in review against the screenshots in `docs/designs/1.8.0/wide-layout/built/`), rule 14's touch-target size, rule 16.

## Revisit when

A second class of screen needs another width than the section width, or the contrast test fails for a role the design needs.

## References

- Supersedes ADR 0022, which holds the history.
- #255 (notification centre), #316 (cart icon), #319 (phone menu), #320 (global search), #486 (wide-screen width): https://github.com/strausmann/labelyard/issues/486
- Keyboard rule for contributors: `CONTRIBUTING.md`, "Web UI: the on-screen keyboard"
