<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0070 — Free text and links are cleaned and checked when they are stored

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** Björn Strausmann
- **Decision labels:** D53
- **Applies to:** `backend/app/sheets/text.py` (`sanitise_text`, `check_http_url`, `check_web_url`, `display_host`), the free-text fields of the sheet archive and its log, the `web_url` settings, `corner_radius` of a sheet type, the stored links shown in the web app
- **Related:** 0053 (archive), 0033 (`web_url`), 0064 (log notes)

## Decision

1. **One function cleans free text on write** (purposes, notes, names, change notes). It turns CRLF and CR into `\n`, and U+2028 and U+2029 into a line break or a space. It removes control characters, the bidi controls that reorder what a person reads, and the invisible characters that make two texts look alike (U+200B, U+2060, U+FEFF and the tag characters). U+200D (it holds emoji sequences together) and the soft hyphen stay.
2. **The order is fixed:** remove, trim, then NFC last, so a tag character between a letter and its combining mark cannot keep them decomposed. The limit counts the cleaned text; input longer than four times the limit is refused unprocessed; a required field that is empty after cleaning is refused.
3. **One function checks every stored link** (import, API, service and the `web_url` settings). Only `http` and `https`; no control, space or invisible format character; no user info (`user:password@`), which would store a credential and show a host other than the one the link opens; no percent escape in the host; no host label that mixes Latin, Cyrillic or Greek letters after IDNA decoding.
4. **The web app shows the punycode host next to every stored link** and does not link an address that carries user info.
5. **A corner radius above half the shorter label side is refused** (`422 corner_radius_too_large`); a larger value that is already stored is clamped when drawing.

## Context

Free text of the archive reaches printed labels, logs, exports and other users' screens. Invisible characters let two different texts look the same, and a look-alike host lets a link show one site and open another. The 1.7.x audit noted these as gaps in otherwise sound validation.

## Rejected alternatives

- Remove every invisible format character (`Cf`): it would break emoji sequences.
- Refuse stored oversized radii on read: an existing sheet type would stop loading.

## Consequences

- Stored text can differ from what was sent; the limit and the empty check apply to the cleaned text.
- Upgrade notes list the three tightenings (links, radius, text).

## Enforced by

- `backend/tests/unit/sheets/test_text_hardening.py::test_zero_width_space_removed`, `::test_tag_characters_removed_before_composition`, `::test_zwj_and_soft_hyphen_kept`, `::test_required_field_empty_after_cleaning_is_refused`
- `backend/tests/unit/sheets/test_url_hardening.py::test_url_with_user_info_refused`, `::test_mixed_script_idn_refused`, `::test_web_url_setting_refuses_a_look_alike_host`, `::test_percent_in_the_host_is_refused`
- `backend/tests/unit/sheets/test_corner_radius_bound.py::test_radius_over_half_is_refused_with_its_own_code`, `::test_stored_oversized_radius_is_clamped_at_render`

## Revisit when

A script other than Latin, Cyrillic or Greek is used for look-alike hosts in practice, or a field needs text the cleaning would change.

## References

- https://github.com/strausmann/labelyard/issues/204
- https://github.com/strausmann/labelyard/pull/427
