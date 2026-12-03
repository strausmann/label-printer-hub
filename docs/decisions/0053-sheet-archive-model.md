<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0053 — The hub owns the sheet archive: sheet types with versioned geometry, physical sheets, exchange and bounds

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D13, D14, D16, D19
- **Applies to:** `backend/app/sheets/` (type, sheet, exchange, reservation services), `/api/v1/sheet-types`, `/api/v1/sheets`, `sheets.max_active*` settings
- **Supersedes:** 0023
- **Related:** 0054 (cell lifecycle), 0055 (sheet code and feed mark), 0060 (catalog), 0061 (calibration), 0050 (IPP page printers), 0051 (list pages), 0033

## Decision

1. **D13 — the hub owns the archive.** Sheet types, physical sheets and their per-cell state are hub data shared by every client and integration. A sheet code is the type's prefix plus a counter and is never issued twice, not after a sheet is purged and not after its type is deleted. A sheet stores its set of used cells (not a start cell), so gaps work, and each used cell records what it was used for.
2. **D14 — geometry is versioned; sheets pin their version.** Changing geometry adds version n+1; a sheet keeps the version and cell numbering it started with. Description, vendor, notes and the like change the type row, not the version. A new version needs a change note.
3. **D16 — lengths are stored as integers in hundredths of a millimetre** and exposed in millimetres with at most two decimals. Geometry comparison, version identity and exchange identity are exact.
4. **A type with sheets is archived, never deleted** (`DELETE` answers `409 has_sheets`). A type without sheets can be deleted whatever its origin (catalog, imported, custom), one or several at once, all or nothing, and not while it is named in the Grocy settings (409). The prefix counter survives the deletion.
5. **Exchange.** A type exports as one JSON document (`format` `label-printer-hub.sheet-type`, `format_version` 1 to 3; millimetres; no sheet data). A document of an older version that carries a newer key is refused. Import is strict and limited to 64 KiB; identical geometry changes nothing; differing geometry needs an explicit mode (`new_version`, `as_new_key`).
6. **D19 — an import is never marked verified.** A created type is stored with `verified=false`; an import in mode `new_version` into a verified type clears the flag and logs "No longer verified"; an import with identical geometry leaves it. `verified` is set only on this hub, after a test print or by a maintainer's catalog evidence (0060).
7. **The archive is bounded.** `sheets.max_active` (default 1000, at most 10000) and `sheets.max_active_per_type` (default 200) count active sheets only, so discarding frees room; creating over a cap answers `409 sheet_limit_reached`. `GET /api/v1/sheets` answers at most 500 rows and names the next page in a `Link` header.
8. **Purge.** `POST /api/v1/sheets/purge` (admin) deletes sheets discarded more than `older_than_days` ago (1 to 36500), with their cells, oldest discard first. `dry_run` defaults to true and lists the codes only; `limit` defaults to and is at most 1000, `more` says further sheets match. With `codes` (as a dry run listed them) only those sheets go, each only while it still matches; the others come back in `skipped` as `not_found`, `not_discarded` or `discarded_recently`. Active sheets are never purged. A job that names a purged sheet keeps its payload; its retry answers `409 sheet_purged`.
9. **Accepted residual risk.** Sheets carry no printer restriction: a key with the needed scope that may use one page printer can reserve cells of any sheet and fill the active-sheet caps through that printer. A key restricted to printers must name one it may use to create a sheet (`403 printer_not_allowed` otherwise).

## Context

Label sheets (A4 or Letter die-cut sheets) are printed on ordinary office printers; one sheet is used over several print runs by several clients, and only the hub sees all of them. Keeping sheet state in each client would give every client its own idea of which cells are free and where calibration sits.

## Rejected alternatives

- Clients keep their own sheet state: two clients can print into the same cell; no shared reprint position.
- Mark cells used when the job is accepted: a failed job would waste cells (see 0054).
- Delete or archive every type alike: a deletable type without sheets is what lets an admin remove unused catalog types.

## Consequences

- New tables for sheet types, versions, sheets, cells and the prefix counters; the unconfirmed state needs a UI path (0054).
- Deleting a type without sheets and the purge defaults are API loosenings or tightenings and are named in the upgrade notes.
- Open measurements stay in the register as `V1` to `V4`.

## Enforced by

- `backend/tests/unit/sheets/test_type_service.py::test_new_version_does_not_move_existing_sheets`
- `backend/tests/unit/sheets/test_import_new_version_unverifies.py::test_import_new_version_resets_verified`
- `backend/tests/integration/api/test_sheet_type_delete.py::test_delete_with_sheets_is_409_has_sheets`, `::test_counter_survives_delete_and_readd`
- `backend/tests/integration/api/test_sheet_cap.py::test_hub_cap_refuses_with_409`, `::test_a_printer_restricted_key_creates_sheets_only_through_its_page_printer`
- `backend/tests/integration/api/test_sheet_purge.py::test_purge_dry_run_lists_without_deleting`, `::test_purged_code_is_not_reissued`
- `backend/tests/unit/sheets/test_geometry.py::test_mm_to_hmm_two_decimals`
- Not enforced: the residual risk of rule 9 (accepted, no test).

## Revisit when

A second hub or a multi-tenant deployment shares one archive, or a sheet needs to belong to one printer or key.

## References

- Supersedes ADR 0023, which holds the history.
- Issues: #150, #204, #335, #471; spec `docs/superpowers/specs/2026-11-05-sheet-archive-design.md`
