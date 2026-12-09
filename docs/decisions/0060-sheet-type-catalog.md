<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0060 — Sheet types ship as a catalog in the image; an admin installs and updates them

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D32
- **Applies to:** `backend/app/catalog/` (loader, service, upgrade, `meta.json`, `index.json`, `presets/`), `scripts/catalog_index.py`, `/api/v1/sheet-types/catalog`, sheet-type key validation
- **Supersedes:** 0028
- **Related:** 0053 (archive, exchange, delete), 0055 (presets and backing designs), 0034 (the way back), 0051 (compatibility within `/api/v1`)

## Decision

1. **The catalog is a folder of exchange documents.** `backend/app/catalog/sheet_types/<key>.json` is one sheet-type export document per type (the import format of 0053). The sidecar `backend/app/catalog/meta.json` holds, per key, `revision` (from 1, raised by every new geometry or field change), `verified_on`, `evidence` (at most 500 characters), `baseline_fields_hash` and `prior_fields_hashes`. `index.json` is generated from both by `scripts/catalog_index.py`; a CI step (`--check`) and a test fail when index, sidecar and documents disagree. `catalog/presets/` holds preprint presets.
2. **Two hashes identify an entry.** The geometry hash is the one stored per version (D14). The fields hash is the SHA-256 of the canonical JSON (sorted keys, no spaces) of the document's `type` object without `key` and `prefix` and without fields at their default value, so a new defaulted field changes no hash. A linked backing design and a linked preprint preset are embedded in the hash for an entry and for an installed type alike, so a shipped link never counts as an edit.
3. **The baseline is what 1.7.x installed:** the fields hash of the revision-1 document, written once and never changed. Upgraded installations are stamped with revision 1 and this baseline, so a later revision is offered to them. States an older release shipped are listed in `prior_fields_hashes` (derived by seeding old seed files, never by hand); a type whose hash is the baseline or one of them is unedited.
4. **Nothing is inserted on start.** A fresh installation has no sheet types and installs from the catalog. Existing installations keep their types; a one-time startup step applies the pending `adopt`/`corrections` of seed revision 3 and records catalog provenance on every seeded type. When it fails it leaves the notice `catalog_migration_failed` (`internal.notices`) and runs again on the next start. After it the seed maps are history and get no new entry.
5. **Updates are offered, never applied by themselves.** An installed type that is unedited and whose entry has a higher revision is offered the update; applying it adds a version only when the geometry changed (sheets stay pinned, D14). A locally edited type is only told that the catalog is newer.
6. **Installing is importing with the catalog's own word.** Under its own key an installed entry is a bundled type (`origin="seed"`) with provenance; under a new key (`as_new_key`) it is an imported copy without provenance. Both keep the entry's `verified` (maintainer evidence on paper, so D19 does not apply to them). `409 type_exists`, `409 prefix_taken` (with a suggested free prefix) and `403` for non-admins apply.
7. **A backing design follows the catalog only while nobody depends on it differing.** If the local design of that key still holds a state the hub shipped it is brought to the entry's state; otherwise the write is refused with `backing_design_differs`. Other types linking the design are updated in the same transaction only if each is an unedited catalog type whose newest entry carries the identical design (`also_updated` lists them); otherwise `backing_design_shared` names them.
8. **A preprint preset follows the catalog the same way.** The entry's preset is created (origin `seed`) when its key is free and linked when the local one holds the entry's state. A differing local preset is brought to the entry's state only when the written type is the one unedited catalog type linking it; otherwise `409 preprint_preset_differs` names the preset and the other types. A preset of another page size is refused (422). A copy under a new key links a local preset of that key as stored (the import's rule).
9. **A catalog write never reports success while a type it touched ends up edited:** it is rolled back.
10. **Reserved keys.** A static path segment under `/api/v1/sheet-types/` (`facets`, `import`, `catalog` and every static segment of a registered route) cannot be a type key: `422 type_key_reserved`, on create, import and install. Existing data is not migrated; no catalog key is reserved.
11. **Any type without sheets can be deleted** (0053); the prefix counter is kept.

## Context

Up to 1.7.x the hub inserted its 39 bundled types on every start from one seed file and decided by itself which shipped change reaches an installed type; two exception maps (`adopt`, `corrections`) let a change through even for a type in use. A fresh installation got 39 types it may never use and could not remove them, and the maintainer could not offer a better geometry without touching installations silently.

## Rejected alternatives

- Keep seeding and add more exception maps: every fix needs another rule, installations still change without the admin's choice.
- Fetch the catalog from a server at runtime: the hub would need an external service; an offline installation would see no catalog.

## Consequences

- Three files describe an entry, so a generated index and a CI check keep them in step.
- The seed file stays in the image only for the one-time startup step.
- Sheet types gain catalog provenance (key, installed revision, fields hash at install); the archive has a Catalog tab.

## Enforced by

- `backend/tests/unit/catalog/test_catalog_index.py::test_index_matches_the_documents`, `::test_adding_a_defaulted_type_field_keeps_the_hash`, `::test_an_installation_from_1_5_2_holds_shipped_states_only`
- `backend/tests/integration/test_catalog_upgrade.py`, `backend/tests/integration/test_fresh_install_empty.py`
- `backend/tests/integration/api/test_sheet_catalog.py::test_catalog_update_of_edited_type_is_409`, `::test_type_is_unedited_right_after_a_catalog_update`, `::test_install_as_new_key_refuses_a_reserved_key`
- `backend/tests/unit/catalog/test_catalog_service.py::test_update_refused_when_the_sharing_type_was_edited`, `::test_a_co_update_that_would_leave_a_sharing_type_edited_is_rolled_back`
- `backend/tests/unit/catalog/test_catalog_index.py::test_no_catalog_key_is_reserved`
- `backend/tests/integration/api/test_sheet_catalog.py::test_install_with_a_differing_local_preset_is_409_preprint_preset_differs`; `backend/tests/unit/catalog/test_catalog_service.py::test_a_later_preset_revision_is_refused_when_another_type_links_it`
- `backend/tests/unit/sheets/test_naming.py::test_reserved_type_keys_hold_the_floor_without_any_route_imported`; `backend/tests/integration/api/test_sheet_type_facets.py` (reserved key refused on create)

## Revisit when

Entries need to ship outside an image release, or the catalog grows beyond what one revision counter per entry can express.

## References

- Supersedes ADR 0028, which holds the history.
- Issues: #246, #334, #335, #350, #476; spec `docs/superpowers/specs/2026-11-21-milestone-1-8-0-design.md` section 6.1
