<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0063 — Spool labels come from a catalogue of fixed layouts; Classic and Tower replace the swatch label

- **Status:** Superseded by 0071
- **Date:** 2026-12-03
- **Deciders:** Björn Strausmann
- **Decision labels:** D46
- **Applies to:** `backend/app/services/spool_label/`, `ContentType` (`spool_classic`, `spool_tower`, `spool_swatch`), the batch, print, render-check and sheet paths that draw spool labels, the migration `20261203s1`, `frontend/src/features/lookup/` and `frontend/src/features/integrations/ItemList.tsx`
- **Related:** 0034, 0046, 0051

## Decision

1. Until the label designer (#370) exists, spool labels come from a catalogue of fixed layouts, each drawn for its medium (P-touch tape widths, QL DK widths, sheet cells) in landscape and portrait; the catalogue grows in 1.9.0 (#492) to 3–5 layouts per printer type and medium.
2. 1.8.0 ships two: **Classic** (`spool_classic`: QR on the left at full printable height, one text block on the right) and **Tower** (`spool_tower`: QR on top, centred text below). They replace the swatch label: its renderer is removed and the UI offers only the new layouts.
3. `spool_swatch` stays a valid content type under `/api/v1` and renders as Classic (ADR 0051); stored jobs and sheet cells re-render as Classic.
4. The text block has one font size; lines that would fall under 1.6 mm, or have no value, drop from the bottom. The colour line is the filament name as Spoolman holds it; temperatures print as a range when Spoolman has one.
5. Sizes come from the real printable area. P-touch Tower is as long as its content and points its head to the start of the tape. On QL tape a label's height is the printable tape width and its length follows the content; Tower is never longer than the tape is wide. On a sheet, Tower turns its content 90° inside the cell. A QR box never exceeds the label's height or width.
6. Tower is not offered on P-touch below 18 mm or on QL 29–54 mm; Classic is not offered on P-touch below 12 mm. Refusals carry `details.layout`.
7. The QR is the bare symbol with a quiet ring of at least two modules from the margin, modules at least 2 px; on 12 mm tape it uses error correction L, elsewhere M. A payload that does not fit is refused (`qr_payload_too_long`), never clipped.
8. Downgrading to 1.7.1 rewrites stored jobs to `spool_swatch` and drops `material` (migration `20261203s1`, ADR 0034).

## Context

The swatch label existed only for QL 29–62 mm and sheets, and the maintainer found it unusable in practice. Layouts were agreed as mockups first (`docs/designs/1.8.0/spool-label-layouts/`), with Spoolman's own label as one reference among several.

## Rejected alternatives

- One improved spool label for all media: a 12 mm tape and a 102 mm roll need different layouts.
- Waiting for the label designer: spool labels would stay unusable until 1.11.0.
- Removing `spool_swatch` from the API: breaks clients under `/api/v1` (ADR 0051).

## Consequences

- Spool labels now print on P-touch tape and on 102 mm QL rolls as well.
- Old jobs and stored sheet cells look different when re-printed.
- Tower prints from 1.8.0 come back on 1.7.1 as the old swatch label.

## Enforced by

- `backend/tests/unit/services/test_spool_label_classic.py::test_old_swatch_value_renders_as_classic_on_tape`
- `backend/tests/unit/services/test_print_queue_spool_rerender.py::test_queue_rerender_of_spool_swatch_equals_classic`
- `backend/tests/unit/services/test_spool_label_tower.py::test_tower_refused_with_layout_detail`
- `backend/tests/unit/services/test_spool_label_portrait.py` (QR box bounded by the cell)
- `backend/tests/integration/test_migration_20261203s1.py`

## Revisit when

The label designer (#370) can produce spool labels; the catalogue then becomes its starting templates.

## References

- https://github.com/strausmann/labelyard/issues/493
- https://github.com/strausmann/labelyard/issues/492
- https://github.com/strausmann/labelyard/pull/494
