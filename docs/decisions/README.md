<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Architecture Decision Records (ADRs)

This directory holds the binding architecture decisions for this project. Each decision is one file. A merged ADR is never edited again except its status header — a changed decision gets a new ADR that supersedes the old one (see [How we record decisions](#how-we-record-decisions)).

## Why ADRs?

So that anyone (including future-us) can answer **"why did we do it this way?"** by reading one short document — not by archeology through commits, issues, and chat logs.

## How to read

Start with [`0015-single-process-deployment.md`](0015-single-process-deployment.md), which is the highest-level decision (it supersedes 0001). The others slot into it.

Each ADR follows the [Nygard format](https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions): Context → Decision → Consequences.

## Index

| # | Title | Status |
|---|---|---|
| [0001](0001-two-container-architecture.md) | Two-container architecture (separate backend and frontend) | Superseded by 0015 |
| [0002](0002-python-fastapi-backend.md) | Python + FastAPI for the backend | Accepted |
| [0003](0003-go-tailwind-htmx-pwa-frontend.md) | Go + Tailwind + HTMX + PWA for the frontend | Superseded by 0016 |
| [0004](0004-plugin-architecture-for-printer-models.md) | Plugin architecture for printer models | Accepted |
| [0005](0005-print-queue-is-mandatory.md) | Print queue is mandatory (printer has none) | Accepted |
| [0006](0006-status-sources-by-phase.md) | Status sources by phase (ESC i S / passive / SNMP) | Accepted |
| [0007](0007-docker-image-tag-scheme.md) | Docker image tag scheme | Accepted |
| [0008](0008-conventional-commits-and-semantic-release.md) | Conventional Commits + semantic-release | Accepted |
| [0009](0009-server-sent-events-over-websockets.md) | Server-Sent Events instead of WebSockets | Accepted |
| [0010](0010-pwa-progressive-enhancement.md) | PWA with progressive enhancement | Accepted |
| [0011](0011-openapi-as-api-contract.md) | OpenAPI as the canonical API contract (generated client types + interactive docs) | Accepted |
| [0012](0012-label-layout-management.md) | Label layouts are first-class, integration-scoped, multi-instance | Superseded by 0032 |
| [0013](0013-browse-cart-bulk-print-ui-pattern.md) | Browse + cart + bulk-print UI pattern | Accepted |
| [0014](0014-pangolin-sso-and-bypass-trusted-for-all-scopes.md) | Pangolin-SSO and Bypass are trusted for all scopes | Superseded by 0019 |
| [0015](0015-single-process-deployment.md) | Single-process deployment: the backend serves the UI | Accepted |
| [0016](0016-react-typescript-web-ui.md) | React + TypeScript web UI | Accepted |
| [0017](0017-settings-in-database-env-locks-encrypted-secrets.md) | Settings in the database; environment locks fields; secrets encrypted | Accepted |
| [0018](0018-decision-register.md) | Public decision register with D/V/L labels | Accepted |
| [0019](0019-proxy-headers-need-trust-token.md) | Proxy identity headers are trusted only with the trust token | Accepted |
| [0020](0020-backend-kinds-ipp-page-printers.md) | Page printers are a backend kind (IPP) with the hub's own client | Accepted |
| [0021](0021-api-versioning.md) | Every API route lives under `/api/v1` | Accepted |
| [0022](0022-design-system-and-app-layout.md) | Design system and app layout | Accepted |
| [0023](0023-sheet-archive.md) | Sheet archive, physical sheets and calibration (D13–D19) | Accepted |
| [0024](0024-runtime-printer-wiring-and-hardware-identity.md) | Printers are wired at runtime through one code path and identified by hardware | Accepted |
| [0025](0025-milestone-branches-for-minor-and-major-releases.md) | Minor and major releases come from milestone branches | Accepted |
| [0026](0026-rename-to-labelyard.md) | The project is called Labelyard | Accepted |
| [0027](0027-url-token-for-the-grocy-label-webhook.md) | A print-scope key in the URL authenticates the Grocy label webhook | Accepted |
| [0028](0028-sheet-type-catalog.md) | Sheet types ship as a catalog in the image instead of being seeded | Proposed |
| [0029](0029-calibration-runs-and-history.md) | Every calibration print is a numbered run; a saved correction is history | Proposed |
| [0030](0030-confirmed-tape-prints.md) | A tape print counts only when the printer confirms it | Accepted |
| [0031](0031-licence-and-supply-chain.md) | The hub is AGPL-3.0-or-later and every image says what it contains and who built it | Accepted |
| [0032](0032-integration-plugins-and-layout-engine.md) | Integrations are entry-point plugins; a label is a content type drawn by the layout engine | Accepted |
| [0033](0033-server-computed-qr-payloads-and-internal-addresses.md) | Printed QR payloads are computed by the server; internal addresses stay with admins | Proposed |
| [0034](0034-database-migrations-and-the-way-back.md) | Database migrations and the way back | Proposed |
| [0035](0035-cut-between-labels.md) | The cut between labels follows the printer's setting | Accepted |
| [0036](0036-usb-bridge-network-exposure.md) | The USB bridge is an unauthenticated service; the operator isolates it | Accepted |
The [decision register](register.md) lists the short `D<n>` labels cited in code.

## How we record decisions

**ADRs and register rows are written by the project owner only.** Contributors never create or change files under `docs/decisions/`; they describe the decision and its alternatives in the pull request ([CONTRIBUTING.md, Decisions and ADRs](../../CONTRIBUTING.md#decisions-and-adrs)), and the owner records it. This section holds the mechanics for the owner and for anyone reading the records. Rules enforced by a test are marked with the test name.

### When a decision needs a record

Write one when we **chose between alternatives** and code, behaviour, an API, data, the security posture or a process now follows the choice. Typical cases: a rule, a precedence, an accepted risk, a field we disclose on purpose, a validator policy, an alternative we deliberately deferred.

No record is needed for implementation details, a bug fix that introduces no new rule, or wording. When unsure, ask: would someone in 18 months wonder why it is like this, and could not find out from the code?

### ADR or register row

- A **register row** (`D<n>`, `V<n>`, `L<n>`, see [ADR 0018](0018-decision-register.md) and [`register.md`](register.md)) is the short handle: one line, cited by code as `D<n>`. Use a row alone for a small decision whose reasons fit in the title.
- An **ADR** carries the full rationale (context, decision, options, consequences). A row links to its ADR; several rows may share one ADR.
- `D` is a decision, `V` an assumption still to be verified, `L` a lesson learned. Code cites a `D` label where it follows a decision.

### When the owner records it

A pull request that needs a decision carries its description in the PR text (the choice, the alternatives, why). When the owner accepts the PR, the owner writes the ADR and the register row, either as a maintainer commit on the PR branch or in a follow-up PR **before the milestone closes** (see the end check below). A pull request that needs a decision carries the label `status:decision-needed` (set by the owner, removed only once the ADR is committed) and is **not merged before its ADR exists**. This is a rule for the owner, not a CI gate. A decision without a record at merge time is a decision nobody can find again, so the end check lists every one that is still missing.

### What an ADR contains

**One decision per ADR**, written as its rules, **short** (guide: one screen, about 60 lines). It holds only what a reader needs to evaluate and apply the decision: the numbered rules, a few sentences of context, the rejected alternatives in one line each, the consequences, what enforces it and when to revisit it. Derivations, measurements and discussion belong to the issue or pull request and are linked under References. The [template](_template.md) fixes the header fields and sections.

### Never amend a merged ADR — supersede it

**ADRs are not revised; they are replaced by new, more clearly defined ADRs.** Once an ADR is merged, its text is never edited again. The only change allowed is its status header (and the matching index row). In particular there are no "Amendment" sections and no `Amended` header lines.

When a decision changes, narrows or is refined:

1. Write a **new, complete ADR**: restate the context and the decision in full. Do not write a diff against the old one; a reader must understand the new ADR without opening the old one.
2. Set `Supersedes: NNNN` in the new ADR.
3. In the old ADR change **only** the header: `Status: Superseded by NNNN` and the `Superseded by` line. Its text stays as history.
4. Update the [index](#index) rows of both ADRs.
5. **Register rows are never rewritten or reused.** A new label supersedes the old one; the old row stays and its status shows `Superseded`.

An ADR that is **new in a pull request that is still open** may be edited freely until it is merged.

**Relations between ADRs are only `Supersedes` / `Superseded by` (complete replacement) and `Related` (a pointer).** There is no `Amends` / `Amended by`: a change that touches only part of an older decision is a new ADR that supersedes the old one completely, restating what stays.

`backend/tests/unit/test_adr_index.py` checks that a supersede link is written on both ADRs. `backend/tests/unit/test_decision_register.py` rejects an "Amendment" heading and `Amended`, `Amends` and `Amended by` header lines in any ADR that is not on its fixed list of legacy files (those are replaced by superseding ADRs and leave the list then).

### Statuses

| Status | Meaning |
|---|---|
| `Proposed` | Drafted, not yet accepted |
| `Accepted` | Live and binding |
| `Deprecated` | No longer recommended but still present |
| `Superseded by N` | Replaced — see ADR N for the current decision |

An ADR moves from `Proposed` to `Accepted` **in the pull request that ships the change**. If it could not be accepted there, it is `Proposed` only until the milestone's end check (below) and no longer: a milestone does not merge with a `Proposed` ADR whose change has shipped. The status in the register row, the ADR header and the index must agree, and a label that code already uses must not be `Proposed` (`test_decision_register.py`, `test_adr_index.py`).

### Writing and numbering an ADR

1. (Owner) Copy [`_template.md`](_template.md) to `NNNN-short-slug.md`, where NNNN is the **next free number on the milestone branch**, zero-padded.
2. Fill in the sections of the template; keep it to one screen.
3. Add the ADR to the index below and, if it carries a `D<n>` label, to the [register](register.md).
4. **Check open pull requests before taking a number** (`gh pr list`, then look for new files under `docs/decisions/`): two pull requests that take the same number collide at merge. The one that merges second renumbers.

### Milestone end check

Every milestone ends with an **ADR and register audit** before the milestone branch is merged into `main`. Go through the sources — rulings in the milestone's ledger or plan, pull request descriptions, decisions the maintainer made in review or chat — and for each decision that meets "when a decision needs a record" confirm that an ADR or register row exists, is `Accepted`, and that no merged ADR was edited in its text. Record the result as a **table in the milestone pull request**:

| Decision | Source | Record | Status |
|---|---|---|---|
| (what was decided) | (PR, ledger entry, maintainer ruling) | (ADR number / `D<n>`, or "none needed" with the reason) | (Accepted / added in this audit) |

A missing record is written in this audit, before the merge — not left for the next milestone (see [Milestones, branches and releases](../../CONTRIBUTING.md#milestones-branches-and-releases): a release closes its milestone).
