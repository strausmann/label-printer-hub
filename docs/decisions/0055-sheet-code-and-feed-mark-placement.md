<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0055 — The sheet code goes where the sheet type says, clear of preprinted areas, and before the feed mark

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D33
- **Applies to:** `backend/app/sheets/planner.py`, `id_placement.py`, `free_rects.py`, `preprint_service.py`, `back_side.py`, `GET /api/v1/sheet-types/{key}/id-placement`, `/api/v1/preprint-presets`, `/api/v1/backing-designs`, sheet-type versions and the exchange document
- **Supersedes:** 0023
- **Related:** 0053 (archive, D16 lengths), 0054 (cell lifecycle), 0060 (catalog presets and designs), 0061 (calibration offset)

## Decision

1. **A sheet type stores where the code of a new sheet goes:** `id_placement` `auto`, `margin`, `back_side` or `cell`, plus the preferred `id_cell` (must lie on the grid, else `422 id_cell_out_of_range`). `auto` resolves to `margin` or `back_side`, never to `cell`: with a printer the margin check decides, without one the geometry does, assuming a 5 mm hardware margin. A sheet records the placement it got (`cell`, `margin`, `manual`, `back_side`).
2. **D33 — keep-out zones.** A type carries up to 16 rectangles on the front where nothing is printed (`preprint_zones`, each at least 1 mm, note up to 120 characters) and may link a preprint preset (key, name, page size, zones, origin `seed`, `custom` or `imported`). Zones and the position offset are stored in hundredths of a millimetre (0053). The effective zones are the preset's and the type's own, a union. A zone must lie on the page (`422 preprint_zone_off_page`) and off every label cell (`422 preprint_zone_overlaps_cell`): vendor preprint sits in the margins, a zone over a cell is a typo.
3. **Position rule.** A type sets the band of the margin code (`id_margin_band`: `auto`, `top`, `bottom`, `left`, `right`), the end it starts from (`id_margin_align`: `start`, `end`) and an offset along the band (`id_margin_offset_hmm`). `auto` without offset keeps the choice of 1.7.x; a named band is a rule: without room there the page carries no margin code. The code's minimal box (4 × 10 mm) must lie on the page (`422 id_position_off_page`) and, for a named band, off every cell (`422 id_position_overlaps_cell`). Only a configured position (a band, `end` or an offset) is checked; the default never refuses a type, on writes and on import alike.
4. **One placement function** chooses a rectangle, not a band, for the plan, the preview, the margin check, the per-printer view and the probe print. Each band (hardware margin, `|offset|` of the calibration and 1 mm safety) is cut into free rectangles around the zones, grown by 1 mm and the calibration's `|offset|` on each axis. From a zone the code keeps 1 mm and the `|offset|` on at least one axis; along a band it keeps 1 mm and `|offset|` from the printable edge; across a band it keeps what 1.7.x kept, so placements without zones stay as before. Candidates are ordered QR first, then by the area the code uses, then by the 1.7.x band order (a side band must be 2 mm deeper to beat top or bottom). The content degrades from QR, code and type to QR and code to text alone. The chosen rectangle is stored in the page payload (`margin_id_rect`); a retry decides again for the printer it is sent to.
5. **Per-printer view.** `GET /api/v1/sheet-types/{key}/id-placement` returns one row per enabled page printer the credentials may use, on its default tray or on `tray`; a printer that cannot use the requested tray is evaluated on its default tray, and the row names the tray used. `reason` is `outside_printable`, `overlaps_preprint`, `too_small` or `no_margin_band`.
6. **The code comes before the feed mark.** The mark ("▲ Top – this edge first", 7 pt shrinking to 6 pt, never shortened) takes the right end of the top band if free of zones and the code's rectangle, else the left end, else, when the zones alone leave neither end free, a free place in the bottom band under the code's clearances. When the margin code is what takes the top ends, the code is shortened and the bottom band is not used. With no place the mark is not printed on this page, stays due and reports `feed_mark_reason: "no_free_place"`. `feed_mark_end` is `top_right`, `top_left` or `bottom`; the stored payload keeps `anchor: top_right` and the mark's own `x_hmm` and `baseline_y_hmm`, so a payload stays readable by 1.7.1.
7. **A new geometry version, or an import in mode `new_version`, that leaves a zone over a cell or off the page, or a configured code position invalid, is refused with 422** and a message that names what to adjust first. Zones are never dropped silently.
8. **Back of the liner.** A `back_side` sheet gets a 22 × 62 mm strip (QR, code, type, date) in the first free strip of the type's backing design (strips in hundredths of a millimetre), centred, 2 mm below the strip's top, else at (10, 10) mm; no calibration applies. `POST /api/v1/sheets/{code}/back-side` prints it again or adds an extra code; `POST .../margin-id` prints only the margin code of a printed `margin` sheet again, without reserving a cell. A tray loading test page lets the person find out which way a sheet goes into a tray.
9. **Exchange.** The position keys, the zones and an embedded preprint preset travel in the exchange document (format version 3 when a new key is set).

## Context

Vendor sheets have preprinted logos and margins, printers have unprintable edges that differ per tray and calibration, and a sheet without a readable code cannot be reprinted or found again. The code must therefore be placed by one rule that every view of it shares, and it must matter more than the feed-direction convenience mark.

## Rejected alternatives

- Pick a band and skip it on conflict: leaves usable rectangles beside a zone unused.
- Skip cells that touch a zone: preprint is always in the margins, a zone over a cell is a typo.
- Mark first, then code: the mark is a convenience, the code identifies the sheet.
- Drop zones silently on a new geometry: the preprint would be printed over.

## Consequences

- The placement is computed in a worker thread (zones are bounded to 16 + 16, the free-rectangle search is linear).
- A sheet type can say "no margin code here"; the UI shows per printer whether and where the code fits.
- 1.7.x payloads stay readable; 1.7.x placements without zones stay unchanged.

## Enforced by

- `backend/tests/unit/sheets/test_margin_placement_zones.py::test_chosen_rectangle_keeps_its_clearance`, `::test_without_zones_every_catalog_type_keeps_its_1_7_band`
- `backend/tests/unit/sheets/test_feed_mark_bottom.py::test_the_mark_goes_into_a_footer_gap_when_the_top_band_has_no_end`, `::test_without_room_in_either_band_the_mark_is_not_printed`
- `backend/tests/unit/sheets/test_exchange_v3.py::test_default_position_never_refuses_a_geometry_1_7_accepted`, `::test_new_version_over_a_zone_or_the_code_position_is_refused`
- `backend/tests/integration/api/test_id_placement_route.py::test_id_placement_on_a_chosen_tray_and_without_a_read_status`, `::test_zone_over_a_cell_is_422`, `::test_every_version_route_answers_the_zone_refusal`
- `backend/tests/unit/sheets/test_back_side.py`

## Revisit when

A vendor sheet needs a keep-out area on the back, or a sheet needs two codes in the margin.

## References

- Supersedes ADR 0023, which holds the history.
- Issues: #246, #326, #350, #403, #439, #471; spec `docs/superpowers/specs/2026-11-21-milestone-1-8-0-design.md` sections 5.1 to 5.7
