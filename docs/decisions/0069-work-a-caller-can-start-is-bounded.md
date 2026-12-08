<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0069 — Work that a caller can start is bounded in size, time and share

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** Björn Strausmann
- **Decision labels:** D52
- **Applies to:** `backend/app/settings_store/probes.py`, `backend/app/services/render_slots.py`, the calibration page, layout and probe downloads, the lookup fan-out of batch prints, sheet prints and render checks, `backend/app/sheets/free_rects.py`, the image entrypoint
- **Related:** 0053 (archive caps), 0046 (lookup deadline, scan reuse), 0051 (D31)

## Decision

1. **The connection test is bounded.** It asks for `Accept-Encoding: identity`, refuses a compressed answer (`probe_compressed_body`), reads at most 64 KiB (`PROBE_MAX_BODY_BYTES`) and ends at one overall deadline equal to the setting's `timeout`.
2. **One deadline over the lookups of a request.** The item lookups of a batch print, a sheet print and a render check share `integrations.lookup_batch_deadline_s` (default 30 s, at most 300; `LABELYARD_LOOKUP_BATCH_DEADLINE_S`). An item not looked up by then fails with `lookup-timeout` (504 for prints, a per-item verdict for the render check); an upstream error keeps its own code.
3. **Drawing a page takes a render slot, and no owner can take them all.** Each API key and each browser session is its own owner; a session also counts under the group of callers without a key, so many sessions of one person cannot hang every slot. Every download or summary that draws a page (calibration page, layout summary, probe) ends its database session first and runs through `render_bounded`; refusals are 429, 503 and 504.
4. **The image bounds an incomplete request event** to 16 KiB (`--http h11 --h11-max-incomplete-event-size 16384`). The bound applies to an event that stays incomplete across reads, not to a header block that arrives whole in one read; a reverse proxy that limits headers stays recommended and the upgrade note and the standalone compose file say so.
5. **Planning on imported geometry is linear and off the event loop.** The free-rectangle search is linear in the zones it cuts, and the ID-placement and margin-check routes plan in a worker thread. The per-list limit of 16 zones stays; no new cap was added, because a cap would change stored types' placement or make stored types fail a new write check.

## Context

The 1.7.x audit and audit run 31 found requests that an authenticated caller could make expensive without being exploitable on their own: an unbounded probe read, a lookup batch with no overall time limit, renders that one caller could stack, and an imported type with 32 zones that held the event loop for about 100 s.

## Rejected alternatives

- A zone cap for imported types: it changes stored types or refuses them on the next write.
- A deadline on the placement thread: a thread cannot be stopped, and the bounded work finishes in well under a second.
- Rely on a reverse proxy for header size alone: the compose example publishes the port directly.

## Consequences

- A slow upstream cannot hold a batch longer than the deadline; the person sees which items failed.
- A caller with a stuck render gets 429 at once; the others get 503 while all slots but one are stuck.
- The header bound is partial by measurement and not a substitute for a proxy.

## Enforced by

- `backend/tests/unit/settings_store/test_probe_bounds.py::test_probe_reads_at_most_64_kib`, `::test_probe_refuses_a_compressed_body`, `::test_probe_deadline_covers_the_whole_read`
- `backend/tests/integration/api/test_lookup_batch_deadline.py::test_batch_lookup_stops_at_the_deadline`, `::test_batch_lookup_upstream_500_keeps_its_own_code`
- `backend/tests/unit/services/test_render_slots.py::test_owner_of_separates_two_browser_sessions`, `::test_many_sessions_share_one_group_cap`
- `backend/tests/integration/api/test_calibration_download_session.py::test_calibration_download_releases_the_db_session_before_render`, `::test_the_page_layout_summary_is_drawn_under_the_render_slots`
- `backend/tests/unit/test_entrypoint_h11.py::test_entrypoint_runs_h11_with_a_16_kib_event_bound`
- `backend/tests/unit/sheets/test_free_rects.py::test_the_cutting_is_the_reference_cutting`, `::test_the_staircase_of_the_audit_is_cut_in_bounded_time`

## Revisit when

A shared deployment needs per-key quotas on renders, or the image stops being published with the port reachable without a proxy.

## References

- https://github.com/strausmann/labelyard/issues/405
- https://github.com/strausmann/labelyard/pull/419
- https://github.com/strausmann/labelyard/pull/420
- https://github.com/strausmann/labelyard/pull/471
