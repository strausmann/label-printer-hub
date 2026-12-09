<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0038 — Every tape-printer model is one driver, and the driver is the only place the model is described

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D37, D43
- **Applies to:** `backend/app/printer_models/`, `backend/app/printer_backends/` (tape backends), `backend/app/services/tape_registry.py`, `backend/app/services/ql_layout.py`, `GET /api/v1/printer-models`, the add-printer form (`frontend/src/features/settings/PrinterForm.tsx`)
- **Supersedes:** 0004
- **Related:** 0050 (page printers are a backend kind, not a model driver), 0040 (SNMP identification), 0032 (integration entry points), 0035 (cut between labels), 0037

## Decision

1. Each Brother tape-printer model has **one driver class** under `backend/app/printer_models/` (`pt.py`, `ql.py`) implementing the `PrinterModel` protocol of `base.py`. A shared base class has no `model_id`, so the registry never registers it; each model is a subclass.
2. Drivers are discovered through the entry-point group `label_hub.printer_models` declared in the hub's own `pyproject.toml` and walked once at start by `ModelRegistry.ensure_discovered`; a driver that fails to load is logged and skipped. A package installed into the image that declares the group is loaded too; the project publishes and tests no such package.
3. The driver **declares all model metadata as class attributes**: `model_id`, `pjl_signatures`, `snmp_model_oid_value_substr`, `dpi`, `print_head_pins`, `backend` (`ptouch` / `brother_ql`), `family` (`pt` / `ql`), `supported_tapes`, `has_cutter`, `half_cut_supported`, `two_color`, `untested`, and for P-touch drivers `ptouch_class`.
4. **No model list or model-specific logic exists outside the drivers.** No class map, default model id or model id literal in the backends, services or web app; the admin form reads the models from `GET /api/v1/printer-models` (admin only) and builds display names from one translated template per family. A new model is added in its driver alone.
5. A printer is identified by its SNMP PJL string or SNMP model value; when several signatures match, the longest wins (PT-P900 is a prefix of PT-P900W).
6. `untested = True` means nobody has printed on the model with the hub; the hub drives it exactly like a tested one, the add-printer form shows a "not tested" note, and the README and the website hardware table list only tested models. As built in 1.8.0 the tested models are PT-P750W, PT-D600 and QL-820NWB.
7. `half_cut_supported = False` (every QL, the PT-D600) means a half cut is never sent; a printer of such a model cannot be saved with `cut_defaults.half_cut` on. The cut rule itself is 0035.
8. **Resolution.** The layout engine draws tape labels for 180 dpi. For a model with a higher resolution (PT-P900, PT-P900W, PT-P910BT, PT-P950NW: 360 dpi) the backend upscales the image by `dpi // drawn_dpi`, nearest neighbour, in both directions, so the label keeps its length and QR modules stay sharp; a label drawn at the model's own resolution (the test label, `drawn_dpi`) is sent as drawn; a factor that is no whole number is refused.
9. **QL rolls are per model.** `TapeRegistry.lookup_ql(model_id, width_mm, media_type)` reads `supported_tapes` of that model's driver. The QL-820NWB takes the endless DK rolls of 12, 29, 38, 50, 54 and 62 mm; the QL-1110NWB takes those and the 102 mm roll (1164 printable dots). The backend refuses, before anything is sent, a width the driver does not declare. Die-cut rolls are refused on every QL model (`media_type_mismatch`).
10. **QL layouts are per roll width.** On 102 mm the across presets are the 62 mm presets with every pixel value scaled by 1164/696. The along layout is not scaled: it keeps the 62 mm fonts and QR box on the wider band, so more width means more lines, not larger letters.
11. **The add-printer form has no default model.** For a tape printer the model field starts empty and must be chosen (the server also requires `model`); for a page printer it is filled from the probe. The model list is sorted alphabetically by model id in natural order (numbers by value).

## Context

Models differ in resolution, head width, tapes, cutter and quirks, and the hub should take a new model without touching core code. Until 1.7.x a second model list lived in a service and in the backends' class maps, and drifted from the drivers; a printer whose model had no driver still wired. One place per model removes that drift.

## Rejected alternatives

- Branches per model inside shared code: every new model touches several core files.
- Separately published plugin packages: release and distribution work the project does not need; the entry-point mechanism stays only as the discovery path.
- A default model in the add-printer form: a wrong default prints at the wrong resolution without anyone noticing.

## Consequences

- Adding a model is one driver class plus tests; the guard fails if the model id leaks elsewhere (it checks string literals, so API prose stating a hardware fact of one model is a reasoned exception).
- A model without a driver cannot be wired; the five P-touch models of the former class map (PT-E550W, PT-P900, PT-P900W, PT-P910BT, PT-P950NW) have drivers marked `untested`.
- The QL-1110NWB is `untested` until a print on hardware is reported on #259. It declares the 12 to 62 mm rolls of the QL-820NWB as well, since it is the wide model of the same family.

## Enforced by

- `backend/tests/unit/test_no_model_id_literal_outside_plugins.py::test_no_model_id_literal_outside_plugins`
- `backend/tests/unit/printer_models/test_driver_metadata.py::test_every_driver_declares_its_metadata`, `::test_printer_model_registry_module_is_gone`, `::test_a_pjl_string_resolves_to_the_longest_matching_signature`
- `backend/tests/unit/printer_models/test_pt_d600_driver.py`, `backend/tests/unit/printer_backends/test_ptouch_no_half_cutter.py` (rule 7)
- `backend/tests/unit/printer_backends/test_printed_band_width.py::test_a_pt_p900w_prints_a_label_as_large_as_a_pt_p750w`, `::test_a_resolution_that_is_no_whole_multiple_is_refused` (rule 8)
- `backend/tests/unit/printer_models/test_ql1110nwb.py`, `backend/tests/unit/printer_backends/test_brother_ql_backend_102.py::test_102_mm_refused_before_sending_on_the_ql820nwb` (rule 9)
- `backend/tests/unit/services/test_ql_layout_102.py::test_102_along_shows_at_least_the_text_of_62_along` (rule 10)
- `frontend/src/features/settings/PrinterForm.test.tsx`: "starts with no model and does not save without one", "lists the models alphabetically with numbers by value, whatever order the hub sends", "no hard-coded model list in the form" (rule 11)
- `backend/tests/unit/schemas/test_printer_admin_ipp.py::test_tape_printer_still_needs_model` (rule 11, server side)

## Revisit when

A model family appears that is not a Brother raster printer and is not model-agnostic like IPP, or a third party wants to publish a driver package the project should test.

## References

- Supersedes ADR 0004, which holds the history (amendments 2026-11-21 entry points, 2026-12-01 driver metadata, 2026-12-01 QL tapes per model).
- Issues and PRs: [#413](https://github.com/strausmann/labelyard/issues/413) (drivers declare their metadata), [#259](https://github.com/strausmann/labelyard/issues/259) (QL-1110NWB, 102 mm), [#464](https://github.com/strausmann/labelyard/issues/464) (360 dpi models), [#457](https://github.com/strausmann/labelyard/pull/457) (PT-D600, form without default model, sorted list), [#155](https://github.com/strausmann/labelyard/issues/155) (die-cut rolls).
