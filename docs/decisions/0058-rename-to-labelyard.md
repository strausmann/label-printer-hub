<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0058 — The project is called Labelyard; names that users' data or clients depend on stay

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D22
- **Applies to:** image names and tags, environment variables (`LABELYARD_*`), the CLI, `scripts/brand_guard.py`, README, `docs/migration/labelyard.md`, `backend/app/config_legacy.py`
- **Supersedes:** 0026
- **Related:** 0041 (image tag scheme), 0047 (single process), 0049 (settings and env prefix), 0031 (supply chain)

## Decision

1. **The name is Labelyard**, subtitle "the self-hosted Label Printer Hub for all your labels". The old display name survives only as that subtitle and in the sentence "Formerly *Label Printer Hub*." in the README.
2. **We change what we own and keep what users' data or clients depend on.** The table is binding:

   | Surface | Now | Compatibility |
   |---|---|---|
   | Image | `ghcr.io/strausmann/labelyard`, `docker.io/bstrausmann/labelyard` | Old `label-printer-hub-backend` images are not updated; users change `image:` once |
   | Repository | `strausmann/labelyard` | GitHub redirects the old address |
   | Environment prefix | `LABELYARD_` | Old `PRINTER_HUB_` read as a fallback; the new prefix wins; empty values ignored on both; one startup warning lists the names; kept until at least 2.0.0 |
   | PDF font variable | `LABELYARD_PDF_FONT` | Old `PRINTHUB_PDF_FONT` follows the same rules |
   | Command | `labelyard` | The former command stays as an alias |
   | IPP user name of print jobs | `labelyard` | Jobs under the old name `label-printer-hub` are still recognised as the hub's own; print servers with user allow lists need the new name; page-printer queues should drain before the upgrade |
   | API key header `X-Label-Hub-Key`, key prefix `lh_`, session cookies `lph_session` and `lph_csrf`, database file `printer-hub.db`, sheet-type file format name `label-printer-hub.sheet-type` (files `<slug>.sheet-type`), API paths `/api/v1/…` | unchanged | Client-facing identifiers and stored data |
   | Prometheus metrics `printer_hub_sse_*` (four SSE metrics) | unchanged | Dashboards and alerts read them; renaming is a breaking change for scrapers and belongs in a major release |

3. **A brand guard** (`scripts/brand_guard.py`) lists every remaining old name outside an allow-list that mirrors this table, so the rename stays finished. The `printer_hub_sse_*` prefix is allowed in its module and in this ADR only.
4. **Dropping the old environment prefix** or any other kept name needs its own ADR and a major release.
5. **No registered trademark** is claimed for "Labelyard" (trademark policy `docs/policies/trademarks.md`).

## Context

The project grew from a hub for two Brother printers into a tool for printers, sheet types, archives and integrations. "Label Printer Hub" (now the subtitle of Labelyard) describes a part of that, is long, and its abbreviations drifted apart across code, image, command line and documentation. Some old names live outside our control (compose files, environment files, exported files, API clients, registry pulls); a rename that breaks them turns a branding decision into an outage.

## Rejected alternatives

- Rename everything including the header and the database file: breaks every API client and needs a data migration for a cosmetic gain.
- Keep the old name: the ambiguity and the drifting abbreviations stay.

## Consequences

- Users upgrade by changing one line; no data migration.
- Old images and the old repository address receive no updates; Watchtower and Renovate rules pinned to them never offer a newer version.
- Reading two environment prefixes is code we maintain until 2.0.0.
- A few old names stay for good (header, key prefix, database file, metric prefix).

## Enforced by

- `scripts/test_brand_guard.py::BrandGuardTest` (allow-list cases such as `test_slug_hit`, `test_sheet_type_format_allowed`, `test_legacy_ipp_user_name_allowed_only_in_its_constant`)
- `backend/tests/unit/test_brand_identity.py::test_cli_alias_installed`, `::test_default_database_path_unchanged`, `::test_compat_identifiers_unchanged`, `::test_image_labels`
- Not enforced: the "Formerly" sentence and the trademark statement.

## Revisit when

The release is 2.0.0 (drop the old environment prefix), or a registered trademark is sought.

## References

- Supersedes ADR 0026, which holds the history.
- Migration guide: `docs/migration/labelyard.md`; brand guard: `scripts/brand_guard.py`
