<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0062 — A tape print counts only when the printer confirms it

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D27
- **Applies to:** `backend/app/printer_backends/tape_confirmation.py`, `post_send.py`, `exceptions.py`, `brother_ql_backend.py`, `ptouch_backend.py`, `backend/app/services/print_queue.py`, `printers.print_confirmation`
- **Supersedes:** 0030
- **Related:** 0039 (print queue), 0040 (status sources by phase), 0050 (IPP client, page printers), 0056 (wiring of tape printers), 0038 (printer models)

## Decision

1. **Before sending**, one SNMP read per send call (a batch is checked once, never on the print connection) refuses with nothing sent: any blocking error bit (`noPaper` is `tape_empty`, `doorOpen` is `printer_cover_open`, every other bit of `HARD_ERROR_FLAGS` is `printer_error`), no tape (`no_tape_loaded`), a different width (`tape_mismatch`), a die-cut roll on a QL (`media_type_mismatch`), and a label longer than the tape allows (`nothing_sent`). The read is kept for the job record (`loaded_roll`) and its label counter for the check after sending.
2. **The channel is decided per printer by a test print and stored** (`ConfirmationRecord` in `printers.print_confirmation`): `confirm_transport` is `ipp` only when the test label went out as an IPP Print-Job and reached job state 9, else `raw`; `label_counter` says whether the counter rose by exactly the labels sent; `ipp_incomplete` keeps a printer on TCP/9100 after an IPP test job it took but did not complete; `counter_off` records that the counter is not read (rule 8). A printer without a record is probed once per backend instance.
3. **Transport.** With `confirm_transport: ipp` both raster backends send the unchanged Brother raster bytes as an IPP Print-Job (`document-format: application/octet-stream`) through `TapeIppTransport` and the hub's own IPP client (0050). Every printer without IPP stays on TCP/9100. A Print-Job the printer refuses goes out over 9100; a job the printer accepted is never sent again over 9100. `ipp` printer rows never enter the tape wiring; page printers still get PDF only.
4. **After sending the hub waits for the printer's confirmation.** IPP: the job state is polled until final (`9` printed, `8` aborted, `7` canceled, with `job-impressions-completed` as the count); the counter, if read, is a second witness and IPP wins. Without IPP the label counter is polled until it rose by the labels sent and the printer is idle, or held still for 3 reads. The wait is bounded by 15 s plus 8 s per label plus the label length at 20 mm/s, and goes on while the printer still reports `printing`, up to twice that.
5. **A shortfall fails the job.** An aborted or canceled IPP job, or a counter that did not rise by the labels sent in time, raises `LabelsNotConfirmedError`: the job fails with `labels_not_confirmed` and the message "x of y labels printed". A blocking error bit reported at the same time raises that error instead, carrying the printed count; confirmed labels stay `done` and the printer pauses.
6. **An outcome the hub cannot learn pauses the printer.** An IPP job with no final state in time is cancelled (best effort, the queue may cancel its own IPP job only for this). When the cancel fails, the labels may still print: the job ends `outcome_unknown` and the printer is paused until someone checked it, for a single job as for a tape run. A counter that rose by exactly the labels sent overrides this.
7. **A counter that cannot be read never fails a job.** A counter missing, gone down or jumped by more than the labels plus 50 is logged and accepted as printed; after 5 unanswered reads in a row the wait ends early and the labels count as printed with a warning, so an unreachable printer does not hold the worker.
8. **A printer without the counter stops being asked.** After 3 reads in a row refused by the agent (`noSuchName`, `noSuchObject`, `noSuchInstance`) the hub stops reading the counter (`counter_off`, channel `none`); it asks again after an hour, when it answers, or at the next test print.
9. **A backend that reports no label count** gets one SNMP read 1 s after sending and fails the job only on blocking bits that are new compared with the read before sending; when that read gets no answer, a single job stays `done` and a tape run's group is `outcome_unknown`.
10. **Queue rules that stay.** A user cannot cancel a tape job that is `printing`; on TCP/9100 nothing is cancelled mid-print. `outcome_unknown` is a pause reason for single jobs too.

## Context

Neither print library reads anything back over the network (`brother_ql` reports `sent` after writing, `ptouch` only writes), so until 1.7.0 a tape job was `done` when its bytes were on the wire: a jam, a roll that ran out halfway or a refused job was reported as printed, and follow-up labels went out after it. #393 measured two ways a Brother tape printer can say what it printed, on a QL-820NWB and a PT-P750W: the IPP job state with an impression count, and the SNMP label counter `prtMarkerLifeCount`.

## Rejected alternatives

- Keep "sent is printed" with the SNMP reads of #389: a printer that prints nothing without an error bit is reported as printed.
- IPP only: not every tape printer takes `application/octet-stream` or answers the job operations.
- Label counter only: no job identity and no cancel.

## Consequences

- Every tape send waits for the confirmation, so a job ends later; the timeouts are first values from two printers.
- Error codes `labels_not_confirmed` and `outcome_unknown`.
- The test print is where a printer's channel changes; a printer whose IPP test job did not complete stays on TCP/9100 until the next test print.

## Enforced by

- `backend/tests/unit/printer_backends/test_label_confirmation.py::test_a_counter_that_never_gets_there_fails_with_printed_and_expected`, `::test_a_missing_counter_counts_as_printed_with_a_warning`
- `backend/tests/unit/printer_backends/test_tape_ipp_transport.py::test_a_printer_without_octet_stream_gets_tcp_9100`, `::test_an_aborted_job_fails_with_the_impressions_it_completed`, `::test_a_failed_cancel_without_every_label_counted_is_unknown`
- `backend/tests/unit/printer_backends/test_counter_gate.py::test_consecutive_refusals_switch_it_off`
- `backend/tests/unit/printer_backends/test_post_send.py::test_only_a_bit_new_after_sending_fails_the_job`, `backend/tests/unit/printer_backends/test_pre_send_refusals.py`
- `backend/tests/unit/services/test_print_confirmation_round2.py` (pause on `outcome_unknown`)

## Revisit when

A tape printer reports per-label results in a better channel, or the timeouts misfire on a third model.

## References

- Supersedes ADR 0030, which holds the history.
- Issues: #277, #389, #393, #398
- Code: `backend/app/printer_backends/tape_confirmation.py`, `post_send.py`, `exceptions.py`
