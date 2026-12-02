<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Preprint presets

One JSON file per preset, `<key>.json`, read by `app.catalog.loader.load_preset` (ADR 0028). A file
holds a `PreprintPresetDoc` (`app.sheets.exchange`, #246): `key`, `name`, `page_size` and `zones`, each
zone `x_mm`, `y_mm`, `w_mm`, `h_mm` and an optional `note`, from the page's top left.

The catalog document of a type that links a preset embeds the same preset (`type.preprint_preset`);
`backend/tests/unit/catalog/test_avery_preset.py` pins the two together. Installing or updating the
type creates the preset (`origin` `seed`) or links the local one of that key when it holds the same
state.

| Preset | Measured from | Padding |
|---|---|---|
| `avery-zweckform-l4731rev` | scan of a measured sheet, 2026-11-15, within 0.3 mm | 1.0 mm |
| `avery-zweckform-l4736rev` | photos of a sheet, 2026-11-09, within 0.7 mm (top) and 1.5 mm (bottom) | 1.5 mm |

The zones are in the catalog's die-cut frame, the frame of the label cells. The L4736REV print is
about 0.9 times the size of the L4731REV print, so each sheet has its own preset.
