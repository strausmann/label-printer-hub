<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0050 — Page printers are a backend kind (IPP) driven by the hub's own client

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D18
- **Applies to:** `backend/app/printer_backends/ipp/`, `printers.backend` (`ptouch`, `brother_ql`, `ipp`), `POST /api/v1/admin/printers/ipp/probe`, `backend/app/api/routes/admin_printers_api.py`, `printer_trays` and `printer_calibrations`, `backend/app/main.py` (tape wiring), `backend/app/printer_backends/tape_confirmation.py` (IPP transport of tape printers)
- **Supersedes:** 0020
- **Related:** 0038 (printer models for Brother raster families), 0039 (queue and its cancel rule), 0062 (confirmed tape prints over IPP), 0053, 0054 (sheet archive prints on page printers), 0056 (wiring), 0051 (`/api/v1` paths)

## Decision

1. Printer families beyond the Brother raster protocol are **backend kinds**, not model plugins. `printers.backend` accepts `ptouch`, `brother_ql` and `ipp` (D18). An `ipp` printer has no `PrinterModel` plugin, no SNMP discovery and no cut defaults (a sent value is ignored); `model` is informational and filled from `printer-make-and-model`.
2. `ipp` rows never enter the tape wiring (backend router, model resolution, SNMP producers). Every tape route refuses an `ipp` printer with `409 media_kind_mismatch`; the server enforces it, not the UI.
3. The hub drives IPP with its own client, `backend/app/printer_backends/ipp/`, over `httpx`: Get-Printer-Attributes, Print-Job, Get-Job-Attributes, Get-Jobs, Cancel-Job and Validate-Job. Every exchange is bounded: a 1 MiB response cap (a larger declared length is refused before reading), timeouts, no redirects, no proxy from the environment. It adds no dependency.
4. A page printer is sent PDF only (`application/pdf`); the hub renders every page itself. A printer that does not list PDF in `document-format-supported` cannot be saved (`409 ipp_pdf_unsupported`).
5. The same client also serves tape printers (0062): it sends the unchanged Brother raster bytes as a Print-Job with `application/octet-stream` to a tape printer whose test print confirmed that channel, and may cancel such a job to stop one whose confirmation did not come. A tape printer is never sent PDF.
6. **Cancel.** For an `ipp` printer the hub may cancel a job the printer already holds, including one that is printing; the queue follows the cancel to its final state. For a raw TCP/9100 stream there is still no mid-print cancel (0039).
7. A page printer is configured in the UI (D6 of 0049): the admin enters the URI (`ipp`, `ipps`, `http`, `https`; no user info, no fragment), TLS verification (on by default, may be off for a self-signed certificate) and trays. Saving probes the printer; nothing is saved when it is unreachable (`409 ipp_unreachable`), lacks PDF, or does not report a configured tray (`422 tray_unknown`).
8. `POST /api/v1/admin/printers/ipp/probe` reads a printer live and answers a bounded summary. It is admin only, takes the four schemes without user info, and its errors never repeat the URI or the printer's answer beyond the IPP status name. It is an SSRF surface by nature and stays on that fence.
9. The IPP URI is shown to admin callers only; other callers of the printer routes see `{"tls_verify": …}` (a tape printer: `{}`). Page-job events and responses never carry the printer address.
10. Trays are stored in `printer_trays`, replaced as a whole when the admin saves them; a tray's calibration lives in `printer_calibrations` and goes with a tray that is removed. IPP authentication is out of scope: the hub stores no IPP credentials.

## Context

The sheet archive prints label sheets on ordinary office page printers. They are many vendors and models, speak IPP (RFC 8010/8011), which describes the printer's own capabilities (formats, media, trays, state), take whole documents instead of raster lines, and keep their own job queue that IPP can query and cancel. A plugin per model would be pointless: the protocol is model-agnostic and the PJL identification of the raster families does not exist for them.

## Rejected alternatives

- `pyipp`: built on `aiohttp` (a second HTTP stack) and designed for status reading.
- CUPS / `pycups`: needs CUPS in the image or on the host and brings the driver layer back.
- A `PrinterModel` plugin per page printer: a plugin for nothing, as the protocol is model-agnostic.

## Consequences

- The hub owns an IPP codec; it is tested with synthetic fixtures and a fake printer and checked against CUPS' `ippeveprinter` and `ipptool`.
- Code that wires tape printers filters `ipp` rows out; every tape route refuses them.
- The probe is reachable by admins only; its bounds are the client's bounds.

## Enforced by

- `backend/tests/integration/api/test_admin_printers_ipp.py`: `test_probe_needs_admin`, `test_probe_refuses_bad_uri_without_echo`, `test_probe_bad_response_does_not_echo_the_answer`, `test_create_refused_without_pdf`, `test_create_refused_when_unreachable`, `test_create_refused_tray_unknown`, `test_create_ignores_cut_defaults_for_ipp`, `test_ipp_model_optional_and_filled`, `test_ipp_uri_hidden_from_read_keys`, `test_tape_routes_refuse_page_printer`, `test_lifespan_ignores_ipp_rows_for_tape_wiring`, `test_removed_tray_loses_its_calibration_and_a_re_added_one_starts_clean`
- `backend/tests/unit/printer_backends/ipp/test_client.py`: `test_response_exactly_at_the_cap_is_read`, `test_declared_length_over_the_cap_is_refused_before_reading`, `test_redirect_is_not_followed`
- `backend/tests/integration/api/test_page_job_cancel_api.py::test_cancel_route_tracked_page_job_sends_cancel_job`, `::test_job_responses_and_events_never_carry_the_printer_address`
- `backend/tests/unit/printer_backends/test_tape_ipp_transport.py` (`test_a_printer_that_lists_octet_stream_gets_the_raster_bytes_over_ipp`, `test_a_printer_without_octet_stream_gets_tcp_9100`)
- `backend/tests/integration/api/test_tape_routes_refuse_page_printers.py` (rule 2, `409 media_kind_mismatch` on every tape route; PR #490): `test_the_batch_route_refuses_a_page_printer`, `::test_the_single_print_route_refuses_a_default_printer_that_is_a_page_printer`, `::test_continue_refuses_a_batch_of_a_page_printer`, `::test_reprint_refuses_a_batch_of_a_page_printer`, `::test_retry_refuses_a_finished_tape_job_of_a_page_printer`, `::test_retry_refuses_a_tape_job_that_ended_before_its_render_on_a_page_printer`
- Not enforced: that the client adds no dependency (rule 3) and the no-proxy setting.

## Revisit when

A page printer that needs IPP authentication must be supported, or a family appears that IPP cannot describe.

## References

- Supersedes ADR 0020, which holds the history.
- Spec: `docs/superpowers/specs/2026-11-05-sheet-archive-design.md` (sections 4, 7.1, 11, 14, 18, 20); interoperability note `docs/research/2026-11-05-ipp-client-interop.md`
- #226 (paths under `/api/v1`), #252 (accepted, shipped in 1.2.0–1.4.0), #490 (every tape route refuses a page printer)
- RFC 8010, RFC 8011, PWG 5100.7
