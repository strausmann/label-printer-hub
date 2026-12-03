<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0061 — Calibration stores the printer's deviation; every calibration print is a numbered run; a saved correction is history

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D17, D34, D35, D45
- **Applies to:** `backend/app/calibration/` (`runs.py`, `history.py`, `codes.py`, `check_sheet.py`, `layout.py`, `probe.py`), `/api/v1/printers/{id}/calibration/{tray}/…` (page, runs, history, restore, check-readings), tables `printer_calibrations`, `calibration_runs`, `calibration_run_counters`, `calibration_history`, `calibration_check_sheets`, `calibration_check_sheet_passes`
- **Supersedes:** 0029
- **Related:** 0053, 0055 (placement uses the offset), 0050 (IPP page printers), 0056 (swap resets calibration), 0034 (migrations; new payload keys only where unknown keys are ignored), 0051 (D31)

## Decision

1. **D17 — calibration stores the printer's deviation around the page centre; the hub applies the inverse.** The stored values (offsets, scale, rotation, within bounded ranges) are what the person measured; when rendering, the hub draws at the inverse. No stored calibration means identity. It belongs to a printer and tray and is valid for every sheet type. A calibration page is printed without correction, on a real sheet, in black only.
2. **D34 — every calibration, check and probe page is a run** (`calibration_runs`: printer, tray, `run_no`, kind `calibration_page`/`check_page`/`probe_page`, job, type version, correction applied (null for a calibration page), check sheet and pass, requested and reported tray, sender, time). The number comes from a counter row per printer and tray taken under the sheet write lock in the transaction that inserts the run; a number is never given out twice, not after a failed submit (it deletes its run and leaves a gap) or after retention. A tray key the printer renames starts again at 1.
3. **Page payloads.** Run number, local time (`HH:MM`) and run id go into the payload's `detail` (ignored as unknown keys by 1.7.x); a retry prints the same number and the list shows `#7 (retry)`. `CalibrationSnapshot` is unchanged.
4. **"Submitted" is derived**, never stored: a run without a job row was not submitted, but only inside the job retention window; an older run without a job row counts as submitted.
5. **Reported tray.** After an IPP job ends the hub asks the printer once for `media-col-actual` (`media-source`). A source that differs from the requested tray is stored as bounded text (64 characters, never interpreted); otherwise the run says "not reported".
6. **Retention:** 1000 runs per printer and tray, oldest first, after a successful submit; a run in flight is neither counted nor dropped; the counter is untouched. Runs, history and check sheets go with the printer; a deleted sheet type leaves them readable.
7. **The run list** (`GET …/calibration/{tray}/runs`, read scope and printer access) returns every run of the tray, newest first, and every retry of a run's job, **without paging**: retention bounds it, D31 does not apply.
8. **A saved correction is a history entry; a save never overwrites one (D45, which supersedes the overwrite part of D17).** `calibration_history` holds one entry per save, revert, reset and import, numbered per printer and tray (`seq`, commit order), written in the transaction that writes `printer_calibrations` under the sheet write lock; that row is the newest entry the renderer reads. A revert writes a new entry with an older entry's values. Existing calibrations were imported as first entries (`imported`). Reset entries are also written when an admin removes a calibrated tray or resolves a swap as `replaced`. Retention 500 entries per printer and tray. History needs `read` and printer access; restore (`POST …/history/{id}/restore`) needs `admin`.
9. **With readings, the stored values are the hub's fit.** A save with readings is fitted again on its measured-on version and stored (`source: fit`) with residuals; a value further than 0.05 mm from the fit is replaced and named. Values typed by hand are stored as sent (`source: manual`).
10. **Check and probe runs are never a correction.** Saving a correction with a check run is refused `422 run_is_a_check_print`, with a probe run `422 run_is_a_probe_print`. Check readings go only to `POST …/check-readings` (admin): they write a `check_print` entry to the sheet-type log and never change the correction or its history.
11. **Jobs link to their entry** through `PagePayload.calibration_history_id`, not through `CalibrationSnapshot` (1.7.x reads it with `extra="forbid"`); jobs from before 1.8.0 belong to an entry by equal snapshot values inside its window.
12. **Check sheets** (`calibration_check_sheets`, `…_passes`) take up to three passes on one sheet; pass 1 is corners and centre. The pass is taken in the same transaction as the run number (`check_sheet` `new` or `next`); a failed submit takes it back. Readings of pass 2 and 3 are attributed through the pass table, not through codes on paper.
13. **Margin text.** A margin block of a calibration or check page is `full` (6 pt), `reduced` (down to 4.5 pt, no warning) or `omitted`; it never goes across the labels, and the layout summary says before printing which block is omitted. The measuring sheet's footer goes into a cell when no margin has room. The page codes carry run, type, version and correction either way.
14. **D35 — the `LYC1` code grammar** (QR alphanumeric, characters `0-9 A-Z : -` only): page `LYC1:<run>:0:<PREFIX>:<version>:<dx_hmm>:<dy_hmm>:<sx_ppm_dev>:<sy_ppm_dev>:<rot_udeg>[:K1][:PX<hmm>][:PY<hmm>][:MT<hmm>][:ML<hmm>]`, cell `LYC1:<run>:<cell>`. Field order is fixed; `<version>` is a separate field (prefixes end in digits); the correction fields are offsets in hundredths of a millimetre, scales in ppm minus 1000000, rotation in micro-degrees, all `0` for an uncorrected page; `:K1` marks pass 1 of a check sheet; `PX/PY/MT/ML` appear only when the value differs from the newest catalog-written version of the type in the database. A printed code is a durable format that later releases must read.
15. **QR floors.** Error correction M; page codes a 10 mm symbol at version 5 at least, cell codes an 8 mm symbol at version 1; a module is never below 0.25 mm. A page code that does not fit is refused `422 calibration_qr_too_large`, never truncated; a cell code that does not fit is left out and the cell prints its number only.
16. **No code a scanner acts on by itself:** no payload contains `@`, `://`, `mailto:`, `tel:`, `sms:`, `WIFI:`, `geo:`, `BEGIN:` or starts with `+` and a digit; every payload starts with `LYC1:`.

## Context

A calibration page was a job and nothing more: after two pages on one tray nobody could tell them apart, a save overwrote the previous correction, and a correction was saved for the requested tray even when the printer took paper from another. Check sheets with several passes and the later photo calibration need a stable record per print and a code that resolves to it.

## Rejected alternatives

- `MAX(run_no) + 1`: deleting the newest run hands its number out again.
- Store "submitted" on the run: a second state that can disagree with the job row.
- Overwrite the calibration row and keep a log beside it: the log and the row can disagree; one write path is safer.
- Let a check run be saved as a correction: its residual would replace the correction it verifies.

## Consequences

- Migration C1 (`20261121c1`) adds the tables and imports one history entry per calibration; its downgrade drops them and leaves `printer_calibrations` untouched.
- A printer without `media-col-actual` shows "not reported" for every run.
- `jobs_count` in the history counts every job printed with an entry; a key without admin scope sees only its own jobs in the filtered list.

## Enforced by

- `backend/tests/integration/calibration/test_runs.py::test_failed_submit_leaves_a_gap_not_a_reuse`, `::test_retention_keeps_1000_runs`, `::test_actual_tray_differs_is_stored`
- `backend/tests/integration/calibration/test_run_counter_concurrency.py`
- `backend/tests/integration/api/test_calibration_history.py::test_values_off_by_0_06_mm_store_the_server_fit_with_client_values_ignored`, `::test_restore_writes_a_revert_entry_with_the_old_values`, `::test_history_retention_500`
- `backend/tests/integration/api/test_sheet_type_log.py::test_the_save_still_refuses_a_check_run`, `::test_check_readings_leave_the_correction_unchanged`
- `backend/tests/unit/calibration/test_codes.py::test_longest_page_payload_encodes_at_5_M`, `::test_run_past_capacity_grows_then_refuses_never_truncates`, `::test_no_payload_matches_an_auto_detect_pattern`
- `backend/tests/unit/calibration/test_check_passes.py::test_pass_1_is_corners_and_centre`
- `backend/tests/unit/test_payloads_readable_by_1_7_1.py`; `backend/tests/integration/calibration/test_probe_page.py::test_the_run_survives_in_a_small_fallback_cell`
- Not enforced: the absence of paging on the run list (rule 7).

## Revisit when

The photo calibration (#333) needs a code field not in `LYC1`, or runs per tray regularly exceed the retention bound.

## References

- Supersedes ADR 0029, which holds the history; restates D17 of ADR 0023.
- Issues: #240, #333, #336, #450, #455; design `docs/superpowers/specs/2026-11-21-milestone-1-8-0-design.md` sections 7.1 to 7.5, 7.8
