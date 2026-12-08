<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0065 — A check print may suggest a sheet geometry; only an admin applies it, as a new version

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** Björn Strausmann
- **Decision labels:** D48
- **Applies to:** `backend/app/calibration/suggest.py`, `POST /api/v1/printers/{id}/calibration/{tray}/fit` (optional `run_id`), `POST /api/v1/sheet-types/{key}/versions/from-suggestion`, the feedback link of a sheet type
- **Related:** 0061 (check runs, fit), 0053 (D14 versions), 0064 (log), 0055 (zones)

## Decision

1. **A suggestion needs a check print.** `fit` with a `run_id` answers a `suggestion` only for a check run whose correction was measured on another sheet type or version. For the same type, or a correction of unknown origin, it answers none (`same_type` or a reason), because then the readings carry no geometry information.
2. **The method is fixed.** A least-squares line over the gaps along each axis gives the pitch (slope) and the margin (intercept); what the line does not explain is reported as `uneven`. A proposed value that differs from the stored one by less than 5 hundredths of a millimetre is `null`. A proposal that moves a row under a preprinted zone, or leaves the page, is not offered.
3. **A suggestion changes nothing.** `fit` and the live fit in the web app never write. Applying is `POST …/versions/from-suggestion` (admin): it adds version n+1 (D14) with the run's geometry and the given values, and a change note that names only the run number, because the note goes into exports and feedback issues. Errors: `422 run_not_for_this_type`, `422 run_not_a_check_print`, `409 run_version_not_current`.
4. **The application is logged** as a `new_version` entry with printer, tray, run and the correction of the check print (0064).
5. **The feedback link** of a type carries the proposed values and names the run by its number only in its `observed` field, never by printer or tray.

## Context

On a calibration page a pitch error and a margin error cannot be told apart from the printer's scale and offset; the affine fit absorbs both. A check print is drawn through a correction measured elsewhere, so what remains in its readings is the sheet's own geometry.

## Rejected alternatives

- Apply the suggestion automatically: a bad reading would rewrite a verified geometry without a person looking.
- Fit pitch and margin on the calibration page: the two are linear in the gap index and cannot be separated there.
- Write the readings into the correction: a correction belongs to a printer and tray, not to a sheet type (0061).

## Consequences

- A person measures once on a calibration page, then checks on the target sheet; the hub proposes, the admin decides.
- Hub-wide geometry changes always pass through a new version and its log entry.

## Enforced by

- `backend/tests/unit/calibration/test_suggest.py::test_compensated_printer_offset_and_scale_suggest_no_change`, `::test_changes_below_5_hmm_are_reported_as_none`, `::test_same_type_correction_gives_no_suggestion`
- `backend/tests/integration/api/test_fit_with_run.py::test_apply_suggestion_adds_a_version_admin_only`, `::test_a_suggestion_that_moves_a_row_under_a_zone_is_refused`, `::test_apply_refuses_a_run_that_gives_no_suggestion`

## Revisit when

The photo calibration (#333) measures geometry directly, or suggestions are offered for more than pitch and margins.

## References

- https://github.com/strausmann/labelyard/issues/240
- https://github.com/strausmann/labelyard/pull/448
