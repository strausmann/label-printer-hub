<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0071 — A Spoolman spool offers only spool layouts: Classic, Tower, Swatch, and narrow-tape and fallback layouts

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** Björn Strausmann
- **Decision labels:** D57
- **Applies to:** `backend/app/services/spool_label/`, `backend/app/services/spool_swatch/`, `ContentType` (`spool_classic`, `spool_tower`, `spool_swatch`, `spool_line`, `spool_two_lines`, `spool_basic`), the print, preview, render-check and sheet paths that draw spool labels, the migration `20261203s1`, `frontend/src/features/lookup/apps.ts`, `frontend/src/features/lookup/cart.ts`
- **Supersedes:** 0063
- **Related:** 0033, 0046, 0051

## Decision

1. Until the label designer (#370) exists, spool labels come from a catalogue of fixed layouts per medium; the catalogue grows in 1.9.0 (#492).
2. A Spoolman spool offers only spool layouts. The generic templates (`qr_*`, `text_*`, `qr_with_listing`) are not offered for a spool; other apps keep them. A stored spool cart line with a generic layout loads as Classic.
3. **Classic** and **Tower** keep the geometry, line and QR rules of 0063 (points 4 to 7). Tower is not offered on P-touch below 18 mm or on QL 29–54 mm; Classic is not offered on P-touch below 12 mm.
4. **Swatch** (the 1.7.0 label, #346) stays a layout of its own: on QL DK 29, 38, 50, 54, 62 and 102 mm (102 mm is the 62 mm label scaled) and in sheet cells, never on P-touch tape. `spool_swatch` means this label again; stored jobs and sheet cells print it as on 1.7.x.
5. **Narrow tape:** on P-touch 3.5, 6 and 9 mm a spool offers `spool_line` (one line), on 9 mm also `spool_two_lines`. The QR code is drawn like the generic templates on that tape. On 9 mm it holds the Spoolman link, on 6 mm the Spoolman short code `WEB+SPOOLMAN:S-<id>` (QR version 1), on 3.5 mm there is no QR code.
6. **No spool data:** when the Spoolman lookup returns no spool data, the spool offers only `spool_basic` (QR, `#<id>`, name) on every medium. Print, batch, preview and render check look the spool up on the server and fall back to `spool_basic` themselves; the job records `content_type_fallback`, the preview answers `X-Labelyard-Fallback`. A client that sends raw data without spool data still gets 422.
7. The layout list of a spool is never empty.
8. Downgrading to 1.7.1 turns `spool_classic`, `spool_tower`, `spool_line` and `spool_two_lines` into `spool_swatch` and `spool_basic` into `qr_two_lines` (migration `20261203s1`, ADR 0034).

## Context

0063 replaced the swatch label because #493 read the maintainer's request as "replace the spool layouts shipped so far". The maintainer meant the generic templates a spool still offered, not the swatch label, which stays wanted (#503). Narrow tape then had no spool layout at all; the maintainer asked for one with a QR code. Spoolman's own scanner reads `web+spoolman:s-<id>` and `…/spool/show/<id>`, not a bare number (Donkie/Spoolman `client_v2/src/lib/utils/spoolCode.ts`).

## Rejected alternatives

- Generic templates as fallback on narrow tape: prints a label that is not offered.
- The Spoolman link on 6 and 3.5 mm: fewer than one printer dot per module, the code does not decode.
- Refusing a cart line without spool data: the hub can look the spool up itself.

## Consequences

- Stored `spool_swatch` jobs from 1.7.x print the swatch label again, not Classic as in the 1.8.0 release candidates.
- The 6 mm code is read by Spoolman and Mainsail, not opened as a link by a phone camera.

## Enforced by

- `backend/tests/unit/services/test_spool_swatch_kind.py::test_the_value_is_not_mapped_to_classic_any_more`
- `backend/tests/unit/services/test_spool_swatch_102.py`
- `backend/tests/unit/services/test_spool_label_narrow.py::test_on_6_mm_the_qr_code_holds_the_short_code_and_decodes`
- `backend/tests/unit/services/test_spool_label_narrow.py::test_on_3_5_mm_there_is_no_qr_code_and_the_text_starts_at_the_front`
- `backend/tests/unit/services/test_print_service_spool_fallback.py::test_a_cart_line_without_spool_data_prints_as_spool_basic_and_says_so`
- `frontend/src/features/lookup/apps.test.ts` ("offers exactly Classic, Tower and Swatch for spoolman, and no generic template")
- `backend/tests/integration/test_migration_20261203s1.py`

## Revisit when

The label designer (#370) can produce spool labels, or #492 adds the per-printer default layout.

## References

- https://github.com/strausmann/labelyard/issues/503
- https://github.com/strausmann/labelyard/issues/493
- https://github.com/strausmann/labelyard/issues/492
- https://github.com/strausmann/labelyard/pull/505
