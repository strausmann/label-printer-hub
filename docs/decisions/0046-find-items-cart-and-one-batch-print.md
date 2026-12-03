<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0046 — Items are found by list, search, scan or ID, collected in a cart and printed as one batch

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `backend/app/api/routes/lookup.py`, `backend/app/integrations/spoolman/plugin.py` (`search`), `backend/app/schemas/lookup.py`, `POST /api/v1/print/{printer}/batch`, `POST /api/v1/render/check`, `frontend/src/features/lookup/` (cart, item view, cart page), `frontend/src/features/integrations/ItemList.tsx`, `frontend/src/shell/CartButton.tsx`
- **Supersedes:** 0013
- **Related:** 0039 (queue), 0062 (confirmed tape prints), 0052 (width rule for the cart page), 0051 (compatibility, `Link` header), 0053, 0054 (sheet printing from the cart)

## Decision

**Ways to an item.**

1. An integration is reached by free-text search over a list (rows with a checkbox), by scan (camera or scanner resolves a code to the item view) or by typing its ID. We build no tile grid.
2. `GET /api/v1/lookup/{app}` (read scope) answers one `LookupPage` (`items`, `page`, `page_size` at most 100, `total`, `truncated`) of the newest items; `q` is at most 200 characters, a blank `q` lists everything. Only a plugin that implements search answers (as built in 1.8.0: Spoolman); any other app answers 404 `integration_search_unsupported`. `GET /api/v1/info` reports `searchable` per integration; the UI offers the list only for those. Unknown app 422 `integration_unknown_app`, not set up 503, failed 502 `integration_lookup_failed`; the messages are fixed and never echo the query or an address.
3. Spoolman search: every word must match. A number matches the spool id or a text, `#12` the id only, `41-50` an id range; any other word matches vendor, filament name, material, location or lot number, and nothing else: only fields the result shows, not the comment. Spools whose id is named come first; archived spools are left out.

**The Spoolman scan.**

4. A query is matched over the newest spools the hub reads from Spoolman: at most 8 pages of 250 (2000). A blank query uses Spoolman's own paging.
5. A scan is reused for 30 s per plugin instance and Spoolman address; searches arriving together share one scan; a failed scan is not cached. A scan may read for 10 s: after the first page the pages read are the scan, marked `truncated` and cached like a whole one; a deadline before the first page is an error. If the address changes while pages are read, the hub reads once more from the new address and then fails; a scan never mixes two addresses.
6. A page with no `x-total-count` from Spoolman that is full allows "Show more". A `truncated` answer tells the person that only the newest items were searched and points to the lookup-by-ID field.

**Item view and cart.**

7. The item view shows the item, a layout choice (content type) offered by its app, copies, a live preview drawn from the item's real data, and two actions: Print now and Add to cart.
8. The cart is browser-local (`localStorage` key `lph.cart`, no server state). An entry is `{app, id, name, content_type, copies}`; the key is `(app, id)`, so one id in two apps is two entries and adding an existing one raises its copies. Copies are 1 to 10. Each line has its own layout, from those its app offers. Every change starts from the stored cart, so another tab's changes survive; if storage fails the memory copy stays.
9. A permanent cart icon in the top bar links to the cart page; its badge counts entries (rows), not copies, and reads "99+" from 100 entries on.
10. Printing sends the cart as one batch to one printer chosen on the cart page: `POST /api/v1/print/{printer}/batch`, each item `{content_type, options.copies and layout, lookup{app, identifier}}`. The hub looks every item up again when it prints. The whole batch is validated and refused as one; accepted, it is one tape run with one batch id. The chosen QL layout goes on every item, except the spool label, which is sent without a direction so a mixed batch never conflicts. A page printer answers 409 `media_kind_mismatch`.
11. The cart empties only after the hub accepted the batch, and only by what was sent: copies or lines added meanwhile stay. A refused batch leaves the cart untouched. A key with read scope may fill the cart; the page says it cannot print before the press.
12. Before printing, the cart asks `POST /api/v1/render/check` (chunks of 50, one after the other) which items cannot be drawn for the printer's tape, and flags them with the reason. Flags are advice: the print button stays enabled. No check runs while the tape is unknown.
13. Previews show one label per distinct content type (at most 4; the rest is counted). When the printer reports no tape, previews are drawn for 12 mm and the page says the width is assumed.

## Context

Searching one item at a time does not serve a phone at a shelf, nor labelling eight new boxes in one go. Integrations (Spoolman, Grocy, Snipe-IT) are different upstreams: only Spoolman can be listed, and its filters cannot combine words across fields, so the hub matches over a bounded scan. The cart keeps the print flow one batch per printer and one job set per tape run.

## Rejected alternatives

- Tile grid with pictures and an image proxy: never built; a list with colour, facts and checkboxes serves the real flow.
- Server-side cart: more session, expiry and multi-user surface than one browser needs.
- Per-integration listing routes: one generic route with a capability answer covers all.
- Searching the comment field: a read key could probe free text the item lookup does not show.

## Consequences

- A very large Spoolman is searched over its newest 2000 spools; older ones are opened by ID.
- Spoolman is read at most once per 30 s per address for searches.
- The cart is per browser and does not follow a person to another device.

## Enforced by

- `backend/tests/integration/api/test_lookup_search.py`: `test_an_app_without_search_is_404_with_a_stable_code`, `test_a_failed_search_is_502_and_does_not_echo_the_query`, `test_an_unknown_app_is_422`, `test_not_configured_is_503`
- `backend/tests/unit/integrations/test_spoolman_search.py`: `test_a_query_matches_every_word_over_the_spool_texts`, `test_an_id_range_lists_those_spools`, `test_a_very_large_collection_is_read_up_to_the_cap`, `test_repeated_searches_and_show_more_reuse_one_scan`, `test_a_scan_is_read_again_after_its_lifetime`, `test_a_scan_is_not_shared_between_spoolman_addresses`, `test_a_failed_scan_is_not_cached`, `test_searches_at_the_same_time_share_one_scan`, `test_a_scan_never_mixes_two_spoolman_addresses`, `test_a_slow_spoolman_answers_with_the_pages_read_so_far`, `test_a_partial_scan_is_kept_like_a_whole_one`, `test_a_deadline_before_the_first_page_is_an_error`, `test_without_a_total_header_a_full_page_is_not_the_end`
- `frontend/src/features/lookup/cart.test.tsx`: "print sends one batch with all items and clears on success", "keeps items when the batch is rejected", "adding the same item again raises its copies instead of listing it twice", "print keeps the copies another tab added while the request was in flight"
- `frontend/src/features/lookup/CartPage.test.tsx`: "read key cannot print from cart", "the print button stays enabled with a flag", "shows one preview per content type", "says the width of the preview is assumed"
- `frontend/src/features/integrations/ItemList.test.tsx`: "says so when the search read only the newest spools", "is not shown for an integration that cannot list its items"
- `frontend/src/shell/CartButton.test.tsx`: "the accessible name counts entries, not copies"
- Not enforced: that the 12 mm assumption is limited to previews (review).

## Revisit when

A second integration implements search, or a person needs the cart on more than one device.

## References

- Supersedes ADR 0013, which holds the history.
- #242 list and search, #252 browse not built, #316 cart icon, #383 per-line layout, #458 search limits and scan reuse: https://github.com/strausmann/labelyard/issues/458
