<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0040 — The hub learns a tape printer's status from SNMP, never from commands on the print connection

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `backend/app/services/producers/status_probe_producer.py`, `backend/app/printer_backends/snmp_helper.py`, `backend/app/printer_backends/post_send.py`, `backend/app/printer_backends/tape_confirmation.py`, `backend/app/services/status_freshness.py`, `GET /api/v1/printers/{id}/status|tape`
- **Supersedes:** 0006
- **Related:** 0039 (queue), 0038 (drivers, identification), 0050 (IPP status of page printers), 0062 (confirmation after sending), 0056 (wiring)

## Decision

1. **SNMP v2c on UDP/161 is the only status channel of a tape printer.** The hub sends nothing on the TCP/9100 print connection except the job; in particular it does not use `ESC i S` as a network status source. SNMP also works while a print runs, because it uses its own socket.
2. **Idle and dashboard status** comes from one probe loop per printer (`StatusProbeProducer`), every `sse_probe_interval_s` (default 30 s, configurable), writing `printer_status_cache` and publishing `printer.status` when something changed (status, error bits, online flag). `GET /api/v1/printers/{id}/status` reads that cache and never contacts the printer. A status older than `max(90 s, 3 x interval, 2 x longest backoff)` counts as stale.
3. **Tape changes** are derived from the same probe by `TapeChangeProducer`; there is no second polling loop. SNMP reports the tape width but not its colour, so the person tells the hub the colour of a new roll (the roll record).
4. **Before a print** the hub reads SNMP twice and refuses, with nothing sent, on a blocking state: once at submit (the loaded tape width the label is drawn for, recorded as `payload.loaded_roll`) and once right before sending (once per send call; a batch is checked once). Refusals: a blocking error bit (`noPaper` is `tape_empty`, `doorOpen` is `printer_cover_open`, every other bit of `post_send.HARD_ERROR_FLAGS` is `printer_error`), no tape (`no_tape_loaded`), a different width (`tape_mismatch`), a die-cut roll on a QL (`media_type_mismatch`). The read before sending is kept as the job's `loaded_roll`.
5. **After sending**, the hub waits for the printer's confirmation (0062): the IPP job state or the label counter (`prtMarkerLifeCount`, read over SNMP before and after). The first SNMP read after sending is `POST_SEND_SETTLE_S` (1 s) after the send, and a blocking bit counts against the job only when it is new compared with the read before sending, so a sticky bit never yields a printed-but-failed label. A counter that cannot be read never fails a job.
6. A printer's model and hardware identity are read over SNMP (the PJL string and the model value; 0038, 0056).
7. Page printers (IPP) are probed over IPP by their own producer (0050); this ADR governs tape printers.

## Context

Brother printers offer three channels: `ESC i S` on TCP/9100, automatic status notifications during a print, and SNMP. The raster reference forbids commands during a print, and a live spike on a PT-P750W and a QL-820NWB (#229) found that `ESC i S` gets no answer within 8 seconds over the network with or without the invalidate and initialise prefix. Neither print library reads anything back over the network, so SNMP is the one channel that always works and never touches the print connection.

## Rejected alternatives

- `ESC i S` polled over TCP/9100: forbidden during a print, no answer over the network on the tested models.
- Passive reading of the print connection during a print: the libraries do not read back; nothing arrives to be read.
- SNMP polling at 1 s to wake a sleeping printer: not built; the single 30 s loop is what runs.

## Consequences

- A tape printer without `snmp.discover` has no probe loop; `GET /api/v1/printers/{id}/tape` answers 404 "Not polled".
- SNMP carries no media type code, only the media text (`prtInputMediaName`); an unrecognised text is never refused, and each roll change is logged at INFO with the reported text and the kind read from it.
- Not verified on hardware: which bit a QL-820NWB sets after refusing a job for the wrong roll type, and whether it is visible one second after the send.
- The 32-byte status block parser and `PrinterModel.query_status()` remain in the code but no production path calls them.

## Enforced by

- `backend/tests/unit/services/test_status_probe_producer.py` (change-only publishing, offline event, one tape event per change)
- `backend/tests/unit/services/test_status_freshness.py::test_stale_after_floor_and_multiple`
- `backend/tests/unit/printer_backends/test_post_send.py::test_only_a_bit_new_after_sending_fails_the_job`, `::test_the_check_waits_before_it_reads`, `::test_the_blocking_bits_map_to_their_codes`
- `backend/tests/unit/printer_backends/test_pre_send_refusals.py::test_a_sticky_error_bit_refuses_a_ptouch_print_before_sending`
- `backend/tests/unit/services/test_print_service.py` (no tape, tape empty, cover open refused at submit)
- Rule 1 (no `ESC i S` use) is not enforced by a test.

## Revisit when

A printer model answers `ESC i S` reliably over the network and a status field is needed that SNMP does not carry, or the SNMP probe interval proves too slow for tape-change feedback.

## References

- Supersedes ADR 0006, which holds the history (amendments 2026-11-10 #252 spike, 2026-11-17 #389 reads around the send); its amending ADR 0030 (the phase after sending) is restated here and in 0062.
- Issues: [#229](https://github.com/strausmann/labelyard/issues/229) (spike), [#252](https://github.com/strausmann/labelyard/issues/252), [#389](https://github.com/strausmann/labelyard/issues/389), [#393](https://github.com/strausmann/labelyard/issues/393), [#14](https://github.com/strausmann/labelyard/issues/14) (event bus).
- Brother Raster Command Reference v1.02, sections 1, 4 and 5.
