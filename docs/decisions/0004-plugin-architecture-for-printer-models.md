<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0004 — Plugin architecture for printer models

- **Status:** Superseded by 0038
- **Amended by:** [0020](0020-backend-kinds-ipp-page-printers.md) — page printers are a separate backend kind (`ipp`), not a model plugin; this ADR still governs the Brother raster families
- **Amended:** 2026-11-21 (#413) — plugins are discovered through entry points as the hub uses them today; the rule that model code lives only in the plugins stays, see "Amendment — 2026-11-21" at the end
- **Amended:** 2026-12-01 (#413) — the drivers declare their model metadata and are the only model list; see "Amendment — 2026-12-01"
- **Amended:** 2026-12-01 (#259) — QL tapes are looked up per model from the driver's `supported_tapes`; see "Amendment — 2026-12-01 (#259)"
- **Date:** 2026-05-10
- **Deciders:** maintainer

## Context

The hub needs to support multiple Brother label-printer model families today (PT-Series and QL-Series) and ideally allow contributors to add support for additional models (more PT models, more QL models, possibly non-Brother families) without forking the project or rewriting core logic.

Models differ in: DPI (PT-Series 180, QL-Series 300), print-head pin count (128 vs 720), media types (TZe-Tape vs DK-Die-Cut), and minor status-block layout details. Models are uniformly identified by the SNMP `enterprises.2435.2.3.9.1.1.7.0` PJL string (`MFG:Brother;CMD:...;MDL:<model>;CLS:PRINTER;`).

The maintainer wants the hub to be modular: "the container is general, modules can optionally be trained for additional printer models."

## Decision

Every printer-model-specific behaviour lives in **one Python module per model family** under `backend/app/printer_models/<series>.py`, implementing the `PrinterModel` protocol from `printer_models/base.py`.

A **registry** (`printer_models/registry.py`) holds all loaded plugins. At runtime, when the hub first contacts a printer, it:

1. Reads the printer's SNMP PJL string (`enterprises.2435.2.3.9.1.1.7.0`)
2. Asks `ModelRegistry.find_by_pjl(pjl_string)` for the matching plugin
3. Uses that plugin for all subsequent operations on that printer

No model-specific logic exists outside the plugin module. `PrinterService`, `PrintQueue`, `StatusProbe`, and the API layer all interact with the abstract `PrinterModel` interface only.

## Options considered

### Option A — Plugin protocol + registry (chosen)
- Pros: matches maintainer's "modular" requirement; new models = new file + register call; easy to test in isolation; CodeQL can analyse each plugin separately; community contributions land as PRs that touch one file
- Cons: slightly more abstraction up front; registry pattern needs unit tests of its own

### Option B — One file per concern, model-specific branches inside
- Pros: simpler initially
- Cons: every new model touches several core files; merge conflicts grow; testing in isolation is harder; doesn't match maintainer's intent

### Option C — External plugin packages (entry points)
- Pros: third parties could ship pip-installable plugins
- Cons: significant overkill for the foreseeable scale; harder to package as a single container image; adds a release/distribution dimension we don't need yet

## Consequences

- Directory structure under `backend/app/printer_models/`:
  - `base.py` — `PrinterModel` Protocol + shared dataclasses (`StatusBlock`, `TapeSpec`, `PrintOptions`)
  - `registry.py` — `ModelRegistry` with `register()`, `find_by_pjl()`, `find_by_snmp_oid_value()`
  - `pt_series.py` — Brother PT-E550W, PT-P710BT, PT-P750W
  - `ql_series.py` — Brother QL-800, QL-810W, QL-820NWB
  - (future) `<other>_series.py`
- `PrinterModel` Protocol surface: `model_id`, `pjl_signatures`, `snmp_model_oid_value_substr`, `dpi`, `print_head_pins`, `query_status()`, `parse_status_block()`, `build_print_job()`, `width_to_pixels()`
- Tests: each plugin gets `tests/unit/printer_models/test_<series>.py` with mock TCP responses
- New plugin contributions: see `docs/plugin-development.md` (separate doc)
- Plugin auto-discovery on hub startup; manual override possible via env var if PJL discovery fails
- Major model behaviour changes (e.g. new tape types) bump the project's minor version (additive); breaking changes in the `PrinterModel` protocol bump major

## References

- Issue [#10](https://github.com/strausmann/label-printer-hub/issues/10) — PT-Series plugin
- Issue [#11](https://github.com/strausmann/label-printer-hub/issues/11) — QL-Series plugin
- Brother PJL identification spec: `docs/research/` (when migrated from maintainer's mono-repo)
- Related: ADR 0002 (Python backend), ADR 0006 (status sources)

## Amendment — 2026-11-21 (ADR audit, #413): entry points as used today; the rule stays

**Discovery runs through entry points.** Option C above rejected "external plugin packages (entry points)". The mechanism is in use today for the plugins the hub ships: model families, backends and integrations are entry-point groups declared in the hub's own `backend/pyproject.toml` (`label_hub.integrations` at lines 68-71, `label_hub.printer_backends` at 73-75, `label_hub.printer_models` at 77-79). They are walked once at start (lifespan step 2, `backend/app/main.py:279`; `ModelRegistry.ensure_discovered`, `backend/app/printer_models/registry.py:135`; `BackendRegistry.ensure_discovered`, `backend/app/printer_backends/__init__.py:53`; `backend/app/integrations/__init__.py:41`). A plugin that fails to load is logged and skipped. A package installed into the image that declares the same groups is loaded as well, and the plugin authoring guide says so (`website/src/content/docs/developers/plugin-authoring.md:55`); the project publishes, versions and tests no such package, so the release and distribution work Option C warned about is still not taken on. The two raster backends are chosen by the printer's `backend` value through `BackendRouter` (`backend/app/services/backend_router.py:21-22`); the backend group itself lists `mock` and `ptouch`.

**The rule "no model-specific logic exists outside the plugin module" stays and is enforced** (maintainer, 2026-11-21). It is not met yet:

- `backend/app/services/printer_model_registry.py:38-41` keeps a second model list with display texts for the admin UI. This is the open violation; #413 (milestone 1.8.0) removes it, lets the plugins report their metadata through the entry points and adds a guard test that fails on model metadata outside the plugins.
- The raster backends map model ids to their library's printer classes and carry a default model id (`backend/app/printer_backends/ptouch_backend.py:51-57,276`, `backend/app/printer_backends/brother_ql_backend.py:262`), and the test label reads that map (`backend/app/services/test_label.py:54`). These bind a backend to its library; #413 decides which of them is model metadata that belongs in the plugin.

Detection by the SNMP PJL string still works as described (`backend/app/services/printer_runtime.py:185-186`).

## Amendment — 2026-12-01 (#413): the drivers declare their metadata; no model list outside the plugins

**Discovery stays as used today:** the drivers are found through the in-package entry points (`label_hub.printer_models` in `backend/pyproject.toml`), walked once by `ModelRegistry.ensure_discovered`. No external plugin package is published (Option C stays declined for distribution).

**Each driver declares its model metadata as class attributes** in the `PrinterModel` protocol (`backend/app/printer_models/base.py`): `model_id`, `pjl_signatures`, `snmp_model_oid_value_substr`, `dpi`, `print_head_pins`, and from #413 also `backend` (`ptouch` / `brother_ql`), `family` (`pt` / `ql`), `supported_tapes`, `has_cutter`, `two_color`, `untested` and, for P-touch drivers, `ptouch_class` (the class of the `ptouch` library the tape backend prints with).

- `untested = True` marks a model the hub drives the same way as a tested one but that nobody has printed on. The five P-touch models the tape backend's class map wired before #413 without a driver (PT-E550W, PT-P900, PT-P900W, PT-P910BT, PT-P950NW) become such drivers, so a stored printer of one of them stays wired. The printer form shows them with a "not tested" suffix; the README and the website hardware table keep listing only the tested models.
- When several signatures match a discovered PJL or SNMP string, the longest wins (PT-P900 is part of PT-P900W).

**No model list outside the plugins.** The class map of the tape backend, the default model ids of both raster backends and of `PTouchBackend.from_settings`, and `services/printer_model_registry.py` are gone: the tape backend and the test label read the `ptouch` class from the driver (`ModelRegistry.find_by_model_id`), both backends take the model id as a required argument, and the admin UI reads the models from `GET /api/v1/printer-models`, which lists the registered drivers with their metadata. The web app builds a model's display name from one translated template per family, so a new model needs no translation entry. A model is therefore added in exactly one place, its driver.

**Enforced by a guard test:** `backend/tests/unit/test_no_model_id_literal_outside_plugins.py` fails on a model id inside a string literal outside `app/printer_models/` (backend) or in the web app's sources, with a short list of reasoned exceptions (API prose stating a hardware fact of one model).

## Amendment — 2026-12-01 (#259): tape tables per model, not per series

**The tape a QL print uses is looked up for the printer's model:** `TapeRegistry.lookup_ql(model_id, width_mm, media_type)` (`backend/app/services/tape_registry.py`) reads the endless DK rolls from the `supported_tapes` of that model's driver. Before #259 one table served the whole QL series. With the Brother QL-1110NWB on 102 mm continuous rolls that no longer holds: a series-wide table would offer 102 mm on the QL-820NWB, and its 62 mm head cannot print it.

- The QL drivers share their behaviour through a base class without a `model_id` (`_QLDriverBase` in `backend/app/printer_models/ql.py`), so the registry never registers the base. Each model is a subclass with its own ids, head and rolls: `QL820NWBDriver` keeps the 12-62 mm table and its behaviour, and `QL1110NWBDriver` declares one 102 mm roll (1164 printable dots at 300 dpi, `brother_ql` label `"102"`). The narrower rolls fit the QL-1110NWB too; they are not declared until they are verified on it (#155).
- The QL backend maps a width to its `brother_ql` label and refuses, before anything is sent, a width the printer's driver does not declare (`_ql_label_of(tape_spec, model_id)` in `backend/app/printer_backends/brother_ql_backend.py`). The test label takes its band from the same `supported_tapes`; a QL model without a driver keeps the 12-62 mm table, as a P-touch model without one keeps the standard pins.
- The layouts are per roll width, not per model: `backend/app/services/ql_layout.py` holds a 62 mm and a 102 mm row of the across presets and of the along band. A model only reaches a width through its `supported_tapes`.

The QL-1110NWB is `untested` until a print on hardware is reported on #259. It is still added in one place only, its driver; the guard test of the amendment above stays green.
