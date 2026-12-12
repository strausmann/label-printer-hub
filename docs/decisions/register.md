<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Decision register

Short, stable labels for decisions that code follows. A comment such as `# D4` or `// D5` marks a line that exists because of that decision, so related code can be found by searching for the label. Architecture decisions with a full rationale live in the [ADRs](README.md); the register is the index from label to decision.

Label kinds: `D<n>` decision, `V<n>` assumption still to be verified, `L<n>` lesson learned. Changing a decided behaviour adds a new label that supersedes the old one; old rows stay. The register is public by design (D9).

A guard test (`backend/tests/unit/test_decision_register.py`) fails if a `D<n>` label appears in `backend/app` or `frontend/src` without a row here, if a label is duplicated, or if an ADR link does not resolve.

| Label | Title | Date | Status | ADR |
|---|---|---|---|---|
| D1 | The single backend process serves the UI | 2026-11-04 | Accepted | [0015](0015-single-process-deployment.md) |
| D2 | React + TypeScript web UI stack | 2026-11-04 | Accepted | [0016](0016-react-typescript-web-ui.md) |
| D3 | Design token set (spec section 5.2) | 2026-11-04 | Accepted | [0022](0022-design-system-and-app-layout.md) |
| D4 | Environment variables win over stored settings and lock the field | 2026-11-04 | Accepted | [0017](0017-settings-in-database-env-locks-encrypted-secrets.md) |
| D5 | Secrets are encrypted with `LABELYARD_SECRET_KEY` and write-only | 2026-11-04 | Accepted | [0017](0017-settings-in-database-env-locks-encrypted-secrets.md) |
| D6 | Printers are managed in the UI | 2026-11-04 | Accepted | — |
| D7 | One-time bootstrap key plus container recovery command | 2026-11-04 | Accepted | [0017](0017-settings-in-database-env-locks-encrypted-secrets.md) |
| D8 | English is the default UI language | 2026-11-04 | Accepted | — |
| D9 | The decision register is public | 2026-11-04 | Accepted | [0018](0018-decision-register.md) |
| D10 | Proxy headers are trusted only with the trust token; legacy header and Basic bypass are opt-in | 2026-11-04 | Accepted | [0019](0019-proxy-headers-need-trust-token.md) |
| D11 | No global part-size or half-cut setting in the foundation | 2026-11-04 | Accepted | — |
| D12 | `ink-500` is `#6B655A` to meet WCAG AA contrast | 2026-11-04 | Accepted | — |
| D20 | The hub is AGPL-3.0-or-later and links to the source of the running build | 2026-11-05 | Accepted | [0031](0031-licence-and-supply-chain.md) |
| D13 | Sheet archive, physical sheets and calibration live in the hub (#150) | 2026-11-05 | Accepted | [0023](0023-sheet-archive.md) |
| D14 | Sheet type geometry is versioned; sheets pin their version | 2026-11-05 | Accepted | [0023](0023-sheet-archive.md) |
| D15 | Cells are reserved at job creation, used on completion, unconfirmed when the outcome is unknown | 2026-11-05 | Accepted | [0023](0023-sheet-archive.md) |
| D16 | Lengths stored in hundredths of a millimetre | 2026-11-05 | Accepted | [0023](0023-sheet-archive.md) |
| D17 | Calibration stores the printer's deviation around the page centre; the hub applies the inverse | 2026-11-06 | Accepted | [0023](0023-sheet-archive.md) |
| D18 | IPP backend kind with an own client | 2026-11-06 | Accepted | [0020](0020-backend-kinds-ipp-page-printers.md) |
| D19 | Imported sheet types are never marked verified | 2026-11-05 | Accepted | [0023](0023-sheet-archive.md) |
| D21 | Minor and major releases come from `milestone/x.y.0` branches; main takes patch and non-releasing changes only | 2026-11-09 | Accepted | [0025](0025-milestone-branches-for-minor-and-major-releases.md) |
| D22 | The project is called Labelyard; names that users' data or clients depend on stay | 2026-11-11 | Accepted | [0026](0026-rename-to-labelyard.md) |
| D23 | The licence lists cover the Python environment and the web bundle the image ships, generated at build time; operating-system packages are covered by the image SBOM and their own copyright files | 2026-11-11 | Accepted | [0031](0031-licence-and-supply-chain.md) |
| D24 | A print-scope API key may authenticate the Grocy label webhook as a literal `token=` URL parameter; admin keys are refused and the token is redacted from the hub's logs | 2026-11-14 | Accepted | [0027](0027-url-token-for-the-grocy-label-webhook.md) |
| D25 | A printer's SNMP community is write-only and bound to its SNMP target; it falls under D5 and is stored encrypted from 1.8.0 (#412) | 2026-11-21 | Accepted | [0017](0017-settings-in-database-env-locks-encrypted-secrets.md) |
| D26 | The access log is one line per request in nginx combined format with its own redaction; its format is an external interface for log tools | 2026-11-15 | Accepted | [0027](0027-url-token-for-the-grocy-label-webhook.md) |
| D27 | A tape print counts only when the printer confirms it (IPP job state or SNMP label counter); an unknown outcome pauses the printer | 2026-11-18 | Accepted | [0030](0030-confirmed-tape-prints.md) |
| D28 | Every migration has a downgrade; the way back from a release is its downgrade or the backup; new job payload fields go only into containers that ignore unknown keys | 2026-11-21 | Accepted | [0034](0034-database-migrations-and-the-way-back.md) |
| D29 | A printer that could not be wired reports `wiring` and a fixed `wiring_reason` code on its read; the state is kept in memory and never carries the error text (#401) | 2026-11-21 | Accepted | [0024](0024-runtime-printer-wiring-and-hardware-identity.md) |
| D30 | Printed QR payloads of integration items are computed by the server (`qr_payload_for`) and follow `web_url` once set; no internal integration base address reaches a non-admin response, job answers included (#247) | 2026-11-22 | Accepted | [0033](0033-server-computed-qr-payloads-and-internal-addresses.md) |
| D31 | Within `/api/v1` responses only grow; a bounded list keeps its body and names the next page in a `Link` header (`GET /api/v1/sheets`: at most 500 rows); loosenings, tolerated and tightened request changes ship with an upgrade note | 2026-11-22 | Accepted | [0021](0021-api-versioning.md) |
| D32 | Sheet types ship as a read-only catalog in the image (exchange documents, a `meta.json` sidecar with revision, evidence and baseline fields hash, a generated index); nothing is inserted on start, updates are offered and never applied by themselves, and any type without sheets can be deleted (#335) | 2026-11-22 | Accepted | [0028](0028-sheet-type-catalog.md) |
| D33 | The margin sheet code avoids preprint keep-out zones (type zones plus a linked preset), follows the type's band, alignment and offset, is chosen as a rectangle by one placement function and stored with the page; it is placed before the feed mark (#246) | 2026-11-23 | Accepted | [0023](0023-sheet-archive.md) |
| D34 | Every calibration, check and probe page is a run numbered per printer and tray from a counter row taken under the sheet write lock; a number is never reused, a failed submit leaves a gap, and "not submitted" is derived from the job row inside the job retention window (#336) | 2026-11-24 | Accepted | [0029](0029-calibration-runs-and-history.md) |
| D35 | Calibration page and cell QR codes carry the `LYC1` payload (`LYC1:<run>:0:…` on the page, `LYC1:<run>:<cell>` in a cell), a durable printed format later releases must read (#240) | 2026-11-24 | Accepted | [0029](0029-calibration-runs-and-history.md) |
| D36 | The SNMP community of a tape printer is stored sealed under D5, bound to the printer id; a token that does not open leaves the printer not wired (`secret_undecryptable`), with no plaintext fallback, and a new community is sealed without the old key (#412) | 2026-12-01 | Accepted | [0017](0017-settings-in-database-env-locks-encrypted-secrets.md) |
| D37 | Printer-model metadata (id, signatures, resolution, tapes, capabilities, `untested`, the `ptouch` class) lives only in the model drivers; the admin form reads the models from `GET /api/v1/printer-models` and a guard test fails on a model id literal outside the plugins (#413) | 2026-12-01 | Accepted | [0004](0004-plugin-architecture-for-printer-models.md) |
| D38 | Every minor and major release has a valid maintainer-written `release-notes/<version>.md` (template rules checked by one validator); the guard refuses a minor/major without it, the `release-notes` PR check fails early, and a local notes plugin prints it under the version heading above the generated lists (#408) | 2026-12-01 | Accepted | [0025](0025-milestone-branches-for-minor-and-major-releases.md) |
| D39 | The cut between labels is one rule for every tape route: the request's explicit value, else the printer's "Half cut by default", else a full cut; never a half cut without a half cutter; a stored job keeps its cut; in a batch the last label ends with a full cut. Supersedes the half-cut part of D11 | 2026-12-02 | Accepted | [0035](0035-cut-between-labels.md) |
| D40 | The USB bridge (`examples/usb-bridge`, PT-D600) is an unauthenticated network service whose exposure is the operator's to isolate: its crash, thread, deadline, write and device-policy faults are fixed, the SNMP responses are not capped, and the warning stands on the printers page, in the README, the upgrade note and the startup log (#457) | 2026-12-02 | Accepted | [0036](0036-usb-bridge-network-exposure.md) |
| D41 | `GET /api/v1/info` tells an anonymous caller exactly one boolean, `auth.first_run` (whether an enabled, unexpired admin key exists): no names, counts or prefixes; an accepted disclosure that grants nothing, and a `CHANGE_ME*` placeholder for the webhook key, the SSO trust token or the bootstrap key is refused at start (#475) | 2026-12-03 | Accepted | [0049](0049-settings-in-database-env-locks-sealed-secrets.md) |
| D42 | The release tools map `@semantic-release/npm` to `@semantic-release/error` (the plugin is unused and the npm it bundles carried a vulnerable `tar`); remove the mapping with semantic-release 26 on Node 26 (#487) | 2026-12-03 | Accepted | [0031](0031-licence-and-supply-chain.md) |
| D43 | The add-printer form has no default model (the field starts empty and must be chosen; a page printer's is filled from the probe) and the model list is sorted alphabetically in natural order (#457) | 2026-12-03 | Accepted | [0038](0038-printer-model-drivers.md) |
| D44 | The wide-screen width rule: the shell centres content at 1792 px, a settings section sets its width once (`SECTION_WIDTH`) and every block inside shares its left and right edge (#486) | 2026-12-03 | Accepted | [0052](0052-design-system-and-app-layout.md) |
| D45 | A saved calibration correction is a history entry: every save, revert, reset and import is numbered per printer and tray, a save never overwrites one, and a revert writes a new entry. Supersedes the overwrite part of D17 (#336) | 2026-12-03 | Accepted | [0061](0061-calibration-runs-and-history.md) |
| D46 | Spool labels come from a catalogue of fixed layouts per medium until the label designer exists; Classic and Tower replace the swatch label, and `spool_swatch` renders as Classic under `/api/v1` (#493) | 2026-12-03 | Accepted | [0063](0063-spool-label-layouts.md) |
| D47 | Each sheet type keeps an internal log written by the hub: check readings, verification, new versions, catalog updates and admin notes; 500 entries, never exported (#351) | 2026-12-08 | Accepted | [0064](0064-sheet-type-log.md) |
| D48 | A check print may suggest a sheet geometry (least squares, changes under 0.05 mm dropped); it changes nothing until an admin applies it as a new version (#240) | 2026-12-08 | Accepted | [0065](0065-geometry-suggestion-from-check-prints.md) |
| D49 | A sheet page says whether its code or feed mark is waiting (`id_pending`, `feed_mark_pending`) apart from having no room (`id_not_printed`); the flags are answer-only (#403) | 2026-12-08 | Accepted | [0066](0066-sheet-code-waiting-signal.md) |
| D50 | A USB-only P-touch reaches the hub through a bridge in `examples/usb-bridge` that answers raw print and SNMP like a network printer; the hub opens no USB device (#457) | 2026-12-08 | Accepted | [0067](0067-usb-printers-through-a-network-bridge.md) |
| D51 | A failed job stores `<code>: <fixed text>`; the exception's message goes to the log only, and earlier free texts were rewritten once by migration E1 (#405) | 2026-12-08 | Accepted | [0068](0068-job-error-texts-are-fixed-per-code.md) |
| D52 | Work a caller can start is bounded: probe 64 KiB and one deadline, one deadline over a request's lookups, render slots per key and per browser session, 16 KiB incomplete request events, linear placement planning off the event loop (#405, run 31) | 2026-12-08 | Accepted | [0069](0069-work-a-caller-can-start-is-bounded.md) |
| D53 | Free text is cleaned on write (invisible and control characters out, NFC last), stored links refuse user info and mixed-script hosts, a corner radius above half the shorter side is refused (#204) | 2026-12-08 | Accepted | [0070](0070-free-text-and-links-are-cleaned-on-write.md) |
| D54 | Every non-local GitHub Action is pinned to a 40-character commit SHA with a version comment; Dependabot auto-merge reads dependency names through `env` and skips `.github/release-tools`; the licence section of the release notes is found by one unique marker at the very end (#405, run 31) | 2026-12-08 | Accepted | — |
| D55 | Images are pushed with an organization access token; the Docker Hub description and the registry cleanup use a personal access token with that account's own username, because organization tokens cannot edit repository metadata (#444) | 2026-12-08 | Accepted | [0041](0041-docker-image-tag-scheme.md) |
| D56 | Every copyable install example pins one plain image version that is not older than the newest released minor; a guard test keeps the pins in step (#475) | 2026-12-08 | Accepted | — |
| D57 | A Spoolman spool offers only spool layouts: Classic, Tower, Swatch (QL 29–102 mm and sheets, `spool_swatch` is the swatch label again), `spool_line`/`spool_two_lines` on P-touch below 12 mm with the Spoolman short code on 6 mm, and `spool_basic` when Spoolman has no spool data; supersedes D46 (#503) | 2026-12-08 | Accepted | [0071](0071-spool-labels-offer-only-spool-layouts.md) |
| D58 | Release comments are posted by a separate job `comment-release` after `publish-release` succeeded, not by semantic-release (which runs while the release is a draft); a milestone release delivers the union of the milestone's closed issues (not planned and duplicate excluded) and the issues closed by non-milestone PRs of the range; deviates from the wording of D20/#514 ("last step of `publish-release`") (#514) | 2026-12-10 | Accepted | [0072](0072-release-comments-are-posted-after-the-release-is-published.md) |
| V1 | Media type `labels` is settable on the test printer via `media-col` | 2026-11-06 | To verify | — |
| V2 | L4731REV has no vertical gap (pitch 10 mm) | 2026-11-05 | To verify | — |
| V3 | A QR does not scan reliably on 25.4 × 10 mm cells | 2026-11-05 | To verify | — |
| V4 | Corner radius of L4736REV (unknown, to measure) | 2026-11-05 | To verify | — |
