<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0035 — The cut between labels follows the printer's setting

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** maintainer
- **Decision labels:** D39
- **Applies to:** `backend/app/services/cut_resolution.py`, `backend/app/api/routes/batch.py`, `PrintService` (`backend/app/services/print_service.py`), `PrintOptions.half_cut` (`backend/app/schemas/print_request.py`)
- **Related:** D11 (its half-cut part is superseded through D39; D11 is a register row, not an ADR)

## Decision

1. An explicit value in the API request wins (`half_cut_override` of a batch, `options.half_cut` of a print).
2. Else the printer's **Half cut by default** (`cut_defaults.half_cut`).
3. Else a full cut.
4. Never a half cut where the backend or the driver has no half cutter (QL printers, the PT-D600), whatever the request or the setting says.
5. The printer's default cuts between labels, so a print of one label is cut fully. An explicit value is taken as asked.
6. A stored job keeps the cut resolved when it was submitted. From rendering on, a retry, a reprint and a restart recovery replay the stored value and never decide again from the current setting. A Grocy label that failed before it was rendered has no stored value and is decided afresh.
7. In a batch the last label always ends with a full cut when auto cut is on; half cuts fall only between labels. On a PT printer our own backend enforces this, not the `ptouch` library's `print_multi`, which gives the last label the same flags as the others ([#479](https://github.com/strausmann/labelyard/pull/479)).
8. One function, `resolve_half_cut`, carries rules 1 to 5 for every tape route; no route has its own `if`.

## Context

The setting existed, but no print path read it: the batch route half-cut every batch on a PT printer, and the single print and the webhook never read it either. A model with a full cutter only makes a half cut harmful, because it switches the auto cut off and the batch comes out as one uncut strip.

## Rejected alternatives

- Fix the batch route only: the setting promises a default for every print, and the next route would repeat the bug.
- A cut choice per job in the web UI and per template now: deferred to [#477](https://github.com/strausmann/labelyard/issues/477).

## Consequences

- A batch on a PT printer with the setting off is now cut fully; with the setting on, a batch of several labels gets half cuts as before. This is the only behaviour change today.
- Webhook and Grocy labels are single labels and stay fully cut; they follow the setting once a route submits several labels.
- `PrintOptions.half_cut` is `null` unless set; `true` and `false` act as before, except that they are ignored on a printer without a half cutter.
- The web UI cannot choose per print yet; the form help text says so.

## Enforced by

- `backend/tests/unit/services/test_cut_resolution.py::test_resolve_half_cut`
- `backend/tests/unit/services/test_cut_resolution.py::test_a_stored_job_is_not_decided_again_from_the_current_setting`
- `backend/tests/integration/test_batch_half_cut_default.py`
- the ptouch last-label test of [#479](https://github.com/strausmann/labelyard/pull/479) (rule 7)

## Revisit when

A per-job cut choice in the web UI or a cut field on templates is built ([#477](https://github.com/strausmann/labelyard/issues/477)).

## References

- [#456](https://github.com/strausmann/labelyard/pull/456), [#457](https://github.com/strausmann/labelyard/pull/457) (the PT-D600 driver), [#479](https://github.com/strausmann/labelyard/pull/479), [#477](https://github.com/strausmann/labelyard/issues/477)
