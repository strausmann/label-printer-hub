<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0064 — Each sheet type keeps an internal log of what was checked and changed, written by the hub

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** Björn Strausmann
- **Decision labels:** D47
- **Applies to:** `backend/app/sheets/type_log.py`, table `sheet_type_log`, `GET|POST /api/v1/sheet-types/{key}/log`, `PATCH …/log/{id}`, `POST /api/v1/printers/{id}/calibration/{tray}/check-readings`, the Log tab of a sheet type
- **Related:** 0061 (check runs and readings), 0053 (versions, verified), 0060 (catalog updates), 0065 (geometry suggestion)

## Decision

1. **One log per sheet type** (`sheet_type_log`). An entry has a kind (`check_print`, `verified`, `new_version`, `catalog_update`, `note`), the type version, printer and tray where there are any, the correction in effect, a verdict (`fits`, `sheet_geometry`, `feed_variance`, `printer`, `none`) and a note.
2. **The hub writes it, in the transaction of the change it records:** check readings, "Mark as verified" (false to true only), every new version (by hand, restored, applied from a suggestion, or imported in mode `new_version`) and every catalog update. Nothing writes an entry that its change did not commit.
3. **Check readings go to the log and nowhere else.** `POST …/check-readings` (admin, printer access) fits the readings of a check run and writes a `check_print` entry with the residuals, the run and the correction the page was printed with. It never changes the stored correction or its history (0061 rule 10).
4. **An admin adds a note** (`kind=note`) and later sets the verdict and note of any entry; nothing else of an entry changes. A note is cleaned like other free text (0070) and holds at most 2000 characters.
5. **The log is internal.** It names printers, trays and local history, so it is not part of the sheet-type export, the catalog or a pre-filled feedback issue. Findings meant for others go into the type's notes on purpose.
6. **Reading** (`GET …/log`, read scope) answers newest first with `printer`, `tray` and `kind` filters and `limit` up to 100 with a `Link` header (D31). A key restricted to printers reads only the entries of those printers and the entries without a printer.
7. **Bounded and tied to its owner.** 500 entries per type, oldest dropped first, ties broken by insertion order. An entry goes with its type; it loses its printer (set to null) when the printer is deleted. Version, history entry and run are stored without foreign keys.

## Context

The evidence for a sheet geometry used to live in two free-text fields: the change note of a version and the type notes. The path to the outcome was lost; a later reader could not tell that a constant shift pointed at the sheet and not at the printer. A person or an assistant reading the API needs that path before drawing conclusions.

## Rejected alternatives

- Keep the evidence in the version change note: it is exported and shared, and it cannot carry readings, printer and tray.
- Let clients write every entry: a verdict could contradict what the hub verified; only notes and verdicts are open to an admin.
- Include the log in the export or the catalog: it would publish device names and local history.

## Consequences

- One table (migration `20261121c2`, its downgrade drops it) and four operations.
- A deleted printer leaves its entries readable but unattributed; a deleted type takes its log with it.

## Enforced by

- `backend/tests/integration/api/test_sheet_type_log.py::test_check_readings_leave_the_correction_unchanged`, `::test_log_not_in_export_doc`, `::test_log_not_in_feedback_issue`, `::test_hand_entry_admin_only`, `::test_log_hides_other_printers_entries_from_a_restricted_key`, `::test_retention_500`, `::test_printer_delete_sets_printer_null`

## Revisit when

The log must carry photos (#333) or exceeds the 500-entry bound in normal use.

## References

- https://github.com/strausmann/labelyard/issues/351
- https://github.com/strausmann/labelyard/pull/455
