<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0066 — A sheet page says whether its code or feed mark is waiting, apart from having no room

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** Björn Strausmann
- **Decision labels:** D49
- **Applies to:** `backend/app/sheets/planner.py` (`MarginDecision`, `PagePlan`, `ReservedPage`), the preview and print answers of sheet pages (`PreviewPage`, `PrintedPage`), the sheet print and preview texts of the web app
- **Related:** 0055 (placement and order), 0054 (cell lifecycle, unconfirmed), 0051 (D31, additive fields)

## Decision

1. **Three response fields tell a client that something is waiting:** `id_pending` with `id_pending_reason` (`in_flight` or `unconfirmed`), and `feed_mark_pending` with `feed_mark_reason` (`in_flight`, `no_free_place` or null).
2. **`id_not_printed` keeps meaning "no room".** The sheet code is either not printed for lack of room (`id_not_printed`) or waiting (`id_pending`); both are never true on one page.
3. **When the code waits.** A margin code waits while an earlier page that carries it is queued (`in_flight`), or while the job that carried it ended and left an unconfirmed cell that a person must resolve (`unconfirmed`). A code in the hub's ID cell waits while that cell is reserved or unconfirmed. A back-side or manual placement never waits.
4. **When the mark waits.** The mark is pending while it is in flight, and while it is due but has no zone-free place after the code (`no_free_place`); a mark without a place stays due, so a later page decides again.
5. **Within one request** a later page waits for the page that carries the code and the mark, as for a page queued by an earlier request; a code that the first page had no room for is not waited for.
6. **The fields are answer-only.** They are never stored in a job payload, so a retry computes them again, and they default to false and null (an additive change under D31).
7. **Clients say it in words:** "The sheet code will be printed with the page that is still in the queue." and "Feed mark: no free place on this sheet".

## Context

A client that only sees `id_not_printed` cannot tell a sheet whose code has no room from one whose code is on a page still in the queue. The first needs the person to act, the second to wait.

## Rejected alternatives

- Derive "waiting" from `id_not_printed`: a code with no room would look like one in the queue.
- Store the flags in the job payload: payload keys must stay readable by the previous release (0034).

## Consequences

- Clients can show a waiting code without a warning; scripts can wait instead of reprinting.
- Four fields are added to two response models; the OpenAPI document and the generated types follow.

## Enforced by

- `backend/tests/unit/sheets/test_pending_flags.py::test_no_room_sets_id_not_printed_not_id_pending`, `::test_later_page_of_the_same_request_waits_for_the_page_that_carries_them`, `::test_mark_without_place_reason_no_free_place_and_stays_due`
- `backend/tests/integration/api/test_pending_flags_api.py::test_margin_id_of_an_unconfirmed_page_reports_unconfirmed`, `::test_cell_sheet_with_a_held_id_cell_reports_id_pending`

## Revisit when

A client needs the waiting job's id, or a second sheet-wide state (for example "all cells taken") needs the same kind of signal.

## References

- https://github.com/strausmann/labelyard/issues/403
- https://github.com/strausmann/labelyard/pull/443
