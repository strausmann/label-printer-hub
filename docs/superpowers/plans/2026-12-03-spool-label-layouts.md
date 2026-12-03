<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Spool label layouts Classic and Tower (#493) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Two spool label layouts, Classic (Q1) and Tower (H1), replace the swatch-style spool label of #346 on every medium (P-touch, QL DK, sheet cell). Old `spool_swatch` values stay accepted and render as Classic (ADR 0051). The UI offers only the new types.

**Geometry reference:** `docs/designs/1.8.0/spool-label-layouts/mockups.html` — `LAND[0]` (Q1), `PORT[0]` (H1), `fitLines()`/`lines()` (one font size for the block, lines dropped from the bottom below the minimum size, vertical centring), `ACROSS` (QL portrait).

## Where things live today (investigated 2026-12-03)

- **One** spool content type exists: `ContentType.SPOOL_SWATCH = "spool_swatch"` (`backend/app/schemas/content_type.py`), data in `LabelData.swatch: SpoolSwatch` (`app/schemas/spool_swatch.py`), required fields `("qr_payload", "swatch")` (`layout_engine.REQUIRED_FIELDS`). `has_qr()` special-cases it.
- Renderer: package `app/services/spool_swatch/` (~2000 lines: `text`, `font`, `metrics`, `layout` tiers, `draw`). Tape: `render_tape_swatch` via `LayoutEngine.render` (dispatched before `resolve_layout`), table `SWATCH_TAPES` (QL 29/38/50/54/62 only, own direction per width, fixed 300 dpi). Sheet: `app/sheets/cell_render.py::_swatch_cell` (tier from the box in hmm), `sheets/print_service.py` (preview cell ~l.747, tier/QR check ~l.1412), `sheets/cell_label.py::summary_of`.
- Special cases keyed on the type: `services/print_service.py` (`_resolve_layout_for`, `swatch_for_batch`, `SpoolLabelOnlyTapeError` preflight), `services/render_check.py` (`validate_layout`, `unsupported_tape` text), `services/ql_layout.py:466`, `cell_render._MAPPED_WITHOUT_QR`.
- **P-touch never carries a spool label today** (`TAPE_GEOMETRY` keys 4, 6, 9, 12, 18, 24 at 180 dpi, plus 62 and 102; `SWATCH_TAPES` has none of them). 102 mm is not in `SWATCH_TAPES` either. Tower on P-touch and Classic on P-touch/102 mm are therefore new surface, not a re-skin.
- Data: `SpoolSwatch` has `vendor`, `title` (material **or** filament name, depending on setting `integrations.spoolman.label.title_source`), `color_name`, `nozzle_c` (a **range** pair), `bed_c`, `spool_id`. It has **no colour code and no dedicated material field**. Filled by `integrations/spoolman/swatch.py::build_swatch`.
- Frontend: `features/lookup/apps.ts` (`SPOOL_SWATCH`, `contentTypesFor`, `defaultContentTypeFor`, `SWATCH_TAPE_MM`, `useContentTypeLabel`), `ItemView.tsx`, `ItemList.tsx`, `CartPage.tsx` (`allSwatch`), `ItemPreview.tsx`, `lookup/api.ts` (swatch request, layout ignored), `lookup/cart.ts` (layout options dropped), `sheets/CellPanel.tsx`, `sheets/cellRecord.tsx` (`drawsQr`), `api/schema.gen.ts` (generated, `npm run gen:api` in `frontend/`).
- Tests (20 files mention the swatch): `tests/unit/services/test_spool_swatch_{drawing,layout,metrics,tapes,text}.py`, `test_print_queue_swatch_rerender.py`, `tests/unit/sheets/test_cell_render_swatch.py`, `tests/integration/api/test_spool_swatch_preview.py`, `tests/unit/schemas/test_{spool_swatch,content_type}.py`, `tests/unit/integrations/test_spoolman_swatch.py`, `tests/helpers/spool_swatch.py`, `tests/fixtures/spool_swatch/drawn_widths.json`, `tests/fixtures/models_1_7_1.py` (inlines the content type literal: do **not** change it, it is the 1.7.1 contract). Frontend: `apps.test.ts`, `ItemView.test.tsx`, `cart.test.tsx`, `CartPage.test.tsx`, `ItemList.test.tsx`, `swatchRequest.test.tsx`, `CellPanel.test.tsx`. e2e: `readme-screenshots.spec.ts` (`spool-label`, `spool-list`), `lookup.spec.ts`.
- QR decode in tests: **`zxing-cpp==3.1.1` is already a dev dependency** (`pyproject.toml`), helper `backend/tests/helpers/qr_decode.py::decode_qr(png_bytes)`. No new dependency.
- `QL tape across/along` machinery for other types: `services/ql_layout.py` (`ACROSS_TAPES_MM` = 62, 102; `ALONG_TAPES_MM`; `ACROSS_MAX_LENGTH_PX` = 50 mm). Tape length limit check: `TapeLabelTooLongError` / `check_label_lengths` on the backends.
- Docs: `website/src/content/docs/integrations/spoolman.mdx` ("Spool label" section, DK table, sample image `website/src/assets/spoolman/spoolman-swatch-samples.png`) and `…/de/integrations/spoolman.mdx`; `docs/designs/1.8.0/spool-label-layouts/` (mockups, stays). Upgrade notes: `website/src/content/docs/admin/upgrades/` (en + de).

## Decisions of this plan (to confirm, see open questions)

1. New enum members `spool_classic` and `spool_tower`. `spool_swatch` **stays an enum member** (the OpenAPI document allowed it, ADR 0051 item 8), marked deprecated in its description, and means Classic. One function `canonical(content_type)` in `schemas/content_type.py` maps it; every consumer calls it at its entry (engine, sheet renderer, `check_required`, preview, `summary_of`, queue re-render). Stored jobs keep their value; no migration.
2. Data model: `SpoolSwatch` only **grows** (additive, defaults): `material: str | None` and `color_code: str | None`. The renderer ignores every other field (vendor, drying, footer … stay in the payload for old clients and stored jobs, are simply not drawn). The old renderer package is removed except `font.py` (moved with its tests).
3. Block lines, in this order, each missing value drops its line (and the line's slot):
   `vendor` (bold) · `color_name` plus ` (code)` when `color_code` (bold) · `#<spool_id> - <material>` (bold, material omitted with its ` - ` when absent) · `ET: <t> °C` · `BT: <t> °C`.
4. New package `backend/app/services/spool_label/` with the pure geometry (mm) shared by all media, and thin per-medium drawing.

## Task 0: Preparation

- [ ] `git pull`; `cd backend && uv sync` (or the repo's usual install); `npm install --no-save` in the repo root (commitlint hook).
- [ ] Baseline: `cd backend && pytest tests/unit/services tests/unit/sheets -q -k "swatch or spool"` and note the count **with the commit SHA**.

## Task 1: Data — `material` and `color_code` (additive)

**Files:** `app/schemas/spool_swatch.py`, `app/integrations/spoolman/swatch.py`, `app/integrations/spoolman/plugin.py`, settings registry for one new key, `tests/unit/schemas/test_spool_swatch.py`, `tests/unit/integrations/test_spoolman_swatch.py`.

- `SpoolSwatch.material: _Text | None = None`, `SpoolSwatch.color_code: _Text | None = None` (same bounds as `vendor`).
- `build_swatch(...)`: `material` always from `filament.material` regardless of `title_source`; `color_code` read from the Spoolman extra field named by a new setting `integrations.spoolman.label.color_code_key` (default empty = no code; open question 2). Failure semantics as every other field: a bad field drops only its row, never raises.
- Tests (names → assertion):
  - `test_swatch_accepts_material_and_color_code_and_defaults_none` → both fields round-trip, old payload without them validates.
  - `test_build_swatch_material_ignores_title_source` → `title_source="name"` still yields `material == "PETG-CF"`.
  - `test_build_swatch_color_code_from_configured_extra_key` / `_missing_key_gives_none` / `_garbage_value_drops_only_the_code`.
- Counter-test: make `material` follow `title_source`, `…ignores_title_source` must go red.
- Verify: `pytest tests/unit/schemas/test_spool_swatch.py tests/unit/integrations/test_spoolman_swatch.py -q`.

## Task 2: Content types and the alias

**Files:** `app/schemas/content_type.py`, `app/services/layout_engine.py` (`REQUIRED_FIELDS`, entry), `app/services/render_check.py`, `app/sheets/cell_label.py`, `app/sheets/cell_render.py`, `app/sheets/print_service.py`, `app/services/print_queue.py` (re-render), `tests/unit/schemas/test_content_type.py`.

- Add `SPOOL_CLASSIC = "spool_classic"`, `SPOOL_TOWER = "spool_tower"`; keep `SPOOL_SWATCH`, docstring "Deprecated alias of `spool_classic`".
- `def canonical(content_type: ContentType) -> ContentType`: `SPOOL_SWATCH → SPOOL_CLASSIC`, identity otherwise. `def is_spool_label(ct) -> bool` (any of the three). `has_qr` true for all three.
- `REQUIRED_FIELDS`: the two new types `("qr_payload", "swatch")`; `SPOOL_SWATCH` unchanged.
- Replace every `is ContentType.SPOOL_SWATCH` branch listed above by `is_spool_label(...)` / `canonical(...)`. No branch may remain that treats the old value differently.
- Tests:
  - `test_spool_swatch_value_is_still_a_content_type` → `ContentType("spool_swatch")` valid; a `PrintRequest` JSON with it parses.
  - `test_canonical_maps_only_the_old_value` → `{spool_swatch: spool_classic, spool_classic: spool_classic, spool_tower: spool_tower, qr_two_lines: qr_two_lines}`.
  - `test_old_value_renders_pixel_identical_to_classic` (in Task 3/4 test modules) → same image bytes for `spool_swatch` and `spool_classic`, per medium.
  - `test_every_content_type_member_is_handled` → iterate the enum; each member is either routed by the engine or raises the documented error (guards a forgotten member).
- Counter-test: drop the `canonical()` call in the engine, the pixel-identity test must go red.
- Verify: `pytest tests/unit/schemas/test_content_type.py -q`.

## Task 3: Classic renderer (all media)

**Files (new):** `app/services/spool_label/{__init__,lines,classic,draw}.py`; `font.py` moved from `spool_swatch/` (keep Atkinson Hyperlegible Next — open question 5, mockup uses IBM Plex Sans Condensed); changed: `layout_engine.py`, `sheets/cell_render.py`.

Signatures (decisions, bodies are the implementer's):

- `lines.py`: `SpoolLine(text: str, bold: bool)`; `spool_lines(swatch: SpoolSwatch) -> tuple[SpoolLine, ...]` (decision 3 above; ET formatting open question 3); `fit_block(lines, height_mm, max_size_mm, min_size_mm) -> tuple[tuple[SpoolLine, ...], float]` — a port of `fitLines`: line height 1.25 × size, drop lines from the **bottom** until `size >= min_size`, return the kept lines and **one** size.
- `classic.py`: `classic_geometry(box_w_mm, box_h_mm) -> ClassicGeometry(qr_box, text_box)` with `p = max(0.8, 0.07 * h)`, QR edge `q = h - 2p` at `(p, p)`, text left `x = p + q + 1.4p`, text width `w - x - p`, max font size `0.17 * h`, minimum font size **1.6 mm** (mockup values; the README states "no font below 1.5 mm" for the measured set, so 1.5 for Tower).
- `draw.py`: `render_spool_label(swatch, qr_payload, kind, box_w_px, box_h_px, dpi) -> tuple[Image.Image, bool]` (bool: truncated); QR via the existing `build_box_qr`/`swatch_symbol` approach with whole-pixel modules and quiet zone inside the QR box; text via `font.draw_glyphs`/`text_mm`; a line wider than the text width is cut with an ellipsis **after** the block size was chosen (never shrinks one line alone: one size for the block).
- Media wiring:
  - **QL DK:** `LayoutEngine.render` dispatches `is_spool_label` before `resolve_layout`. 62 and 102 mm: Classic printed across (image `printable_px` wide, length = Classic height). Other `SWATCH_TAPES` widths: see open question 1; until answered keep their current direction table and draw Classic in it.
  - **P-touch:** Classic landscape on 18 and 24 mm and also on 12 mm and below if it passes the min-font rule (open question 4); length = what the content needs, never above the tape length limit (`TapeLabelTooLongError` path unchanged); drawn at 180 dpi via `TAPE_GEOMETRY.printable_px`.
  - **Sheet:** `_swatch_cell` becomes `_spool_cell`: box in mm → `render_spool_label` at the job's dpi; the preview and the "does the QR fit" check in `sheets/print_service.py` call the same geometry function (`classic_geometry` / `tower_geometry`) instead of the old tiers, so check and drawing cannot disagree.
- Tests (`tests/unit/services/test_spool_label_classic.py`, `tests/unit/sheets/test_cell_render_spool_label.py`):
  - `test_classic_block_has_one_font_size_and_bold_first_three_lines` → measured glyph heights of lines 1–5 equal except bold weight; lines 1–3 are bold.
  - `test_classic_missing_values_drop_their_line` (param: no colour code, no material, no BT, no vendor) → rendered line count and texts.
  - `test_classic_drops_lines_from_the_bottom_when_room_is_short` → in a 9 mm-high box `BT` goes first, then `ET`; vendor never before the others.
  - `test_classic_qr_decodes_to_payload_on_every_medium` (param: pt24, ql62, ql102, sheet 63.5 × 38.1, smallest supported width) → `decode_qr(png) == [payload]`.
  - `test_classic_qr_has_full_printable_height` → QR box height == box height − 2p within one module.
  - `test_no_ink_outside_label_and_text_clear_of_qr` → per medium and per sample (three samples of the mockup: Bambu Black without code, Bambu Indigo Blue with code, Prusament with 3-digit id): ink bbox inside the image margin; ink columns between QR box right edge and text left edge are empty (the quiet zone is respected); text bboxes of different lines do not overlap.
  - `test_old_swatch_value_renders_as_classic` → byte-equal PNG.
  - `test_tape_label_length_follows_content_and_respects_limit` → length grows with more lines, never exceeds the backend limit.
- Counter-tests (each run once against the unfixed state, result reported): (a) shift text x into the QR box → `…clear_of_qr` red; (b) set the QR quiet zone to 0 → the decode test red on at least one medium (if it stays green the decode test proves nothing: report it); (c) draw line 5 outside the block → "one font size" red.
- Verify: `pytest tests/unit/services/test_spool_label_classic.py tests/unit/sheets/test_cell_render_spool_label.py -q`.

## Task 4: Tower renderer (all media except 12 mm and narrower)

**Files:** `app/services/spool_label/tower.py` (+ `draw.py` reuse), `layout_engine.py`, `sheets/cell_render.py`, `services/print_service.py`, `services/render_check.py`.

- `tower_geometry(box_w_mm, box_h_mm) -> TowerGeometry(qr_box, text_box)`: `p = max(0.8, 0.07 * w)`, `q = min(w - 2p, 0.7 * w)`, QR centred at `(w - q)/2, p`; text centred in the box below (`y = 2p + q`, height `h - q - 3p`), width `w - 2p`, max size `0.11 * w`, min **1.5 mm**, anchor middle.
- `tower_length_mm(width_mm, lines) -> float` (P-touch): `3p + q + n_lines * 0.11 * w * 1.25` (mockup `len(w)`); 24 mm tape → about 39 mm total with the 18 mm print height as `w` — assert the number in a test; if the mockup formula gives another number than 39 mm for the printable width, the test pins the issue's 39 mm and the formula is corrected, not the test.
- Media:
  - **P-touch:** width = tape printable height as `w`, length = `tower_length_mm`; offered on 18 and 24 mm; **refused on 12 mm and narrower** with a new `UnsupportedLayoutForTapeError`-style 409 reusing the existing unsupported-tape error shape and code (`unsupported_tape`, details `{tape_mm, layout: "spool_tower"}`); `render_check` gives the per-item verdict, the cart shows it.
  - **QL DK 62/102:** printed across: image `printable_px` wide (the tape width is the label's height in the sense of the mockup, i.e. the tower is turned 90° so the QR is at the start of the feed direction); label **length** = `min(tower_length, tape width mm)`, ≈ 39 mm on 62 mm; text lines that do not fit that length drop from the bottom (the `ACROSS` rule of the mockup), never a longer label. Explicit decision: "never longer than the tape is wide" is a hard `min(...)`.
  - **Sheet:** content drawn as Tower in a box of `(cell_h, cell_w)` and the image turned 90° into the cell (the mockup `sheet` entry `port:[63.5, 38.1]`; turn direction: counter-clockwise, text reads upward — open question 6).
- Tests (`test_spool_label_tower.py`):
  - `test_tower_qr_top_centred_and_text_centred_below` → QR centre x == label centre x (±1 px); every text line's ink centre x == label centre ±1 px; QR bottom above first text ink.
  - `test_tower_p_touch_24mm_length_is_about_39mm_with_five_lines` → 39 mm ±1; fewer lines → shorter.
  - `test_tower_refused_on_12mm_and_narrower` → 4, 6, 9, 12 give the 409 shape; 18 and 24 render.
  - `test_tower_ql62_is_across_and_never_longer_than_the_tape_is_wide` / `…ql102…` → image width == printable px, image length in mm ≤ tape width in mm and ≈ 39 mm on 62 mm; with a long text the length does not grow, lines drop.
  - `test_tower_sheet_cell_is_turned_90_degrees` → render the unturned Tower and compare with the cell image rotated back: equal.
  - `test_tower_qr_decodes_on_every_medium` (pt18, pt24, ql62, ql102, sheet) → `decode_qr == [payload]`; for QL across and the sheet the QR is decoded in the **printed** orientation (rotated back where the backend turns it).
  - `test_tower_no_ink_outside_label_and_no_text_over_qr` (as Classic).
  - `test_render_check_flags_tower_on_12mm_per_item` and `test_cart_with_tower_and_other_labels_on_ql62_prints_each_in_its_own_direction` (the old `spool_label_only` verdict logic is replaced: with Classic/Tower on 62/102 every other label type still prints there, no "only the spool label" text for those widths).
- Counter-tests: remove `min(…, tape width)` → the length test red; centre the text on the label instead of the text box → the centring test red (report if not).
- Verify: `pytest tests/unit/services/test_spool_label_tower.py tests/unit/services/test_render_check.py -q`.

## Task 5: Remove the old renderer

**Files:** delete `app/services/spool_swatch/{text,metrics,layout,draw}.py` and their tests; keep `schemas/spool_swatch.py` and `integrations/spoolman/swatch.py`; remove `SWATCH_TAPES` users (`SpoolLabelOnlyTapeError` and its preflight, `render_check` spool-only text, `print_service` swatch branches) or re-point them to the new tables; update `tests/helpers/spool_swatch.py`, `tests/fixtures/spool_swatch/drawn_widths.json` (regenerate or delete with a reason).

- Acceptance: `grep -rn "spool_swatch\.\(layout\|metrics\|draw\|text\)\|SWATCH_TAPES\|swatch_tier\|SHEET_METRICS" backend/app` empty; the only remaining `SPOOL_SWATCH` uses are the enum member, `canonical()` and tests of the alias.
- Settings keys that only fed removed rows (drying, pressure advance, flow ratio, footer) stay registered (they fill `SpoolSwatch` for old clients) but the settings page text is corrected (Task 8). Do not delete settings in this issue.
- Verify: `pytest backend/tests -q -x` (full suite, after merge of all tasks; first suspect cross-file state if a foreign test fails, see `test-coverage-pflicht`), `ruff check`, `mypy`.

## Task 6: OpenAPI and generated types

- [ ] Regenerate with the repo generator: `cd frontend && npm run gen:api` (runs `backend/scripts/export_openapi.py`), commit `frontend/src/api/schema.gen.ts` (+ `openapi.json` if tracked).
- Test: `tests/api/test_openapi_completeness.py` must pass; add `test_content_type_enum_lists_old_and_new_values` → the `ContentType` schema enum contains `spool_swatch`, `spool_classic`, `spool_tower`; `test_spool_swatch_description_says_deprecated`.
- Contract guard: `tests/fixtures/models_1_7_1.py` untouched; `test_payloads_readable_by_1_7_1` (find the exact module name: it is the test using that fixture) stays green. **Downgrade note:** a stored job with `spool_classic` or `spool_tower` is not readable by 1.7.1 (its `ContentType` literal has no such member). Decide in the upgrade note (open question 7): either new jobs are stored under the old value when the label is Classic, or the way back (ADR 0034) lists them. Plan recommends the second plus a test of what the way back does with them.

## Task 7: Frontend offers only the new types

**Files:** `features/lookup/apps.ts`, `ItemView.tsx`, `ItemList.tsx`, `CartPage.tsx`, `ItemPreview.tsx`, `lookup/api.ts`, `lookup/cart.ts`, `sheets/CellPanel.tsx`, `sheets/cellRecord.tsx`, lingui catalogs (`npm run i18n:extract`, en + de strings).

- `contentTypesFor("spoolman")` = `["spool_classic", "spool_tower", ...LOOKUP_CONTENT_TYPES]` (old value never listed). `useContentTypeLabel`: `spool_classic` → "Spool label, QR code left" / `spool_tower` → "Spool label, QR code on top" (de: "Spulenetikett, QR-Code links" / "…oben"); `spool_swatch` keeps a label for old carts/jobs ("Spool label").
- A stored cart line or job with `spool_swatch` is shown and sent as `spool_classic` (map once in `cart.ts` load).
- `defaultContentTypeFor`: Spoolman with swatch data starts on `spool_classic` on **every** printer (P-touch included now); remove `SWATCH_TAPE_MM` and the "P-touch never carries the spool label" text.
- Tower hidden (not listed as disabled) when the chosen printer's loaded tape is P-touch ≤ 12 mm; if already chosen and the tape changes, the choice falls back to Classic with a visible note.
- The layout/orientation controls: hidden for spool labels as today (they have their own direction) — `isSpoolLabel(contentType)` helper replaces the `=== "spool_swatch"` checks (7 places).
- Tests: `apps.test.ts` (`offers classic and tower first for spoolman only`, `never offers spool_swatch`, `default is classic on ptouch, ql and sheet`, `tower not offered on 12 mm`), `cart.test.tsx` (`maps a stored spool_swatch line to spool_classic`), `ItemView.test.tsx`, `CartPage.test.tsx` (`allSwatch` → `allSpoolLabels`), `swatchRequest.test.tsx` (request carries `swatch` for both new types), `CellPanel.test.tsx`.
- Counter-test: re-add `spool_swatch` to the list → `never offers spool_swatch` red.
- Verify: `cd frontend && npm run typecheck && npx vitest run && npm run i18n:compile`.

## Task 8: Documentation (en + de), screenshots, upgrade note

**Files:** `website/src/content/docs/integrations/spoolman.mdx` and `de/integrations/spoolman.mdx` (rewrite "Spool label": the two layouts, the five lines, the media table incl. P-touch widths, 62/102 mm across, sheet turned, "not on 12 mm tape", old API value = Classic; remove footer/column/tier text and the 29–54 mm table if open question 1 says so), settings text for the label-field keys, `website/src/assets/spoolman/spoolman-swatch-samples.png` replaced by new sample pictures (generated from the real renderer with fictitious spools, not from mockups), `frontend/e2e/readme-screenshots.spec.ts` (`spool-label`), README screenshot if it shows the old label, `website/src/content/docs/admin/upgrades/to-1-8-0.md` + de (what changed, old value = Classic, way back).
- Docs must show **both** layouts (acceptance of #493). Fictitious data only; no real instance names.
- Verify: `cd website && npm run build`, the repo's docs link check, `pytest backend/tests/test_docs_paths.py backend/tests/test_documented_image_version.py -q`; Playwright screenshot run per the header of `readme-screenshots.spec.ts`.

## Task 9: Gate

- [ ] Full backend + frontend suites at the final commit; counter-tests of Tasks 3–4 each re-run once and their result listed in the PR description.
- [ ] Security audit at the ship gate (`security-audit-vor-auslieferung`): new input surface is the two optional `SpoolSwatch` text fields (already `sanitise_text`-bounded) and the content-type values; one run on the changed surface, HIGH/CRITICAL block.
- [ ] External bots (Codex review, nachprüfung after each fix), then milestone ADR comparison is the owner's (no ADR written by this branch; the "Classic replaces swatch, alias, `canonical()`" decision is for the owner to record).

## Open questions (need the maintainer)

1. **Other QL DK widths 29, 38, 50, 54 mm:** the old spool label printed there (own direction table, `SWATCH_TAPES`). The issue names 62/102. Keep Classic on those four (drawn in the old directions), or drop them (then 1.8.0 removes a working medium and the "Only the spool label prints" cart logic disappears)? Plan assumes: keep Classic there, Tower only on 62/102.
2. **Colour code source:** Spoolman has no standard field. Plan adds the setting `integrations.spoolman.label.color_code_key` (extra field). Alternative: parse `(31600)` from the filament name, or use `external_id`. Which?
3. **ET when the extra field is a range** (`nozzle_c` is a pair, e.g. 250–270): print `ET: 250-270 °C`, the upper value, or the middle? The mockup shows one number (270).
4. **Classic on P-touch 12 mm and narrower:** allowed if the minimum font fits (plan assumption), or only 18/24 mm? On 9 mm and below almost nothing fits.
5. **Font:** the mockup is drawn in IBM Plex Sans Condensed, the code base uses Atkinson Hyperlegible Next for the old label and IBM Plex Mono Bold for tape labels. Plan keeps Atkinson (already bundled and measured); a condensed face would fit more text per line.
6. **Sheet turn direction** (90° clockwise or counter-clockwise) and **QL across direction** (QR first or last in feed direction): mockup `sheet-light.png` / `ql62-light.png` show the intended reading direction; confirm they are binding.
7. **Way back (1.7.1):** jobs stored with `spool_classic`/`spool_tower` are unreadable by 1.7.1. Accept and document, or store Classic under `spool_swatch` for 1.8.x? Plan recommends accept + document (ADR 0034).
8. **Settings page:** keep the now unused label-field settings (drying, pressure advance, flow, footer) visible, or hide them? Plan keeps the keys (they feed API data) and only corrects the text.
