<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0054 — Sheet cells are reserved at job creation, used on completion, unconfirmed when the outcome is unknown

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D15
- **Applies to:** `backend/app/sheets/reservation.py`, `outcome.py`, `sweep.py`, `POST /api/v1/jobs/{id}/release-cells`, `/api/v1/sheets/{code}/cells/*`
- **Supersedes:** 0023
- **Related:** 0053 (archive), 0055 (sheet code and feed mark), 0039 (print queue), 0050 (IPP page printers), 0033 (public QR form)

## Decision

1. **Reserve at job creation.** Planning the cells and inserting the `reserved` rows happen in one transaction; the composite key is the guard. Two clients picking the same cell: the loser gets `409 cells_taken`, or `409 plan_changed` when it sent the plan it saw. Free cells are the total minus every stored cell, so `reserved` and `unconfirmed` cells are not free.
2. **Use on completion.** When the printer reports the page job done, its cells become `used` (`printed_at` and `sheets.last_used_at` set). `id_printed` and `feed_mark_printed` are set in the same transaction, so used cells never exist with a code or mark that is "not printed".
3. **One rule for how a job ends, used by every path.** A job that ended without having printed (failed or cancelled, not started, not interrupted) frees its cells. A job that may have printed (started, interrupted, `failed_restart`, outcome unknown, cancelled after it started) leaves them `unconfirmed`; the hub never guesses whether paper was marked. The person confirms "printed" or "not printed" per cell or for all (`cells/resolve`, `cells/resolve-all`).
4. **One function decides** for the job's outcome handler, the startup sweep, the periodic sweep (every 300 s; it spares jobs the queue still holds and job-less rows younger than 30 s) and the admin release. Every call is one write transaction under the sheet write lock, touches only `reserved` rows, changes nothing twice and publishes `sheet.updated` after the commit.
5. **Recovery.** A queued sheet page prints after a restart only while every cell it prints is still `reserved` for that job.
6. **Admin release (`POST /api/v1/jobs/{id}/release-cells`, admin).** Settles the `reserved` cells of a job that is not running: a queued job the queue would not print and that never started frees them and ends `cancelled` with error `cells_released`; a job the queue holds as printing, or a row `printing` that the queue lost, leaves them `unconfirmed` (`409 job_running` while the queue holds it as runnable or at the printer); failed, cancelled and `failed_restart` jobs follow rule 3; a `done` job makes them `used`; a job with no row is `unconfirmed`. A job with no row and no queue entry answers `409 job_pending` while a page print is being submitted (its cells may be that print's), `404` when it holds no cells either. The result is recorded in `jobs.result.cells_released`; a second release changes nothing.
7. **A retry reuses the job's own cells** and answers `409` for a `done` job, `cells_unconfirmed` while a cell waits, `cells_taken`, `sheet_discarded` or `sheet_purged`; nothing is reserved in those cases.
8. **The label of a cell is remembered.** The label drawn for a cell is stored when it is reserved (source, ref, purpose, content type, label data, layout). `GET /api/v1/sheets/{code}/cells/{n}` (read scope) returns it; `recorded` is false for a free cell, a hand-marked cell, the sheet code cell and every cell printed before 1.8.0. A caller that is not an admin gets every QR in its public form (0033). "Print again" looks an integration item up again and prints any other label from its stored data. A retry of a sheet page (`POST /api/v1/jobs/{id}/retry`) that would print a stored label whose QR names an address the hub withholds from the caller, in any cell of the page, is for an admin key only: any other key gets `403 insufficient_scope` with `error_detail.reason` `qr_withheld`, whatever the UI offers.

## Context

A sheet is used over several print runs, and a page job can fail in ways the hub cannot see (a jam, a restart, a printer that dropped the job). Marking a cell used when a job is accepted wastes cells of failed jobs; marking it free after an unknown outcome prints a second label onto paper that may already carry one.

## Rejected alternatives

- Mark cells used when the job is accepted: a failed job wastes cells.
- Free every cell of a job that did not finish: a page that may have printed would get a second label on top.
- Decide per path (handler, sweeps, release) separately: the paths drifted; a cancelled job that had started freed its cells (found in the 1.8.0 audit).

## Consequences

- The `unconfirmed` state has a UI path ("printed" / "not printed") and is part of every sheet view.
- A job that fails after the printer started always costs the person one confirmation click.
- The release is the admin's way out when a job's outcome never reached its cells.

## Enforced by

- `backend/tests/unit/sheets/test_outcome.py::test_started_failure_unconfirmed`, `::test_clean_failure_frees`, `::test_interrupted_code_is_unconfirmed_even_when_started_is_false`
- `backend/tests/unit/sheets/test_sweep_cancelled_started.py` (the sweeps follow the same rule)
- `backend/tests/unit/sheets/test_release_cells.py::test_queued_not_runnable_frees`, `::test_printing_held_by_queue_is_409`, `::test_failed_started_unconfirmed` (one test per row of the matrix)
- `backend/tests/integration/api/test_release_cells.py::test_non_admin_403`, `::test_release_racing_the_sweep_settles_each_cell_once`, `::test_release_waits_for_a_print_still_being_submitted`
- `backend/tests/unit/sheets/test_reservation.py::test_explicit_taken`, `::test_plan_changed_writes_nothing`
- `backend/tests/integration/api/test_cell_labels.py::test_old_cell_has_no_label_and_says_not_recorded`
- `frontend/src/features/sheets/CellPanel.test.tsx` "a raw label whose code is withheld from the key is not offered to print again" (the UI side of the admin-only reprint)
- `backend/tests/integration/api/test_retry_withheld_qr.py`: `test_a_print_key_cannot_print_a_withheld_code_again`, `::test_an_admin_key_prints_a_withheld_code_again`, `::test_a_page_without_a_withheld_code_is_retried_by_a_print_key`, `::test_a_withheld_code_in_a_later_cell_counts_too` (rule 8, the `403`; PR #490)

## Revisit when

A printer reports per-page results reliably enough that `unconfirmed` is no longer needed for IPP page jobs.

## References

- Supersedes ADR 0023, which holds the history.
- Issues: #150, #248, #282, #298, #461, #463, #465, #490 (server-side enforcement of rule 8); spec `docs/superpowers/specs/2026-11-21-milestone-1-8-0-design.md` section 8.2
