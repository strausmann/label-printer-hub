<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Spool label layouts Classic and Tower (#493) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax. Plan reworked 2026-12-03 after an independent review of `3d5e49d3`; every review point was checked against the code before it was written in.

**Goal:** Two spool label layouts, Classic (Q1) and Tower (H1), replace the swatch-style spool label of #346 on every medium (P-touch, QL DK, sheet cell). Old `spool_swatch` values stay accepted and render as Classic (ADR 0051). The UI offers only the new types.

**Geometry reference:** `docs/designs/1.8.0/spool-label-layouts/mockups.html` — `LAND[0]` (Q1), `PORT[0]` (H1), `fitLines()`/`lines()` (one block font size, lines dropped from the bottom below the minimum, re-spacing), the `across` branch at l.201 (inverse solve for the QL length). The PNGs in `png/` are binding for arrangement and rotation (ruling 6).

## Where things live today (verified)

- One spool content type: `ContentType.SPOOL_SWATCH = "spool_swatch"` (`backend/app/schemas/content_type.py`), data `LabelData.swatch: SpoolSwatch` (`app/schemas/spool_swatch.py`, `extra="forbid"`), `REQUIRED_FIELDS` `("qr_payload", "swatch")` in `services/layout_engine.py`. `has_qr()` special-cases it.
- Renderer: `app/services/spool_swatch/` (`text`, `font`, `metrics`, `layout`, `draw`). Tape: `render_tape_swatch` via `LayoutEngine.render`; table `SWATCH_TAPES` (QL 29/38/50/54/62 only; dots 306/413/554/590/696; directions 29/54/62 across, 38/50 along). Sheet: `sheets/cell_render.py` (`_swatch_cell`, l.~426 and `_MAPPED_WITHOUT_QR` l.91), `sheets/print_service.py` (preview cell + cache l.~747–884, `SWATCH_LAYOUT_VERSION` l.784, tier/QR check l.~1412), `sheets/cell_label.py::summary_of` and `map_content_type` (`cell_render.py:170`).
- Rotation handover: `services/print_service.py:55,167,746,792` and `services/print_queue.py:1261–1265` use `swatch_orientation` / `swatch_for_batch`. The QL backend turns every image of an along batch with `ROTATE_270` (`printer_backends/brother_ql_backend.py:119`) and none of an across batch.
- Spool-only-tape error: `SpoolLabelOnlyTapeError` (`printer_backends/exceptions.py`), described in `services/print_error_codes.py:109` (detail `{tape_mm, content_types}`), raised in `print_service.py` batch preflight (~l.715–730), mapped in `render_check.py:~150` (`spool_label_only`), shown by `frontend/src/features/lookup/CartPage.tsx:~60`; test `tests/unit/services/test_print_error_codes.py:85`.
- Font: `spool_swatch/font.py` imports `spool_swatch.text.drawable`; `services/test_label.py:39` imports `spool_swatch.font`.
- Real printable areas (not nominal tape widths): P-touch at 180 dpi `TAPE_GEOMETRY[w].printable_px`: 4→24, 6→32, 9→50, 12→70 (9.9 mm), 18→112 (15.8 mm), 24→128 (18.1 mm); QL at 300 dpi: 62→696 px (58.9 mm), 102→1164 px (98.6 mm) (`ql_layout.QL62_PRINTABLE_PX`, `QL102_PRINTABLE_PX`).
- Data: `SpoolSwatch` has `vendor`, `title`, `color_name`, `nozzle_c` (pair), `bed_c`. `integrations/spoolman/swatch.py:~246` swaps material and filament name by `title_source` (`bar, line = (material, name) if … else (name, material)`) and drops `color_name` when equal to the bar. Setting help text: `app/config.py:206–208`, `settings_store/registry.py:109,119`, website `integrations/spoolman.mdx` ("Bar shows").
- 1.7.1 contract: `backend/tests/fixtures/models_1_7_1.py` inlines `ContentType` and the models (`extra="forbid"` on `SpoolSwatch`); guard `backend/tests/unit/test_payloads_readable_by_1_7_1.py` (no spool case today). ADR 0034 requires that job rows stay readable by 1.7.x after the downgrade migrations.
- QR decode in tests: `zxing-cpp==3.1.1` (dev dependency), `backend/tests/helpers/qr_decode.py::decode_qr` (adds a 20 px white frame, so it does **not** prove the quiet zone).
- CI: `.github/workflows/ci.yml:~192` runs `tests/unit/services/test_spool_swatch_metrics.py` and `…_drawing.py` as the "Swatch metrics and drawing" Pillow-matrix step.
- Frontend uses `pnpm` (`packageManager: pnpm@9.15.9`; `gen:api`, `i18n:extract`, `i18n:compile`). `spool_swatch` places: `features/lookup/{apps.ts (l.28,32,54,55,85),api.ts (50,68),cart.ts:143,CartPage.tsx (117,224,~60),ItemView.tsx:153,ItemPreview.tsx:28}`, `features/integrations/ItemList.tsx:217`, `features/sheets/{CellPanel.tsx:145,cellRecord.tsx:108}`, `e2e/lookup.spec.ts:194,206`, `e2e/readme-screenshots.spec.ts` (`spool-label`, `spool-list`), `tests/e2e_app.py:~190–215` (fictitious spool).
- Website/artefacts: `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`), configuration reference (`python website/scripts/gen-config-reference.py`), `website/src/content/docs/integrations/spoolman.mdx` + `de/integrations/spoolman.mdx`, `website/src/assets/spoolman/spoolman-swatch-samples.png`, `docs/screenshots/spoolman-swatch-samples.png` (README), `docs/screenshots/spool-label-{light,dark}.png`, upgrade notes `website/src/content/docs/admin/upgrades/to-1-8-0.md` and `de/admin/upgrades/to-1-8-0.md` (**both exist**: edit, do not create).
- Tests touching the swatch (backend, all under `backend/tests/`): `unit/services/test_spool_swatch_{drawing,layout,metrics,tapes,text}.py`, `unit/services/{test_print_queue_swatch_rerender,test_layout_engine,test_print_service_layout,test_render_check}.py`, `unit/sheets/{test_cell_render_swatch,test_cell_labels,test_cell_render,test_print_service_preview,test_print_service_print}.py`, `integration/api/test_spool_swatch_preview.py`, `unit/schemas/{test_spool_swatch,test_content_type}.py`, `unit/integrations/{test_spoolman_swatch,test_spoolman_plugin}.py`, `helpers/spool_swatch.py`, `fixtures/spool_swatch/drawn_widths.json`, `e2e_app.py`. Frontend: `apps.test.ts`, `ItemView.test.tsx`, `cart.test.tsx`, `CartPage.test.tsx`, `ItemList.test.tsx`, `swatchRequest.test.tsx`, `CellPanel.test.tsx`, `OverviewPage.test.tsx`, `IntegrationPage.test.tsx`, `PrintToasts.test.tsx`, `printWatch.test.ts`.

## Decisions (maintainer rulings applied; see the end for the list)

1. **Types:** new `spool_classic`, `spool_tower`; `spool_swatch` stays an enum member (OpenAPI allowed it, ADR 0051 item 8), documented deprecated, means Classic.
2. **One derivation point per consumer:** `canonical(ct)` and `SpoolKind = Literal["classic","tower"]` via `spool_kind(ct) -> SpoolKind | None` (`match canonical(ct)`, **no default branch**, so a new member fails type checking). Consumers: engine, sheet renderer, `map_content_type`, `summary_of`, queue re-render, render-check, print-service preflight. A test per consumer feeds `spool_swatch` and asserts the Classic result.
3. **Data:** `SpoolSwatch.material: _Text | None = None` is the only new field (additive). Block lines, each missing value drops its line:
   `vendor` (bold) · `color_name` as is (bold; always the **filament name**, a bracket in the name such as `Indigo Blue (31600)` prints as is, none is added) · `#<spool_id> - <material>` (bold; material = `material`, else `title` for stored jobs and old clients, else omitted with its ` - `) · `ET: <t> °C` · `BT: <t> °C`, a range printed as a range (`ET: 260–280 °C`, en dash).
4. **Lengths come from the real printable area** (maintainer): Tower length `len(w) = 3p + q + 5·0.11·w·1.25` with `p = 0.07 w`, `q = 0.7 w` = `1.5975 w` for five lines (fewer lines: `n` instead of 5). P-touch: `w` = printable mm → 24 mm tape ≈ **29 mm** (18.1 mm), 18 mm tape ≈ **25 mm** (15.8 mm). QL: the printable tape width is the label height `H` (58.9 mm on 62, 98.6 mm on 102); the label width `w` is the **inverse solve** of `len(w) = H` (bisection as `mockups.html:201`, `lo = 0.2 H`, `hi = H`, 30 steps) ≈ **37 mm** on 62 mm, ≈ 61.7 mm on 102 mm. Not `min(…)`. The issue text (39 mm) is wrong and is the maintainer's to fix; tests pin 29 / 25 / 37 (±1 mm).
5. **Directions (binding, readable without turning):** *QL:* the label is upright when the tape lies horizontally in front of you: every QL spool label (all widths) is drawn as an **upright image whose height is the printable dots** (Classic: QR full height left, text right, width from content; Tower: QR top, text below, width from the inverse solve). That is the backend's "along" image; it turns it with `ROTATE_270`. *P-touch:* the QR (head) points to the **start of the tape**, the end that comes out first: Classic is drawn in the tape's x direction with the QR at x = 0; Tower is drawn upright and then turned 90° counter-clockwise (`ROTATE_90`) so its top (the QR) sits at x = 0. *Sheet:* Tower turned as in `png/sheet-light.png`. Each is pinned by **structural assertions** (QR bounding box on side X, Tower QR at x = 0 after the rotation, text block right of the QR, …; Tasks 4–6), not by pixel comparison with the mockup PNGs; the PNGs stay the visual reference for the maintainer. *Why `ROTATE_90` on P-touch (verified in the installed `ptouch` package):* `printer.py::_generate_raster` builds the raster `for column in range(img_1bit.width)`, column 0 first, so the image's x = 0 is the end of the tape that comes out first; `transpose(ROTATE_90)` moves the Tower's top (the QR) to x = 0. **Acceptance of that direction is a hardware test** on a P-touch (print one Tower on 24 mm tape: the QR must be at the end that leaves the printer first), recorded in the PR.
6. **Replacement of the rotation helpers, named before they are deleted:** in a new module `app/services/spool_label/orientation.py`: `SPOOL_QL_DOTS: dict[int, int] = {29: 306, 38: 413, 50: 554, 54: 590, 62: 696, 102: 1164}` (replaces the dots of `SWATCH_TAPES`), `spool_label_orientation(tape_mm: int) -> LabelOrientation | None` (replaces `swatch_orientation`; `ALONG` for every width in the table, `None` otherwise), `spool_label_for_batch(image, batch_orientation) -> Image.Image` (replaces `swatch_for_batch`; native direction is `ALONG`: unchanged for an along batch or `None`, `transpose(ROTATE_270)` for an across batch, i.e. as the backend would have turned it). Call sites to re-point in the same task: `print_service.py:55,167,746,792`, `print_queue.py:1261–1265`.

7. **The QR box is the bare symbol** (`sheets/cell_render.py:~244`: `build_qr` sizes modules as `edge // (n + 8)`, ECC M, so a 4-module quiet zone sits **inside** the box; for Classic on 12 mm a ~58 px box at 2 px per module then fits only version 1). For the spool layouts a new `build_bare_qr(payload, edge_px, min_module_px, mask=None)` in `spool_label/draw.py` draws the symbol **without** quiet zone (`module_px = edge_px // n`, ECC M, centred, never resampled); `build_qr` stays for every other layout. The ≥ 2-module quiet ring comes from the margin `p` and the gap `1.4·p` between QR and text; if `2·module_px > p`, the geometry enlarges `p` to `2·module_px` and recomputes the box once (monotone, one pass is enough). Maximum payload (ECC M, byte mode; computed by `max_payload_bytes(edge_px, min_module_px)` and pinned by tests): 12 mm tape: box 59 px → 29 modules at 2 px → version 3 → **53 bytes at error correction L** (maintainer ruling: the spool layouts on P-touch 12 mm only use ECC L instead of M, so a ~43-53 byte Spoolman link fits; at M the limit would be 42; the test pins the number from the drawn geometry); 18 mm: ≈ 100 px → version 8 → 152 bytes; 24 mm: ≈ 117 px → version 10 → 213 bytes; QL 62/102 (module ≥ 4 px): bounded by the QR standard, far above any real payload; sheets: module ≥ 0.25 mm. A longer payload keeps the existing refusal: `qr_payload_too_long` on tape, `QrDoesNotFitError` on sheets.

## Task order

Dependencies drive the order: 0 prep → 1 data → 2 types → 3 shared pieces (font move, geometry, lines, orientation) → 4 Classic → 5 Tower → 6 sheets → 7 consumers and errors → 8 delete the old package → 9 downgrade → 10 contract artefacts → 11 frontend → 12 docs → 13 gate. The alias-per-consumer tests live in the task that rewires that consumer, never earlier.

## Task 0: Preparation
- [ ] `git pull`; backend dependencies as the repo does; `pnpm install` in `frontend/`; `npm install --no-save` in the repo root (commitlint hook).
- [ ] Baseline: `cd backend && pytest tests/unit tests/integration -q -x`; note the counts **with the commit SHA**.

## Task 1: Data — `material`, filament name on the colour line

**Files:** `app/schemas/spool_swatch.py`, `app/integrations/spoolman/swatch.py`, `app/config.py:206–208`, `settings_store/registry.py` (help text only), tests `tests/unit/schemas/test_spool_swatch.py`, `tests/unit/integrations/test_spoolman_swatch.py`, `test_spoolman_plugin.py`.

- `SpoolSwatch.material` as in decision 3. `build_swatch`: `material` always `filament.material`; `color_name` always the filament name and **no longer dropped when equal to the bar**; `title` stays what `title_source` selects (kept for old clients and stored jobs). No new setting, no registry key.
- Help text of `title_source` (config.py, registry, `spoolman.mdx` en/de): says it only selects the legacy `title` field; the printed Classic/Tower label always shows material in line 3 and the filament name in line 2.
- Tests: `test_swatch_accepts_material_and_defaults_none`; `test_build_swatch_material_ignores_title_source`; `test_color_name_is_always_the_filament_name_for_both_title_sources` (regression of the swap at ~l.246); `test_color_name_kept_when_equal_to_title`; `test_color_name_with_bracket_is_kept_verbatim`.
- Counter-test: restore the swap, the colour-line test goes red.
- Verify: `pytest tests/unit/schemas/test_spool_swatch.py tests/unit/integrations/test_spoolman_swatch.py tests/unit/integrations/test_spoolman_plugin.py -q`.

## Task 2: Content types

**Files:** `app/schemas/content_type.py`, `tests/unit/schemas/test_content_type.py`.

- Add the members; `canonical()`, `is_spool_label()`, `spool_kind()` (decision 2); `has_qr` true for all three; `SPOOL_SWATCH` docstring and a deprecation text **where OpenAPI shows it**: the `ContentType` schema description via the class docstring of `ContentType` (its enum description) — the member docstring alone is not exported.
- Tests: `test_canonical_maps_only_the_old_value`; `test_spool_kind_has_no_default` (every member returns a kind or `None`, adding an enum member without a case fails `mypy --strict` — run in CI as today); `test_content_type_description_mentions_deprecated_spool_swatch` (reads the generated OpenAPI schema, not the Python docstring).
- Verify: `pytest tests/unit/schemas/test_content_type.py -q` and `mypy`.

## Task 3: Shared pieces (no behaviour change yet)

**Files (new):** `app/services/spool_label/{__init__,font,text,lines,geometry,draw,orientation}.py`.

1. **Move first, then use** (review C9): `spool_swatch/font.py` → `spool_label/font.py` together with `text.drawable` (+ whatever `drawable` needs); re-point `services/test_label.py:39` and every import; move the font tests with them (`tests/unit/services/test_spool_label_font.py`). `spool_swatch` keeps working until Task 8 by re-exporting; `test_label.py` must be green after this task.
2. `lines.py`: `SpoolLine(text, bold)`; `spool_lines(swatch) -> tuple[SpoolLine, ...]` (decision 3, ranges as ranges); `fit_block(lines, height_mm, max_size_mm, min_size_mm) -> tuple[tuple[SpoolLine, ...], float]` — one size for the block, 1.25 line height, bottom lines dropped until `size >= min_size`.
3. `geometry.py`: `classic_geometry(box_w_mm, box_h_mm) -> ClassicGeometry(qr_box, text_box, max_size, min_size)` (`p = max(0.8, 0.07 h)`, `q = h - 2p`, text `x = p + q + 1.4p`, width `w - x - p`, max size `0.17 h`, **min 1.6 mm**); `tower_geometry(box_w_mm, box_h_mm) -> TowerGeometry` (`p = max(0.8, 0.07 w)`, `q = min(w - 2p, 0.7 w)`, QR centred at `y = p`, text box below, max `0.11 w`, **min 1.5 mm**, centred); `tower_length_mm(w_mm, n_lines)`; `tower_width_for_height_mm(h_mm, n_lines)` (inverse solve). Pure functions of mm, no drawing: the sheet check and the drawing call the same ones.
4. `draw.py`: `build_bare_qr` and `max_payload_bytes` (decision 7) and `render_spool_label(swatch, qr_payload, kind, box_w_px, box_h_px, dpi, qr_mask=None) -> tuple[Image.Image, bool]` (bool: truncated): QR = bare symbol with whole-pixel modules (≥ 2 px on P-touch, ≥ 4 px on QL (`QR_MIN_MODULE_PX`), ≥ `MIN_QR_MODULE_HMM` (0.25 mm) on sheets); a payload that needs finer modules raises `QrPayloadTooLongError` on tape / `QrDoesNotFitError` on sheets, as today, text drawn with the moved glyph helpers, one block size, over-wide lines cut with an ellipsis after the size was chosen. `qr_mask` is passed through (review C11).
5. `orientation.py`: decision 6.
- Tests: `test_spool_lines_*` (order, missing values, material fallback `material or title`, range format, bracket), `test_fit_block_*`, `test_tower_length_matches_the_real_printable_area` (24 mm tape → 29 ±1; 18 mm → 25 ±1), `test_tower_width_inverse_solve` (62 mm → 37 ±1, 102 mm → 61.7 ±1; `tower_length(width_for_height(H)) == H` within 0.1 mm), `test_orientation_helpers_replace_the_swatch_ones` (table equals the old dots; `spool_label_for_batch` along/across/None), `test_bare_qr_has_no_quiet_zone_and_whole_pixel_modules`, `test_max_payload_per_medium` (12 mm 53 bytes at ECC L as pinned by the drawn geometry, 18 mm 122, 24 mm 180 at M), `test_margin_gives_two_module_quiet_ring` (p enlarged when `2·module > p`), and the existing `tests/unit/services/test_test_label.py` and `test_test_label_models.py` (they import the moved font).
- Verify: `pytest tests/unit/services/test_spool_label_*.py tests/unit/services/test_test_label.py tests/unit/services/test_test_label_models.py -q`.

## Task 4: Classic on every medium (tape side)

**Files:** `app/services/layout_engine.py`, `services/print_service.py`, `services/print_queue.py`, new `tests/unit/services/test_spool_label_classic.py`; the old package stays until Task 8, so the tree is green after this task.

**Re-wiring in this task:** `print_service.py:55,167,746,792` and `print_queue.py:1261–1265` switch from `swatch_orientation`/`swatch_for_batch` to `spool_label_orientation`/`spool_label_for_batch` (Task 3) **together with** the engine dispatch: the engine now hands out upright images, so the helpers must already be the new ones. The old value is routed through `canonical()` at the same time, so `spool_swatch` jobs render as Classic from here on.

- `LayoutEngine.render`: before `resolve_layout`, `kind = spool_kind(content_type)`; for `"classic"`:
  - **QL 29/38/50/54/62/102** (table `SPOOL_QL_DOTS`): upright image of height = printable dots; QR full height (`classic_geometry` at 300 dpi, `box_h = dots − 2·margin`), text right, **width from content, never shorter than 30 mm** (as the old along rule). 62/102 as the mockup: printable tape width is the label height.
  - **P-touch 12/18/24 mm** (`TAPE_GEOMETRY.printable_px`, 180 dpi): height = printable px; QR at x = 0 (start of tape); width from content, within the existing tape length limit (`TapeLabelTooLongError` path unchanged). **4/6/9 mm: not offered** → `UnsupportedTapeError`-shaped 409 `unsupported_tape` with `details {tape_mm, layout: "spool_classic"}` (Task 7 carries the detail). QR per decision 7: on 12 mm the bare-symbol box is ≈ 58 px, **minimum module 2 px**, maximum payload per `max_payload_bytes`; a longer payload is refused with `qr_payload_too_long`, documented in Task 12, never silently shrunk.
- Tests (names → assertion):
  - `test_classic_block_one_size_first_three_bold` · `test_classic_missing_values_drop_their_line` (no vendor / no material / no BT / no bracket) · `test_classic_drops_lines_from_the_bottom_at_min_1_6mm` (12 mm tape: BT, then ET go first; vendor last).
  - `test_classic_qr_decodes_on_every_tape_medium` (pt12, pt18, pt24, ql29, ql38, ql50, ql54, ql62, ql102) → `decode_qr == [payload]`, decoded **after** applying the backend turn where there is one.
  - `test_qr_quiet_zone_is_ink_free` → ink-free ring of ≥ 2 modules around the bare symbol on all four sides (it comes from `p` and the `1.4·p` gap, decision 7; zxing is given a frame by the helper, so a green decode alone proves nothing about the quiet zone).
  - `test_classic_qr_full_height` (QR height = box height − 2p ± 1 module) · `test_classic_qr_module_at_least_2px_on_12mm` · `test_classic_12mm_payload_limit` (a payload of exactly `max_payload_bytes` draws and decodes; one byte more raises `QrPayloadTooLongError` → `qr_payload_too_long`).
  - `test_no_ink_outside_label_and_text_clear_of_qr` (three samples of the mockup: Bambu Black without bracket, Bambu Indigo Blue with bracket, Prusament with a 3-digit id).
  - `test_classic_ql_is_upright_after_the_backend_turn` → apply the backend's `ROTATE_270` to the batch image from `spool_label_for_batch(…, ALONG)`; structural: the QR bounding box lies in the **left** part, the text block's left edge is right of the QR's right edge plus the gap, QR height ≥ 90 % of the image height; `test_classic_ptouch_qr_is_at_the_start_of_the_tape` → QR ink bbox starts at x = margin, text block right of it.
  - `test_batch_orientation_all_spool_and_mixed` (all-spool batch takes `ALONG`; mixed batch on 62 mm: each in its own direction) and `test_queue_rerender_of_spool_swatch_equals_classic` (stored `spool_swatch` job, along and across batch, bytes equal to Classic) — moved here from Task 7.
  - `test_old_swatch_value_renders_as_classic_on_tape` → byte-equal image for `spool_swatch` and `spool_classic` on pt24 and ql62.
  - `test_classic_not_offered_below_12mm_on_ptouch` → 4, 6, 9 raise with `details["layout"] == "spool_classic"`.
  - `test_classic_ptouch_length_follows_content_and_respects_limit`.
- Counter-tests (each run once on the broken state, result reported in the PR): text x moved into the QR box → clear-of-QR red; quiet zone set to 0 → `test_qr_quiet_zone_is_ink_free` **must** go red; **if the decode test stays green here, that is expected and stated** — decode alone does not prove the quiet zone, the ring test carries it; line 5 drawn outside the block → one-size test red.
- Verify: `pytest tests/unit/services/test_spool_label_classic.py tests/unit/services/test_layout_engine.py -q`.

## Task 5: Tower on tape media

**Files:** `layout_engine.py`, `tests/unit/services/test_spool_label_tower.py`.

- **QL 62/102 only** (ruling 1): upright image, height = printable dots (696 / 1164), width = `tower_width_for_height_mm` (inverse solve, decision 4), QR top centred, text below. **QL 29/38/50/54 and P-touch ≤ 12 mm: refused**, 409 `unsupported_tape`, `details {tape_mm, layout: "spool_tower"}`.
- **P-touch 18/24 mm:** Tower drawn upright with `w` = printable mm and length `tower_length_mm`, then `transpose(ROTATE_90)` so the QR is at x = 0 (decision 5).
- Tests:
  - `test_tower_ptouch_length_from_the_real_printable_area` → 24 mm ≈ 29, 18 mm ≈ 25 (±1); fewer lines shorter.
  - `test_tower_ql_width_is_the_inverse_solve` → 62 mm ≈ 37, 102 mm ≈ 61.7; the printed content height equals the tape's printable height within one text line (not capped by `min`).
  - `test_tower_refused_with_layout_detail` → for pt4/6/9/12 and ql29/38/50/54: status 409, `code == "unsupported_tape"`, `details["layout"] == "spool_tower"` and `details["tape_mm"]` set.
  - `test_tower_qr_top_centred_text_centred` (QR centre x == label centre x ±1 px; text ink centres likewise) · `test_tower_qr_decodes` (pt18, pt24, ql62, ql102; after the backend turn) · `test_tower_no_ink_outside_label_and_no_text_over_qr` · **`test_tower_text_not_in_qr_box`** (ink rows of text lines never intersect the QR box columns/rows) · `test_qr_quiet_zone_is_ink_free` for Tower.
  - `test_tower_ql_upright_after_backend_turn` (after `ROTATE_270`: QR bbox in the top third and horizontally centred, text block below it, text lines centred on the QR's centre ±1 px), `test_tower_ptouch_qr_at_the_start` (after the P-touch `ROTATE_90`: QR ink bbox at x = margin, the first columns the printer emits; text block to its right).
  - `test_old_swatch_value_never_renders_tower`.
- Counter-tests: replace the inverse solve by `min(len, H)` → the 37 mm test red; centre the text on the label instead of the text box → centring red; draw one text line at the QR's y → `text_not_in_qr_box` red.
- Verify: `pytest tests/unit/services/test_spool_label_tower.py -q`.

## Task 6: Sheet cells

**Files:** `sheets/cell_render.py` (`_swatch_cell` → `_spool_cell`, `_MAPPED_WITHOUT_QR`, `map_content_type`), `sheets/cell_label.py`, `sheets/print_service.py` (preview cell, cache, box check), tests `unit/sheets/{test_cell_render_swatch→test_cell_render_spool_label,test_cell_labels,test_cell_render,test_print_service_preview,test_print_service_print}.py`.

- `_spool_cell(...)`: `kind = spool_kind(content_type)` (no default); classic: box → `classic_geometry`; tower: drawn in a `(cell_h, cell_w)` box and **turned 90° as in `png/sheet-light.png`**. `qr_mask` is passed through `render_spool_label` (cell_render.py:~417 signature and the preview call `print_service.py:757` with `PREVIEW_QR_MASK`).
- Preview cache (`print_service.py:~784–884`): the key gains the **layout kind** (`"classic"`/`"tower"` after `canonical`), `SWATCH_LAYOUT_VERSION` is bumped (rename to `SPOOL_LABEL_LAYOUT_VERSION`, value 2) so no cached old image is served; the old value and Classic share one entry.
- Box check (`print_service.py:~1412`): replaces the tier arithmetic with `classic_geometry`/`tower_geometry` QR edge and the ≥ 0.25 mm module rule; the same functions as the drawing.
- `summary_of` / `map_content_type`: all three values handled via `spool_kind`; summary first line = material line source as today (`title` else `#id`), for **all three** values.
- Tests: `test_sheet_classic_and_tower_qr_decode` (63.5 × 38.1 cell, plus the smallest supported cell) · `test_sheet_tower_is_turned_like_the_mockup` (structural: the cell image equals the upright Tower turned by the direction `png/sheet-light.png` shows, encoded as one named constant `SHEET_TOWER_TURN`; asserted via the QR bounding-box side and the text-block side, not pixels) · `test_sheet_no_ink_outside_cell_and_text_clear_of_qr` · `test_preview_cache_key_separates_classic_and_tower` · `test_preview_cache_misses_after_version_bump` · `test_preview_uses_the_preview_qr_mask` · `test_summary_of_for_all_three_spool_values` · `test_map_content_type_spool_swatch_equals_classic` · `test_cell_render_spool_swatch_equals_classic` · `test_box_check_matches_drawing` (a cell the check accepts always draws; one it refuses draws nothing).
- Counter-tests: drop the kind from the cache key → separation test red; use the opposite turn direction → the QR-side assertion red.
- Verify: `pytest tests/unit/sheets tests/integration/api/test_spool_swatch_preview.py -q`.

## Task 7: Consumers, errors, rotation call sites

**Files:** `services/print_service.py`, `services/print_queue.py`, `services/render_check.py`, `services/print_error_codes.py`, `printer_backends/exceptions.py`, `services/ql_layout.py:466`, `frontend CartPage.tsx` text, tests `unit/services/{test_print_queue_swatch_rerender→test_print_queue_spool_rerender,test_print_service_layout,test_render_check,test_print_error_codes}.py`.

- The rotation re-wiring is done in Task 4. Here: every remaining `is ContentType.SPOOL_SWATCH` in `render_check.py`, `print_service.py` (preflight) and `ql_layout.py:466` becomes `is_spool_label` / `spool_kind`.
- **`SpoolLabelOnlyTapeError` stays** (QL 29/38/50/54 have no `TAPE_GEOMETRY`, so only spool labels print there): its table becomes `SPOOL_QL_DOTS` minus `TAPE_GEOMETRY`; messages say "spool label" (Classic); `print_error_codes.py:109` and `render_check.py:~150` keep working and **carry the new `layout` detail** (`{tape_mm, content_types, layout}`); `CartPage.tsx` text stays. A Tower item on those widths gets the Task 5 refusal with `details["layout"] == "spool_tower"`, not the "only the spool label" text.
- Tests: `test_render_check_spool_swatch_equals_classic` · `test_render_check_tower_refused_details_layout` · `test_spool_only_tape_error_carries_layout` (`test_print_error_codes.py`) · `test_spool_swatch_value_in_every_consumer` (parametrised over engine, sheet cell, `map_content_type`, `summary_of`, queue, render_check, preflight).
- Counter-test: break the alias in one consumer (queue), its test red.
- Verify: `pytest tests/unit/services -q`.

## Task 8: Delete the old renderer

- Delete `spool_swatch/{text,metrics,layout,draw}.py` and `font.py` (moved), their tests, `tests/helpers/spool_swatch.py` pieces no longer used, `fixtures/spool_swatch/drawn_widths.json` (regenerate for the new widths or delete with a reason in the commit), `SWATCH_TAPES`, `swatch_tier`, `SHEET_METRICS`. Keep `schemas/spool_swatch.py` and `integrations/spoolman/swatch.py`.
- **CI (`ci.yml:~192`):** the "Swatch metrics and drawing" step runs the two deleted files; replace with `pytest tests/unit/services/test_spool_label_font.py tests/unit/services/test_spool_label_classic.py tests/unit/services/test_spool_label_tower.py -v` (the Pillow-matrix intent: drawing and metrics under every Pillow version) and rename the step "Spool label drawing".
- Acceptance: `grep -rn "spool_swatch\.\(layout\|metrics\|draw\|text\|font\)\|SWATCH_TAPES\|swatch_tier\|SHEET_METRICS\|swatch_for_batch\|swatch_orientation" backend .github` empty; remaining `SPOOL_SWATCH` only the enum member, `canonical()` and alias tests.
- Verify: full `pytest backend/tests -q -x` (cross-file state: a red test nobody touched is shared state first).

## Task 9: The way back to 1.7.1 (ADR 0034)

Ruling 7 accepts that jobs with the new types are not readable on 1.7.1 **without a downgrade**; ADR 0034 and the guard test require that the downgrade makes them readable. Two things break 1.7.1: the new content types (frozen `ContentType` literal) and `SpoolSwatch.material` (`extra="forbid"`; `model_dump()` also writes `material: null` for old `spool_swatch` jobs).

**Where the data lives (verified):** content types are JSON values, not columns. Only `jobs.payload` needs rewriting: *tape jobs* — top-level `content_type` and `label_data.swatch`; *sheet page jobs* — `detail.cells[*]` and the id cell, each with `content_type`, `requested_content_type` and `label_data.swatch.material`. `sheet_cells.label` needs nothing: revision `20261121d1` drops that column on downgrade. Current head: `20261121e2`.

- **Migration** `backend/alembic/versions/2026_12_03_0001-<rev>_spool_label_way_back.py`, `down_revision = "20261121e2"`, modelled on `20261121p1`: the upgrade is a no-op; the downgrade selects `jobs` rows guarded by `json_valid(payload)` (the same frozen guard, so a broken payload cannot fail the downgrade), **rewrites in Python** (`json.loads` → walk → `json.dumps`, then `UPDATE jobs SET payload = :p WHERE id = :id`), **not** `json_set` (production SQLite is 3.40). The walk replaces `spool_classic`/`spool_tower` by `spool_swatch` in `content_type` and `requested_content_type`, and pops `material` from every `label_data.swatch`. Rows without spool data are untouched; log counts, never contents. Tower jobs come back as the old spool label on 1.7.x (documented).
- **Writing side, no `material: null`:** `SpoolSwatch` drops a `None` `material` in its own serializer (`@model_serializer(mode="wrap")`), which covers every dump site at once: `services/print_service.py:236,398,455,604,793` (tape job payloads and returned label data), `sheets/print_service.py:502,807,1400,1590,1620` (sheet cell label data), `api/routes/lookup.py:139` (the swatch echoed to the client and sent back as `data.swatch`). A test per site family asserts a Classic job without a material has no `material` key.
- **Tests:** `backend/tests/integration/test_migration_<rev>.py` using `tests/helpers/db_1_7_1.py` (`build_db_1_7_1`, `migrate`, `HEAD_1_7_1`): build a 1.7.1 database, `migrate` to head, seed `jobs` with one tape job and one sheet page job for each of `spool_swatch`, `spool_classic`, `spool_tower` (with and without `material`) plus a row with an invalid JSON payload, `migrate` down to `HEAD_1_7_1`, parse every payload with `tests/fixtures/models_1_7_1.py`, then upgrade again. In `tests/unit/test_payloads_readable_by_1_7_1.py`: `test_old_spool_swatch_job_payload_parses_with_1_7_1` (built by the production builders, no `material` key), `test_new_spool_types_unreadable_before_the_downgrade` (parse fails: documents the break), `test_new_spool_types_readable_after_the_downgrade` (the migration's rewrite function applied, then parse passes).
- Counter-tests: leave `material` in the rewrite → the readable-after test red; skip the `json_valid` guard → the invalid-row case red.

## Task 10: Contract artefacts

- [ ] `cd frontend && pnpm gen:api` (`schema.gen.ts`, and `openapi.json` if tracked).
- [ ] `node website/scripts/export-openapi.mjs` → `website/openapi/labelyard.json`; `python website/scripts/gen-config-reference.py` (title-source help text changed). Commit the regenerated files; CI fails on drift.
- Tests: `backend/tests/api/test_openapi_completeness.py` green; `test_content_type_enum_lists_old_and_new_values`.

## Task 11: Frontend (all ~10 places)

**Files:** every place in the inventory above, plus lingui catalogs (`pnpm i18n:extract`, en + de).

- `isSpoolLabel(contentType)` and `canonicalContentType` helpers in `features/lookup/apps.ts`; replace every `=== "spool_swatch"` (`ItemList.tsx:217`, `CellPanel.tsx:145`, `cellRecord.tsx:108` `drawsQr`, `api.ts:50,68`, `ItemPreview.tsx:28`, `CartPage.tsx:117,224`, `cart.ts:143`, `ItemView.tsx:153`, `apps.ts:28–85`).
- `contentTypesFor("spoolman")` = `["spool_classic", "spool_tower", ...LOOKUP_CONTENT_TYPES]`; `spool_swatch` never listed; `useContentTypeLabel`: classic "Spool label, QR code left", tower "Spool label, QR code on top" (de: "Spulenetikett, QR-Code links" / "… oben"); `spool_swatch` keeps "Spool label" for old carts.
- Tower is hidden when the chosen printer's tape is P-touch ≤ 12 mm or a QL width other than 62/102; Classic is hidden on P-touch below 12 mm. A cart line that becomes invalid falls back to Classic with a visible note; stored cart lines and jobs with `spool_swatch` are mapped to `spool_classic` when loaded. `SWATCH_TAPE_MM` and the "P-touch never carries the spool label" text go. Default for a Spoolman item with spool data: `spool_classic` on every printer where Classic is allowed.
- e2e: `e2e/lookup.spec.ts:194,206` expect `spool_classic`; `readme-screenshots.spec.ts` `spool-label` shows both layouts.
- Tests: `apps.test.ts` (`offers classic and tower first for spoolman only`, `never offers spool_swatch`, `tower hidden on 12 mm and ql 29-54`, `classic hidden below 12 mm on ptouch`, `default is classic`), `cart.test.tsx` (`maps a stored spool_swatch line to spool_classic`), `ItemView.test.tsx`, `ItemList.test.tsx`, `CartPage.test.tsx` (`allSwatch` → `allSpoolLabels`), `swatchRequest.test.tsx` (request carries `swatch` for both new types and for the old one), `CellPanel.test.tsx`, plus the greps `OverviewPage.test.tsx`, `IntegrationPage.test.tsx`, `PrintToasts.test.tsx`, `printWatch.test.ts` checked for the value.
- Counter-test: re-add `spool_swatch` to the list → `never offers spool_swatch` red.
- Verify: `cd frontend && pnpm typecheck` (script name from `package.json`), `pnpm vitest run`, `pnpm i18n:compile`.

## Task 12: Documentation (en + de)

- `website/src/content/docs/integrations/spoolman.mdx` and `de/integrations/spoolman.mdx`: rewrite "Spool label" — both layouts, the five lines, ranges, the bracket-in-name rule, media table (P-touch from 12 mm Classic, Tower from 18 mm; QL 29–54 Classic only; 62/102 Classic and Tower; sheet), the 12 mm payload limit, old API value = Classic, title-source text. New sample pictures from the real renderer with fictitious spools (`website/src/assets/spoolman/spoolman-swatch-samples.png`, `docs/screenshots/spoolman-swatch-samples.png`, `docs/screenshots/spool-label-{light,dark}.png` via the screenshots spec).
- `website/src/content/docs/admin/upgrades/to-1-8-0.md` + `de/…/to-1-8-0.md` (edit, both exist): the spool label changed; **stored `spool_swatch` jobs re-render as Classic**; the API value stays accepted; the way back (Task 9) converts the new types to the old one, Tower jobs print as the old label on 1.7.x.
- Verify: `cd website && pnpm build` (or the repo's website build), `node website/scripts/check-locale-parity.mjs`, `pytest backend/tests/unit/test_docs_paths.py backend/tests/unit/test_documented_image_version.py -q`.

## Task 13: Gate

- [ ] Full backend + frontend suites at the final commit; each counter-test of Tasks 4–6, 9, 11 run once, results in the PR description (including "the decode test stayed green with quiet zone 0" if so).
- [ ] Security audit at the ship gate on the changed surface (new inputs: `material`, the two content-type values, the downgrade migration); HIGH/CRITICAL block.
- [ ] External bots, re-check after each fix. ADR: the owner writes it (this branch writes none).

## Maintainer rulings (2026-12-03)

1. QL 29/38/50/54: Classic yes, Tower no; Tower on QL only 62/102, on P-touch from 18 mm.
2. Colour code: no setting, no field; a bracket in the filament name prints as is.
3. ET/BT: a range as a range, else the single value.
4. Classic on P-touch from 12 mm, lines dropped from the bottom at min 1.6 mm; below 12 mm not offered.
5. Font: Atkinson stays.
6. Mockup PNGs binding for arrangement and rotation.
7. Rollback to 1.7.1: new types are unreadable there without the downgrade; the downgrade (Task 9) is part of this plan.
8. Unused label settings: keep the keys, fix help text only.
9. Lengths from the real printable area; Tower ≈ 29 mm (24 mm tape), ≈ 25 mm (18 mm), ≈ 37 mm (QL 62 mm), QL by inverse solve; the issue's 39 mm is wrong (the maintainer fixes the issue).
10. Rotation: QL upright with the tape horizontal; P-touch QR toward the tape start; Classic on QL 62/102 as the mockup (tape width = height).

## Not resolved by this plan

- The P-touch Tower turn (`ROTATE_90`) rests on the verified raster order of the `ptouch` package (column 0 first) and the ruling "QR toward the start of the tape"; the QL upright convention rests on `brother_ql_backend.py:119` (`ROTATE_270` for along images). The structural tests assert the rulings; **the P-touch hardware print is the acceptance**. If the print disagrees with the PNG, the PNG wins and the helper changes.
- `max_payload_bytes` at 12 mm (53 bytes at ECC L, 42 at M) sits on the pixel borderline (59 px box, 29 modules at 2 px); the implementer pins the real number from the drawn geometry. If it comes out at version 2 (26 bytes), docs and limit say so; a ~45-byte spool link would then not fit on 12 mm, to be reported to the maintainer, not worked around.
- QL 29 and 54 mm were across-drawn before; they are now upright images like all QL widths (ruling 10 / mockup). Old 54 mm "without footer" and 29 mm "core" variants disappear; no ruling asks to keep them.
- `PrintRequest.options.orientation`/`layout_preset` stay ignored for spool labels as today (UI hides them).
- Which tables hold stored `content_type` for the Task 9 walk is found by grep during that task.
