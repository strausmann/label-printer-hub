<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0056 — Printers are wired at runtime through one code path, identified by hardware, and say why they are not wired

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D29 (D36 supplies one reason code)
- **Applies to:** `backend/app/services/printer_runtime.py`, `backend/app/services/hardware_identity.py`, the printer reads (`GET /api/v1/printers`, `/{id}`, admin reads), the identity-resolve route
- **Supersedes:** 0024
- **Related:** 0039 (print queue), 0040 (status sources), 0049 (sealed SNMP community, D36), 0050 (IPP page printers), 0053, 0061 (calibration)

## Decision

1. **One wiring path.** `PrinterRuntime` owns `attach`, `detach` and `reconcile`. The lifespan attaches every enabled printer; an admin create, update or disable calls `reconcile`. A printer wired at runtime is wired exactly like one wired at startup (tape: router entry, print service, queue printer, status and tape-change producers with SNMP discovery; IPP: page client, state, queue printer, status producer).
2. **Re-wire only on what wiring depends on.** `wiring_key` lists those fields (enabled, backend, connection incl. SNMP settings, model, IPP trays, IPP timeout). Equal keys need no re-wire; name, label, cut and layout defaults are handed over without one. One exception: a polled printer without a status producer (its start failed) is re-wired even with an equal key.
3. **Ordering.** One lock per printer id serializes attach, detach and reconcile. A producer stops before its printer leaves the queue; producers start only after the runtime starts, so startup never waits for a probe. A failure after a printer joined the queue takes it out again; `stop()` closes the page clients even when the queue stop raises. The runtime owns one `RollTracker` and the set of running reconcile tasks.
4. **A page printer without a status producer is held.** It stays attached, but the queue holds it paused with reason `status-unavailable`. The runtime retries the producer start with the probe backoff; a successful start lifts that pause only, never a user's pause.
5. **Hardware identity.** After each successful probe the status producer reports every identity candidate it saw. The strongest stored kind wins: SNMP serial number, then IPP `printer-uuid`, then MAC address. Comparison is on the stored kind; a probe that reports nothing of that kind never counts as a mismatch.
6. **A different device holds sheet jobs.** A differing reading is recorded beside the stored identity, never over it, and starts a mismatch. While it lasts the queue holds that printer's sheet and calibration pages (not tape jobs, plain page jobs or the test page). An admin resolves it with `same_device` (calibration stays) or `replaced` (calibration is deleted, with a reset history entry, 0061). The hold is re-read from the database on every change, fails closed (a failed read may set a hold, never release one) and is restored after a restart.
7. **Identity values are inventory data for admins.** They appear only in admin views; they are never logged and never sent in events (the SSE event carries the flag and its start time).
8. **D29 — a printer that could not be wired says so.** Per printer id the runtime keeps the last wiring failure (fixed reason code and time) in memory only; a restart retries the wiring anyway. Both printer reads carry `wiring` (`wired`, `not_wired`, `disabled`), `wiring_reason` and `wiring_at`, additive with defaults. `disabled` is the operator's choice and has no reason.
9. **Reasons are fixed codes, never error text** (the text of a discovery error names the device address, CWE-209). Mapped by exception class, first match wins: `secret_undecryptable` (the sealed SNMP community cannot be opened, D36), `model_unknown`, `discovery_failed` (`SnmpDiscoveryError`, `PySnmpError`, `PyAsn1Error`, `OSError`), `invalid_config` (`ValueError`), else `unexpected`, which is also logged at ERROR with its traceback. A client reads an unknown code as "not wired for a reason this version does not name".
10. **A read during a re-wire reports the state the printer had when the re-wire began**, so a save never flashes "not wired" on a healthy printer. Saving the printer again re-wires it, so a corrected address needs no restart.

## Context

Until 1.4.x printers were wired once at startup, so an added, changed or disabled printer did nothing until a restart (#224); two paths would have drifted. Calibration belongs to a printer and tray, so a swapped device behind the same address silently applied the old calibration to a different machine (#231). A printer that failed to wire left only a log line (#401).

## Rejected alternatives

- Keep startup wiring and require a restart after a change: the cause of #224.
- Identify printers by address only, warn on a model change: a swap to the same model goes unnoticed.
- Store the wiring state in the database: a restart retries anyway, a stored state would be stale.
- Return the exception text as the reason: it names the device address.

## Consequences

- Printer changes take effect immediately, including status polling and disable.
- Sheet and calibration pages of a swapped printer wait for an admin; tape jobs and the test page do not.
- Printers that report no identity at all (no serial, UUID or MAC) are not protected against swaps.

## Enforced by

- `backend/tests/unit/services/test_printer_runtime.py::test_detach_stops_producer_before_queue_removal`
- `backend/tests/integration/api/test_printer_live_wiring.py::test_concurrent_reconcile_single_producer`, `::test_rename_does_not_rewire`
- `backend/tests/integration/test_identity_mismatch.py::test_missing_identity_never_mismatches`, `::test_the_hold_fails_closed_when_the_reread_raises`
- `backend/tests/integration/api/test_identity_hold.py::test_sheet_print_refused_on_mismatch`, `::test_tape_and_plain_page_jobs_still_print_on_mismatch`
- `backend/tests/integration/api/test_identity_resolve.py::test_resolve_replaced_resets_calibration`, `::test_read_key_sees_no_hardware_id`
- `backend/tests/unit/services/test_printer_runtime_wiring.py::test_the_failure_keeps_no_exception_text`, `::test_a_save_does_not_flash_not_wired_on_a_wired_printer`, `::test_undecryptable_community_leaves_the_printer_not_wired_with_secret_undecryptable`
- `backend/tests/integration/api/test_printer_wiring_field.py::test_printer_read_reports_not_wired_without_the_exception_text`

## Revisit when

A printer family reports no identity of any kind, or wiring needs state that must survive a restart.

## References

- Supersedes ADR 0024, which holds the history.
- Issues: #224, #231, #252, #263, #401, #412
- Code: `backend/app/services/printer_runtime.py`, `backend/app/services/hardware_identity.py`
