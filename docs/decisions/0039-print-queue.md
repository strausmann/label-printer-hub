<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0039 — Every print goes through a persistent per-printer queue, and a tape job is done only when the printer confirms it

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `backend/app/services/print_queue.py`, `backend/app/services/job_store*.py`, `backend/app/repositories/jobs.py`, `backend/app/models/job.py`, `POST /api/v1/print`, `/api/v1/jobs/*`, `/api/v1/printers/{id}/pause|resume|queue/clear`, `POST /api/v1/printer/resume`
- **Supersedes:** 0005
- **Related:** 0040 (status sources), 0050 (IPP page printers), 0062 (how a tape print is confirmed), 0056 (printer wiring), 0051 (`/api/v1`)

## Decision

1. **One queue and one worker per printer.** The worker owns the printer's connection and sends one job at a time. A TCP/9100 raster stream takes a single job, rejects a second connection and accepts no command until the print ends, so concurrent requests (webhooks, UI) are serialised, never lost.
2. **Persist first.** A job is written to SQLite, then queued. `POST /api/v1/print` answers `202` with the job id and state `queued`; `GET /api/v1/jobs/{id}` and the event stream (0043) report the transitions.
3. **Job states** are `queued`, `printing`, `done`, `failed`, `cancelled` and `failed_restart`. A job moves `queued` to `printing` to `done` or `failed`, or `queued` to `cancelled`. There is no `paused` job state and no job priority.
4. **A tape job is `done` only when the printer confirms the labels** (0062): through the IPP job state when the printer takes the raster bytes as an IPP Print-Job, else through its label counter. A shortfall fails the job with `labels_not_confirmed` ("x of y labels printed"). An outcome the hub cannot learn ends the job `outcome_unknown` and **pauses the printer**, for a single job as for a run, until someone checked it.
5. **No cancel once a tape job is printing.** `POST /api/v1/jobs/{id}/cancel` cancels a `queued` job and answers `409` for any other state. The only exceptions: a page job (IPP printer) that the printer already holds is cancelled at the printer with Cancel-Job (`202`; it ends `cancelled`, or `failed` when the page had started), and the hub may cancel a tape job it sent over IPP only to stop one whose confirmation did not come.
6. **No pause of a single job.** `POST /api/v1/jobs/{id}/pause` and `/resume` answer `501`. What pauses is the **printer**: manually (`POST /api/v1/printers/{id}/pause`, kept across a restart) or automatically after a recoverable printer error (tape empty, cover open, tape mismatch, printer offline) or an unknown outcome. The running job finishes; no new job is picked. `POST /api/v1/printers/{id}/resume` and `POST /api/v1/printer/resume` release it (the second answers `409` for a printer that is already active).
7. **Retry** (`POST /api/v1/jobs/{id}/retry`) clones a `failed`, `failed_restart`, `cancelled` or `done` job into a new `queued` job whose payload carries `retry_of`, the id of the original; it answers `409` for a `queued` or `printing` job. The original stays untouched.
8. **Clear queue** (`POST /api/v1/printers/{id}/queue/clear`) cancels every `queued` job of the printer, including those waiting behind a paused printer; `printing` jobs are left alone. An API key without admin scope cancels only the jobs it submitted.
9. **Restart recovery.** Before the workers start, a manual printer pause is applied. A tape job that was `printing` becomes `failed_restart` (`printer_interrupted`): the printer may or may not have printed it. `queued` tape jobs are re-queued in their original order and print without user action; rows of one tape run (`payload.tape_run.run_id`) come back as one batch, so the printer feeds the run with one pre-roll. A label of a tape run that waited for the user's confirmation fails with `tape_run_interrupted`, since that confirmation is not kept. `printing` page jobs stay as they are: the IPP printer still holds them and the queue resumes or settles them.
10. **Batch limits.** `POST /api/v1/print/{printer}/batch` takes 1 to 500 items, each with 1 to 10 copies. A tape batch is one run with one batch id, printed in sub-jobs of at most 50 labels; each further sub-job waits for `POST /api/v1/batches/{batch_id}/continue`, so the tape can be checked or changed. Inside a sub-job the labels go out in groups of 10, one print call each, with a status check after every group: when the tape runs out, at most one group has an unknown outcome.
11. A job that has ended leaves the queue's memory after an hour (`job_retention.evict_finished`); its row stays in SQLite and the API reads it from there.

## Context

A Brother raster printer takes one job on TCP/9100 and cannot be cancelled or queried mid-print, yet the hub receives concurrent requests from several integrations and the UI. Neither print library reads anything back over the network, so "bytes sent" was reported as "printed" until 1.7.0; the printer's confirmation (0062) closes that gap, and an outcome that cannot be learned must stop the printer rather than let follow-up labels go out.

## Rejected alternatives

- Direct print without a queue: concurrent submissions race, the second connect is rejected, jobs are lost on a busy hub.
- An external queue (Redis, RabbitMQ): a service to deploy for a handful of printers and under 100 jobs a day.
- Per-job pause and a job priority: designed originally, never built; the printer-level pause covers the need.

## Consequences

- The queue is in process memory plus SQLite; scaling to several hub processes would need a different queue (0047 runs one process).
- A hub restart may fail one job that was printing (`failed_restart`); the user decides whether to retry.
- Every tape send waits for the confirmation, so a job ends later than the send.
- An API key without admin scope sees and clears only its own jobs.

## Enforced by

- `backend/tests/unit/services/test_print_queue_cancel.py::test_cancel_printing_job_is_refused_and_not_persisted`, `::test_clear_queue_leaves_printing_job_alone`
- `backend/tests/unit/api/test_jobs_routes.py::test_cancel_printing_job_returns_409`, `::test_pause_returns_501`, `::test_resume_returns_501`, `::test_retry_clones_failed_job`, `::test_retry_printing_job_returns_409`
- `backend/tests/integration/test_print_queue_recovery.py::test_start_marks_printing_as_failed_restart`, `::test_start_reenqueues_queued_jobs_in_fifo_order`, `::test_recovery_rebatches_a_run`
- `backend/tests/unit/services/test_print_queue.py::test_worker_pauses_printer_on_recoverable_error`, `backend/tests/unit/services/test_print_queue_lazy_recovery.py::test_paused_printer_prints_no_recovered_job`
- `backend/tests/unit/services/test_print_confirmation_round2.py::test_a_single_job_whose_outcome_is_unknown_pauses_the_printer_like_a_run` (rule 4)
- Rule 8: `backend/tests/unit/api/test_printers_routes.py::test_clear_printer_queue_cancels_only_queued_jobs`; owner-only clear: `backend/tests/integration/test_clear_races.py::test_own_clear_does_not_cancel_a_row_the_worker_took`. Rule 11: `backend/tests/unit/services/test_job_retention.py::test_finished_jobs_are_evicted`. Rule 10: `backend/tests/unit/test_batch_schema.py::test_batch_request_caps_at_500`, `backend/tests/unit/services/test_print_queue_tape_runs.py::test_a_sub_job_goes_out_in_groups_with_a_check_after_each`, `backend/tests/unit/services/test_print_service.py::TestSubmitBatchJobCopies::test_labels_past_the_first_sub_job_await_a_confirmation`.

## Revisit when

A printer family appears that takes a second job while printing or can cancel mid-print over its raster transport, or the hub has to run as more than one process.

## References

- Supersedes ADR 0005, which holds the history (amendments 2026-11-21 job states and retry link as built, #226 `/api/v1`; updates 1.5.0 and 1.5.x on recovery); its amending ADRs 0020 (IPP cancel) and 0030 (confirmed tape prints) are restated here.
- Issue [#13](https://github.com/strausmann/labelyard/issues/13) (queue), [#389](https://github.com/strausmann/labelyard/issues/389), [#393](https://github.com/strausmann/labelyard/issues/393), [#277](https://github.com/strausmann/labelyard/issues/277) (tape runs), [#294](https://github.com/strausmann/labelyard/issues/294) (jobs of other keys).
- Brother Raster Command Reference v1.02, sections 1 and 5.
