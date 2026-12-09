<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0068 — A failed job stores a fixed text per error code; the exception's own message goes to the log only

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** Björn Strausmann
- **Decision labels:** D51
- **Applies to:** `backend/app/services/print_queue.py` (`_PRINTER_ERROR_TEXTS`, `fixed_error_text`, `_printer_error_to_record`), column `jobs.error`, every job answer, migration `20261121e1`
- **Related:** 0056 (wiring reasons are codes, never text), 0034 (migrations and the way back), 0062 (`outcome_unknown` carries a cause code)

## Decision

1. **`jobs.error` is `<code>: <fixed text>`.** The text comes from one table keyed by error code and holds no value taken from the failure. A code without an entry gets the text of `print_failed`.
2. **The exception's message goes to the log and nowhere else.** It can name the printer's address or a library's wording (CWE-209), and every job answer shows `jobs.error` to every key that reads jobs.
3. **Structured values stay structured.** What a client needs beyond the code (tape widths, label length, counts) is in the record's detail, not in the text.
4. **Texts of earlier releases are rewritten once.** Migration `20261121e1` rewrites a free-text `jobs.error` to `<code>: <fixed text>` and keeps the code prefix. It keeps bare markers and class names, the prefixes `interrupted:`, `not_started:` and `tape_run_interrupted:`, rows that already hold a fixed text, `outcome_unknown: <cause code>` and rows with an unknown code. It issues one `UPDATE` per changed row and logs counts, never contents.
5. **The downgrade is a documented no-op**: a removed free text cannot come back (0034 states it in its list of migrations).

## Context

Until 1.7.x a job's error text fell back to `str(exc)`. A discovery or connection error names the device address and the library's message, and the text was stored and shown to read-only keys. The status cache was scrubbed at start, the stored job rows were not.

## Rejected alternatives

- Mask addresses in the free text: a pattern fails on the next library wording.
- Leave stored rows as they are: old rows keep leaking to every reader.

## Consequences

- Operators read the cause in the log; the job shows a stable text.
- A new error code needs an entry in the table; the test over every mapped code fails without one.

## Enforced by

- `backend/tests/unit/services/test_printer_error_texts.py::test_printer_error_record_has_the_fixed_text`, `::test_every_error_code_has_a_fixed_text`, `::test_an_unknown_code_has_the_generic_text`
- `backend/tests/integration/test_migration_20261121e1.py::test_e1_rewrites_free_text_with_its_code_prefix`, `::test_e1_keeps_interrupted_not_started_and_tape_run_prefixes`, `::test_e1_downgrade_on_a_populated_db`

## Revisit when

A client needs the failure's own wording, which then goes into a bounded, redacted detail field and not into the text.

## References

- https://github.com/strausmann/labelyard/issues/405
- https://github.com/strausmann/labelyard/pull/419
