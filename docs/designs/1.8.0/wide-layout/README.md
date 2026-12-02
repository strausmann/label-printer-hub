<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
# Wider content area on large screens (mockup, 1.8.0)

Before and after for the Settings › Printers add-printer form, three other settings sections (Integrations, Access keys, System), the Cart (also at 900 px) and the Sheet archive at 1440 px, 1920 px and 390 px.
"Now" is the running hub (built from `milestone/1.8.0`, e2e demo data). "Proposed" is the same hub with the layout rule below applied
in a throwaway working copy; no product code is part of this change.

## Cause

The app shell does not cap the content width: `frontend/src/shell/AppShell.tsx:38` gives `<main>` only padding (`p-4 lg:p-8`), so the content fills the space.
The narrowness comes from per-page caps and fixed columns:

- `frontend/src/features/settings/PrinterForm.tsx:159` form `max-w-xl` (36 rem); `:177` Driver/Model in two equal columns, so the model name is cut off
- `frontend/src/features/settings/SectionForm.tsx:33`, `Integrations.tsx:133`, `AccessKeys.tsx:74,230`, `System.tsx:33`: also `max-w-xl`
- `frontend/src/features/lookup/CartPage.tsx:232` Print panel `max-w-md`, while the item rows above it run the full width, so Copies and Remove sit far from the name
- `frontend/src/features/archive/ArchivePage.tsx:263` list column fixed at `22rem`, the detail column stays empty; `:284`/`:309` filter selects shrink to about 140 px
- `frontend/src/features/archive/TypeForm.tsx:295`, `ArchivePage.tsx:108`: `max-w-2xl`
- `frontend/src/features/settings/Printers.tsx:42` printer rows are one full-width column

### Why the card and the list did not end on the same edge

A settings section is built by `Section` (`frontend/src/features/settings/sections.tsx:13`), which sets no width. Each block caps itself:
the form card has `max-w-xl` (`PrinterForm.tsx:159`; `max-w-4xl` in the first mockup), the intro text `max-w-prose` (`sections.tsx:16`), the list has no cap (`Printers.tsx:42`).
Measured at 1440 px: form 544-1084, list 544-1408 (now); form 544-1384, list rows 544-1408 in the first mockup, because only the list had been widened.
The same pattern is in the other sections: `SectionForm.tsx:33`, `AccessKeys.tsx:74,230`, `System.tsx:33,68`, `Integrations.tsx:129,133`, `GrocyLabelSettings.tsx:133,159,236,241,294`.
Cart: below 1280 px the Print panel has `max-w-md` (`CartPage.tsx:232`) while the rows fill the width (right edges 436 and 884 at 900 px).
Sheet archive: the list has `lg:p-1` inside its scroll area (`ArchivePage.tsx:362`), which pulls the rows 4 px in from the filter card (rows 292-614, card 288-618).

## Proposed rule

0. One width per container, set once: every block of a settings section (heading, intro, form card, list, empty state) shares the same left and right edge. The width is set on the section container (`Section`, `max-w-4xl`), never on a block inside it; blocks fill it (no own `max-w-*`). Same for the cart (rows and Print panel fill the same container) and the archive (list and filter card share one column edge; the padding for focus rings is cancelled with a negative margin).
1. Shell: one wrapper around the page content, `max-w-[112rem]` (1792 px), centred. Below that the content fills the width; gutters stay 16 px on phones and 32 px from 1024 px.
2. Forms: `max-w-4xl` (56 rem) instead of 36 rem. Related fields share a row (Name + Slug, Host + Port, timeout + switch); switches, hints and the action row use the full width.
3. Selects with long option text (Model) get two thirds of their row or the whole row. Selects in a grid are at least 14 rem wide.
4. Work screens (Cart, Sheet archive) are a main column plus a side panel (Cart: 28 rem Print panel from 1280 px; archive list `clamp(22rem, 24vw, 30rem)`); a panel is never left alone with an empty right side.
5. Lists inside a settings section stay one column at the section width, so they end on the same edge as the card above them.
6. Running text outside a section (empty states, help pages) stays at `max-w-prose`. Inside a settings section the intro follows the section width (about 100 characters per line at 15 px); if that reads too long, narrow the whole section to `max-w-3xl`, not the intro alone.
7. Phones (below 640 px) do not change: one column, 16 px gutter, 16 px text, 44 px targets, and the on-screen keyboard rule stays as it is. The proposal adds no fixed or viewport-height-based element.
