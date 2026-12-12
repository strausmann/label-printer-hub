<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Contributing to Labelyard

Thanks for your interest in contributing! This document explains how to participate effectively.

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). By participating, you agree to abide by its terms.

## Contributor License Agreement

[![CLA assistant](https://cla-assistant.io/readme/badge/strausmann/labelyard)](https://cla-assistant.io/strausmann/labelyard)

Contributions need a signed [Contributor License Agreement](CLA.md). You sign it once through [CLA assistant](https://cla-assistant.io/): when you open your first pull request, the bot comments with a link; follow it, sign in with GitHub and accept. The `license/cla` check must pass before a pull request can be merged.

## Ways to contribute

| Contribution | Where |
|---|---|
| Report a bug | [Issues → Bug report](../../issues/new?template=bug_report.yml) |
| Suggest a feature | [Issues → Feature request](../../issues/new?template=feature_request.yml) |
| **Add a new printer model** | [Issues → Plugin request](../../issues/new?template=plugin_request.yml) — see also [plugin authoring](https://labelyard.app/developers/plugin-authoring/) |
| Ask a question | [Discussions](../../discussions) |
| Improve documentation | PR directly |
| Security issue | See [SECURITY.md](SECURITY.md) (do **not** open a public issue) |

## Development workflow

### 1. Fork & clone

```bash
gh repo fork strausmann/labelyard --clone
cd labelyard
```

### 2. Set up your environment

Backend (Python 3.12+, from `backend/`):
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cd .. && pre-commit install
```

Frontend (from `frontend/`, pnpm):
```bash
pnpm install
pnpm dev          # Vite dev server; /api is proxied to a backend on localhost:8000
```

To build and run the whole hub from source without printer hardware, use the smoke-test compose file (throw-away keys,
one container, built from the local tree):

```bash
export LABELYARD_SECRET_KEY="$(openssl rand -base64 32 | tr '+/' '-_')"
docker compose -f dev/docker-compose.smoke.yml up --build
# UI and API on http://localhost:8000
curl http://localhost:8000/healthz
```

### 3. Create a branch

Branch from `main` for a fix, docs, CI or other non-releasing change, and from the milestone branch `milestone/x.y.0` for a feature. Which base a pull request targets decides what it may contain, see [Milestones, branches and releases](#milestones-branches-and-releases).

Branch naming follows Conventional Commits prefix:

| Prefix | Use for |
|---|---|
| `milestone/x.y.0`, `milestone/x.y.x` | Integration branch of a minor/major milestone, or of a patch milestone `x.y.x` (maintainers create it); its PRs target it |
| `feat/` | New feature |
| `fix/` | Bug fix |
| `docs/` | Documentation only |
| `refactor/` | Code change without behaviour change |
| `test/` | Test additions/changes |
| `chore/` | Tooling, deps, CI |
| `perf/` | Performance |
| `ci/` | CI changes only |

Example: `git checkout -b feat/sheet-cell-history origin/milestone/1.8.0`.

### 4. Make changes — TDD please

This project follows **Test-Driven Development**. Every behaviour change requires:

1. Write a failing test first
2. Make the test pass with minimal code
3. Refactor if needed
4. Commit (Conventional Commits)

Run tests (from `backend/`; the web UI has its own tests, see [Local CI checks](#local-ci-checks)):
```bash
pytest                          # all
pytest tests/unit -v            # unit only
pytest tests/integration -v     # integration
pytest tests/hardware -v -m hw  # hardware-in-the-loop (skipped by default)
```

#### Running only the tests your change touches

`pytest-testmon` is part of the `dev` extra. Run it once to build its map of which test uses which code:

```bash
pytest --testmon
```

From then on the same command runs only the tests that touch code you changed, and deselects the rest. The full suite
and the coverage figure stay the job of CI. Notes:

- Do not combine it with `--cov`: the deselected tests do not count, so the coverage figure is meaningless and
  the 80 % coverage floor fails (`fail_under` in `backend/pyproject.toml` applies to every `--cov` run).
- The map lives in `backend/.testmondata` (git-ignored). Delete it after switching to a branch with many changes, so
  the next run starts from a clean map.

### 5. Commit messages — Conventional Commits

This is **mandatory**. We use [semantic-release](https://github.com/semantic-release/semantic-release) which generates version numbers and changelogs automatically from commit messages.

Format:
```
<type>(<scope>): <subject>

<body>

<footer>
```

Examples:
```
feat(printer-models): add Brother PT-D610BT plugin

Implements PrinterModel protocol for the PT-D610BT desktop label printer.
Tested with TZe-12mm and TZe-24mm tapes.

Closes #42
```

```
fix(queue): retry job no longer duplicates on race

Adds idempotency check before enqueueing the retry copy.
```

```
feat!: rename PrinterService.print() to submit_job()

BREAKING CHANGE: API consumers must update method calls. The new method
returns immediately with a JobId instead of blocking until print is done.
```

| Type | Effect on version | When to use |
|---|---|---|
| `feat` | minor (1.x.0) | New feature |
| `fix` | patch (1.0.x) | Bug fix |
| `perf` | patch | Performance improvement |
| `docs` | none (no release) | Docs only |
| `test`, `refactor`, `chore`, `ci`, `style` | none | Internal |
| `feat!` or `BREAKING CHANGE:` footer | major (x.0.0) | Breaking API change |

Common scopes: `ui`, `sheets`, `printers`, `api`, `queue`, `print`, `status`, `ql`, `auth`, `pwa`, `webhook`, `integrations`, `docker`, `ci`, `deps`, `license`, `examples`.

### 6. Push & open a Pull Request

- Use the [PR template](.github/pull_request_template.md) — fill in all sections
- Link the issue with `Closes #<num>` or `Refs #<num>`
- Wait for CI to pass
- Address review comments

Feature, fix and other topic PRs are squash-merged. The squash commit message **must** follow Conventional Commits — semantic-release will use it. Two kinds of PRs are the exception and are merged with a **merge commit**: the milestone PR `milestone/x.y.0` → `main` and the sync PRs `main` → `milestone/x.y.0` (see [Milestones, branches and releases](#milestones-branches-and-releases)).

### 7. Code review — humans and AIs

| Reviewer | What they look at | How to read their feedback |
|---|---|---|
| **Maintainer (human)** | Architecture fit, ADR compliance, hardware-specific behaviour, judgement calls | Authoritative — addresses or explains why not |
| **Codex** (`chatgpt-codex-connector`) | Reviews every pull request with access to the whole repository: bugs, cross-file effects, security | Take seriously — false positives exist but the signal is good. Reply inline if disagreeing |
| **GitHub Copilot** | When requested on a PR, following [`.github/copilot-instructions.md`](.github/copilot-instructions.md) | Same — read every comment, reply or fix |

**Workflow:**

1. Open the PR (draft is fine)
2. Wait for CI green and the Codex review (comment `@codex review` to request one again after new commits)
3. **Read every AI comment.** Even when you disagree, write a brief reply explaining why — that builds the project's institutional memory of "we don't do X because Y"
4. Address legitimate findings with a follow-up commit and request a new review
5. Mark the PR ready for review when AI feedback is addressed
6. The maintainer reviews next; squash-merge follows their approval

**A PR is not ready to merge if:**
- AI reviewers found issues that haven't been addressed or explicitly dismissed (with reasoning)
- CI is red
- The PR title doesn't follow Conventional Commits
- The PR description is missing the linked issue or hardware-impact note (where relevant)

**One feature = one branch = one PR.** Don't bundle unrelated changes — that defeats the review value. If you discover an unrelated bug while working on a feature, file a separate issue and a separate PR.

**Before opening a PR, skim [`docs/learnings/code-review-patterns.md`](docs/learnings/code-review-patterns.md).** It collects recurring findings from previous AI reviews so you can self-correct in advance. When an AI review surfaces a *new* recurring pattern that's likely to bite future PRs, add it to that file in the same follow-up commit.

**Wait for the AI review, even on small PRs.** Codex usually posts within a few minutes. Merging a small "trivial" PR with `--admin` before they've commented forfeits the review value and makes follow-up comments awkward to address. If a PR is *truly* time-critical (security fix, broken main), call it out explicitly in the PR description and own that you're skipping the review window — and address any post-merge comments in a follow-up PR.

**Side-effects must be in the PR description.** If a PR primarily fixes A but also changes B, list both in the description. Reviewers shouldn't have to discover changes by reading the diff line by line.

## Decisions and ADRs

Architecture decision records (ADRs) and the decision register belong to the project owner. **Do not add or edit files under `docs/decisions/`**, and do not add `D<n>` labels to code; a pull request that does is asked to drop them.

If your change makes a choice between alternatives that code, behaviour, an API, data, security or a process then follows (a rule, a precedence, an accepted risk, a field disclosed on purpose, a validator policy, a deliberately deferred option):

1. In the **Decision** section of the pull request template tick "This PR needs a decision" and fill in the decision in one sentence, the alternatives (one line each), what it affects and whether it replaces an earlier decision. Otherwise tick "No decision needed".
2. Leave the record to the maintainer. The maintainer sets the label `status:decision-needed` on the PR and removes it only once the ADR (and register row) is committed, as a commit on your branch or in a follow-up PR before the milestone closes. The PR is not merged while the label is set.

Implementation details, bug fixes that add no new rule, and wording need no decision. The mechanics (superseding instead of amending, statuses, numbering, the milestone end check) are for the owner and are in [How we record decisions](docs/decisions/README.md#how-we-record-decisions).

## Triage

Issues opened from a form get the labels the form names (for example `area:sheets`). People outside the project cannot set labels themselves, so a maintainer sets the rest while triaging: the type label comes from what the reporter chose, not from the reporter. For the *Sheet type dimensions* form it comes from the `kind` field: "Dimensions are wrong" gets `type:bug`, "Dimensions are confirmed" gets `type:feedback`. For the *Printer compatibility report* form (label `printer-report`) the maintainer adds the `hardware:*` label from the "Kind of printer" field; a report that shows a real defect gets its own `type:bug` issue, linked from the report.

## Adding a new printer model (plugin)

Want to add support for a new Brother model (or even a non-Brother printer)? Excellent.

1. Open a [Plugin request issue](../../issues/new?template=plugin_request.yml) so others know it's in progress
2. Read [plugin authoring](https://labelyard.app/developers/plugin-authoring/) (source: `website/src/content/docs/developers/plugin-authoring.md`)
3. Implement `app/printer_models/<your_model>.py` against the `PrinterModel` protocol
4. Add tests in `tests/unit/printer_models/test_<your_model>.py`
5. If you have hardware: add an integration test under `tests/hardware/`
6. Open a PR — title `feat(printer-models): add <Model> plugin`

We try to verify each plugin against real hardware before merging when feasible. If you're contributing a plugin for hardware we don't have access to, we'll merge based on tests + your hardware confirmation.

### Which CI jobs run

CI on a pull request runs only the areas the pull request touches:

| Area | Changed paths | Jobs |
|---|---|---|
| Backend | `backend/` | Python — lint, type, test; Swatch text metrics; Web — API types and end-to-end |
| Web | `frontend/`, `docs/brand/labelyard/`, `docs/licence-test-vectors.json` | Web — typecheck, lint, test, build; Web — API types and end-to-end |
| Docker | `backend/`, `frontend/`, `docs/brand/labelyard/`, `docs/licence-test-vectors.json`, `.dockerignore`, `licences/`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `scripts/licence_snapshot.py` | Docker — build smoke test |
| USB bridge | `examples/usb-bridge/` | USB bridge — tests and lint |

These jobs always run: Scripts — unit tests, Brand guard, Privacy / secret scan, REUSE, and Repo guards.

A pull request that only changes documentation, the website, release notes or the other files that no heavy job reads
(see `scripts/ci_changes.py` for the full list) runs the always-on jobs only. Everything runs when:

- the pull request changes a workflow or a composite action (`.github/workflows/`, `.github/actions/`), the change
  detection itself (`scripts/ci_changes.py`), a dependency or build file (`backend/pyproject.toml`, `package.json`,
  `frontend/package.json`, `frontend/pnpm-lock.yaml`, `frontend/.nvmrc`, `Makefile`), `codecov.yml` or
  `licence-policy.yml`,
- it changes a path the rules do not know (an unknown path is never skipped),
- it is a milestone pull request into `main`, or the change is a push to `main` or a milestone branch,
- the change-detection job itself fails.

A few files outside `frontend/` are read by frontend tests, so changing them runs the web jobs even though they sit in
skipped folders: the two calibration pages under `website/src/content/docs/` (`using/calibration.mdx` and
`de/using/calibration.mdx`), the figures in `website/src/assets/guide/`, and the sheet-type feedback form
`.github/ISSUE_TEMPLATE/sheet-type-feedback.yml`. `scripts/test_frontend_reads_map_to_web.py` fails when a frontend test
reads another file outside `frontend/` that no rule maps to web.

Preview the areas for your branch:

```bash
python3 scripts/ci_changes.py --event pull_request --base-ref main --head-ref x --base origin/main --head HEAD
```

When the backend is skipped, nothing is uploaded to Codecov, so Codecov posts no coverage status and no comment for
that commit. That is expected: it is not a failure and not a required check. When the backend runs, its coverage is
uploaded with the flag `backend`. The flag is set to carry forward, which only takes effect on a commit that uploads
coverage under another flag; the backend is the only coverage upload today, so a commit that skips it simply has no
coverage status.

## Local CI checks

Before opening a PR, run from `backend/`:

```bash
ruff check .                  # linting (blocking in CI)
ruff format --check .         # formatting (blocking in CI)
mypy app/                     # type checking (blocking in CI — strict mode)
pytest                        # tests (blocking in CI)
```

And from `frontend/` for the web UI:

```bash
pnpm typecheck && pnpm lint && pnpm test:coverage && pnpm build
pnpm e2e                      # Playwright end-to-end tests against the e2e hub
```

The e2e hubs listen on 8765 (main), 8766 (bootstrap) and 8795 (README screenshots). When one of those ports is taken on
your machine, move it with `LABELYARD_E2E_MAIN_PORT`, `LABELYARD_E2E_BOOTSTRAP_PORT` and `LABELYARD_E2E_SHOTS_PORT`
(for example `LABELYARD_E2E_MAIN_PORT=8775 LABELYARD_E2E_BOOTSTRAP_PORT=8776 pnpm e2e shell.spec.ts`). A value that is not
a port number fails the config with a message naming the variable.

The CI workflow runs the same. **All of them are hard gates** — no warn-only:

- `ruff check` and `ruff format --check` reject style/lint issues
- `mypy` runs in strict mode (configured in `pyproject.toml` `[tool.mypy] strict = true`); type-check failures fail the build
- `pytest` requires all tests pass; coverage floor is 80% (configured in `pyproject.toml`)

If you want to bypass a gate locally during exploration, use `mypy --no-strict-optional` etc., but the merged code must pass strict checks.

PRs that fail any check won't be reviewed until green.

### Web UI: the on-screen keyboard

The hub is used on phones and tablets next to the printer. When a text field has the focus and the on-screen keyboard
is open, the field, its list and the main buttons of a dialog must stay in sight (or be reachable by scrolling inside
the dialog). Browsers shrink the page for the keyboard in two different ways, so a layout that works in one can be wrong
in the other:

- Chromium resizes the layout viewport (`interactive-widget=resizes-content` in `frontend/index.html`); `dvh` follows it.
- iOS Safari and older browsers only shrink `window.visualViewport`; `vh`, `dvh` and `fixed` boxes keep the full height.

So, in `frontend/`:

- Size anything that must stay in sight with `var(--vvh)` (visible height) and `var(--vv-top)` (its offset), published by
  `src/shell/viewport.ts`, not with `vh`/`dvh`/`window.innerHeight`. `ModalDialog` already does: it is as tall as the
  visible area and scrolls inside itself, so use it for every dialog.
- A list or popover that opens beside a field measures against `readViewport()` and measures again while it is open
  (the keyboard usually comes up after the focus has opened the list); see `SheetTypeCombobox`.
- Check a new dialog, combobox or search field in `e2e/short-viewport.spec.ts`: it runs at 1280x500 and 390x400 and with
  a keyboard that only covers the visual viewport, and asserts that the field, the first option and the main buttons lie
  inside the visible area.

### Web UI: screenshots

The README shows generated screenshots (`docs/screenshots/`, one light and one dark file per view). A new UI feature gets
its screenshot in the same PR; an essential UI change updates the affected ones. To render them, run from `frontend/`:

```bash
pnpm screenshots
```

It builds the web UI, starts the e2e hub (`backend/tests/e2e_app.py`) on its fixtures and writes the PNGs; two runs on the
same sources give identical files. Set `E2E_PYTHON` to the backend interpreter (default `.venv/bin/python` in `backend/`).
The views and their file names are listed at the top of `frontend/e2e/readme-screenshots.spec.ts`; add a view there.
The files are not recompressed (so regeneration stays byte-identical); `scripts/check-screenshot-sizes.mjs`, run by
`pnpm screenshots`, fails when a file is over 300 KB.
The Screenshots workflow renders them on demand and opens a PR when they changed. It opens that PR with `GITHUB_TOKEN`,
and GitHub does not start other workflows for it: close and reopen the PR to run the checks.

## Website

The project website <https://labelyard.app> lives in [`website/`](website/) (Astro Starlight). It is the user documentation: install, using, admin, integrations, developers and the configuration reference. Merged changes go live on <https://labelyard.app> from `main`; pull requests only build.

```bash
pnpm -C website install && pnpm -C website dev
```

`pnpm -C website build` exports the API document from the backend first, so install the backend in the active Python (`pip install -e ./backend`) or set `PYTHON` to an interpreter that has it. The configuration reference is generated: edit `website/src/config-descriptions.yml` and run `website/scripts/gen-config-reference.py`.

The website is maintained in English and German together. A change to any page under `website/src/content/docs/` is complete only when the English and the German page change in the same pull request. The `website / locale parity` check fails when a page exists in one language only.

## Writing

Write for the reader: what they want to do, then how. Short sentences, one idea each. German is written natively, not translated word for word, and addresses the reader as „du“. Use the glossary term for every concept, in both languages. A change to the docs is complete only with English and German in the same pull request.

- The terms live in [`docs/glossary.toml`](docs/glossary.toml). Edit it, then run `python3 scripts/glossary.py write`; the website glossary, the Vale rules and the check of the interface texts are generated from it.
- The `prose` check runs [Vale](https://vale.sh/) on the docs. A rejected term or the former product name is an error and fails the check; filler words and long sentences are warnings that are only reported. Run it locally with `scripts/vale_setup.sh`, then `python3 scripts/vale_scope.py | xargs .vale/bin/vale`.
- Details and the reasons: [Writing docs](https://labelyard.app/developers/writing-docs/).

## Dependencies and licences

Every dependency that ships in the container image has to carry a licence the project can redistribute. One file decides: [`licence-policy.yml`](licence-policy.yml) (JSON, which is valid YAML). It holds the allow list (`allow-licenses`) and the reviewed exceptions (`x-licence-exceptions`). Every check reads this file.

| Check | What it judges | Required to merge |
|---|---|---|
| `Dependency review` (workflow *Licence gate*) | Dependencies a pull request **adds or changes**, against the allow list (`actions/dependency-review-action`) | Yes, once the repository ruleset is in place |
| *Licences — backend runtime* | The Python packages `pip install ./backend` resolves. Runs only when `backend/pyproject.toml`, the policy or `backend/scripts/licence_report.py` change | No — Python has no lockfile, so the result depends on what PyPI serves that day |
| Image build (`backend/Dockerfile`, `builder` stage) | The packages that are **installed into the image**. A violation fails the build | Part of the image build |

To run the backend check locally:

```bash
python -m venv /tmp/rt && /tmp/rt/bin/pip install ./backend
python -m venv /tmp/tool && /tmp/tool/bin/pip install pip-licenses==5.5.5
cd backend && /tmp/tool/bin/python -m scripts.licence_report \
  --python /tmp/rt/bin/python --policy ../licence-policy.yml --own-project pyproject.toml
```

It prints every package the policy refuses as `name (licence)` and exits 1.

The image build also compares every package's declared licence with `licences/snapshot.json` (`scripts/licence_snapshot.py check`), so a move between two allowed licences does not go unnoticed. To accept a change, take the lists out of the built image and run `update`: `docker create --name lic <image>`, then `docker cp lic:/opt/app/web/licenses/backend.json .` and `docker cp lic:/opt/app/web/licenses/frontend.json .`, `docker rm lic`, then `python3 scripts/licence_snapshot.py update --backend backend.json --frontend frontend.json`. In a pull request the check fails only when a package that is in both lists changed its licence. A package that is only new or only removed is listed in the step summary without failing the job: the backend has no lockfile, so a rebuild without a warm cache can resolve a different set of transitive packages, and every new package is judged by the licence policy of the image build anyway. The weekly no-cache run uses `check --strict`, which fails on any difference, and is the early warning for a moved set. A Dependabot pull request that pulls in a new transitive package therefore passes; if it moves the licence of an existing package, a maintainer runs `update` as above and pushes the new `licences/snapshot.json` to the Dependabot branch.

**A new dependency whose licence is on the list needs nothing.** If a gate refuses a package whose real licence is acceptable (package metadata that is wrong, ambiguous or missing), add an exception to `x-licence-exceptions` in the same pull request:

```json
{"purl": "pkg:pypi/example", "licence": "BSD-3-Clause", "reason": "Metadata says UNKNOWN; the licence file is the BSD 3-clause text."}
```

- `licence` is the SPDX expression the package really carries, taken from its licence file, and it has to pass the allow list. `reason` says what is wrong with the metadata.
- PyPI purls carry no version (there is no lockfile). npm purls carry the exact version. A PyPI exception applies while the package declares no `License-Expression` at all. If the package declares one that cannot be used as it stands (a non-SPDX id, a `LicenseRef-…`), record that exact string as `reviewed_expression` in the exception; the exception then applies only to that string. A release that declares anything else is judged as declared, and the report says "exception reviewed against X, package now declares Y".
- For an npm package that the dependency graph mis-reports, or reports with no licence at all, also add the purl to `allow-dependencies-licenses`. A test requires an exception with a reason for every purl there. `Dependency review` fails on a dependency whose licence cannot be detected, so such a package is never let through unread.

A licence that is **not** on the allow list is not an exception to add quietly: it is a decision about what the project may redistribute. Open an issue first. `GPL-2.0-only` and `LGPL-2.0-only` are left out on purpose (incompatible with AGPL-3.0), as is anything non-free.

### A licence text is missing

The image build runs `licence_report.py` with `--require-texts`. It stops on purpose when a package of the
backend list has no licence text, because the image must not ship a licence list with holes. The output names each
package and its licence expression. Decide by the expression:

- **A single SPDX id:** the rule depends on the licence text.
  - Licences whose canonical text names no copyright holder (listed in `HOLDER_FREE_FALLBACKS` in
    `licence_report.py`, today only `GPL-3.0-or-later`) get the verbatim canonical text as
    `backend/licences/<SPDX-id>.txt`, one file for every package. Put the source URL and the sha256 in the
    commit body.
  - MIT, BSD and every other licence with a holder line get a text of the package itself, as
    `backend/licences/packages/<normalised-name>.txt`. Take the holder from the package's own source: its
    licence file in the repository or tag, otherwise its metadata. Name that source in the commit body.
    Never reuse another package's holder.
- **A compound or wrong expression** (for example `MIT OR Apache-2.0`, or metadata that is not an SPDX id): add an
  `x-licence-exceptions` entry to `licence-policy.yml` whose `licence` is the single id the package really carries,
  then add that id's text as above. Never guess a text.
- **No usable licence at all:** open an issue, as described below for licences that are not allowed.

To reproduce the check locally, run the builder-stage command against a local venv:

```bash
python -m venv /tmp/rt && /tmp/rt/bin/pip install ./backend
python -m venv /tmp/tool && /tmp/tool/bin/pip install pip-licenses==5.5.5
cd backend && /tmp/tool/bin/python -m scripts.licence_report \
  --python /tmp/rt/bin/python --policy ../licence-policy.yml \
  --own-project pyproject.toml --extra licences/extra-records.json --require-texts
```

## Licence headers

<!-- REUSE-IgnoreStart -->

Every file the project owns starts with two SPDX lines in its own comment syntax:

```text
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
```

Put them at the top, after a shebang (`#!`) or a `<!doctype html>` line if the file has one, and before the
module docstring:

```python
# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
```

The same `#` form applies to shell, YAML, TOML, INI, `Dockerfile`, `Makefile`, `.gitignore` and `.env.example`.

```ts
// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later
```

The same `//` form applies to `.tsx`, `.js`, `.mjs`, `.cjs` and the front matter of an `.astro` component.

```css
/*
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
*/
```

```markdown
<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->
```

The Markdown form also applies to HTML.

- The year is the year the file was created. It is not bumped when the file changes.
- You may add your own line `SPDX-FileCopyrightText: <year> <your name>` below the first one. This is voluntary;
  the [CLA](CLA.md) stays as it is.
- Files that cannot carry a comment (JSON, lockfiles, images, binary fixtures, generated files, the website pages
  with front matter) and third-party files are covered by [`REUSE.toml`](REUSE.toml). A new path there needs a
  comment that says why. Third-party files keep their own licence and copyright.
- `reuse lint` must pass (CI job `reuse`, locally `pipx run reuse lint` from the repository root). The backend test
  `tests/unit/test_spdx_headers.py` also checks that the header is in the file itself wherever a comment is
  possible.

<!-- REUSE-IgnoreEnd -->

## Milestones, branches and releases

Patch releases come from `main`. Minor and major releases come from a **milestone**: an integration branch `milestone/x.y.0` that collects the features of version `x.y.0` and is merged into `main` as one pull request. Releases are still made from `main` only — a milestone ships by merging `milestone/x.y.0` into `main`, never from the milestone branch itself. The decision and its reasons are in [ADR 0057](docs/decisions/0057-milestone-branches-for-minor-and-major-releases.md).

| Change | Branch from | PR targets | Merge style | Released as |
|---|---|---|---|---|
| Feature (`feat`) | `milestone/x.y.0` | `milestone/x.y.0` | squash | part of `x.y.0` |
| Breaking change (`!`, `BREAKING CHANGE:`) | `milestone/x.0.0` | `milestone/x.0.0` | squash | part of `x.0.0` |
| Bug or security fix (`fix`, `perf`) | `main` | `main` | squash | next nightly patch release |
| Docs, CI, chore, refactor, tests | `main` (or the milestone if it belongs to one) | same | squash | not released on its own |
| Milestone | — | `milestone/x.y.0` → `main` | **merge commit** | exactly `x.y.0` |
| Patch milestone | — | `milestone/x.y.x` → `main` | **merge commit** | next free patch `x.y.Z` |
| Sync after a fix | — | `main` → `milestone/x.y.0` | **merge commit** | — |

**Starting a milestone.** A maintainer opens the GitHub milestone `x.y.0` and creates `milestone/x.y.0` from `main`. CI, commitlint, CodeQL and the licence checks run for pull requests into `milestone/**` just as for `main`. Major versions only come through a milestone `x.0.0`.

**Every issue has a release.** An issue gets a milestone when it is opened: a feature the minor milestone `x.y.0` it ships in, a fix the patch milestone `x.y.x`. "Backlog" is only an inbox and is emptied at every release planning; an issue that needs hardware or another issue first is still planned, and the condition is noted in it. The roadmap in the README lists the open feature milestones (`x.y.0`) only, never patch milestones.

**`status:implemented`.** Issues close when their release is merged (`Closes #N` in the milestone PR), not when the work is done on the milestone branch. So that the state is visible before that, a maintainer adds the label `status:implemented` to an issue as soon as its work is complete, reviewed and on `milestone/x.y.0` (or `milestone/x.y.x`). The label means "done, ships with the release"; it does not close the issue, and a release candidate (`x.y.0-rc.N`) is the place to try it. If a later review reopens the work, remove the label again. Milestone progress counts the labelled issues, not the closed ones. When the release is published, it replaces `status:implemented` with `status:released` (see [Releases](#releases)).

**Shipping a milestone.** Open one PR `milestone/x.y.0` → `main` and merge it with a **merge commit**, never squash or rebase. A merge commit keeps every feature commit, so semantic-release computes exactly `x.y.0` at the next release run and the changelog lists each entry. After the release, close the GitHub milestone.

**Patch milestones `x.y.x`.** A group of fixes and hardening for a release line is collected in a patch milestone titled `x.y.x` (branch `milestone/x.y.x`). The title covers every patch `x.y.Z` with `Z >= 1`: the milestone PR gets the next free patch number when it is merged, because Dependabot updates and single fixes may already have released `x.y.1`, `x.y.2` on the way. Such a milestone takes only `fix`, `perf`, `refactor`, `test`, `docs`, `ci`, `chore` and `build` commits; a `feat`, `!` or `BREAKING CHANGE:` belongs in a minor milestone `x.y.0` and fails the `release-impact` check here. Dependabot PRs and single fixes go to `main` at any time, no pauses. Only a `fix` or `perf` commit causes a release (Dependabot commits are `chore(deps)` / `ci(deps)` and do not). After every patch release from `main`, merge `main` back into the milestone branch (the sync PR below).

**A release that merges a milestone closes it.** When a release contains the merge of `milestone/<title>`, that GitHub milestone must have no open issue at release time. Close the issues, move them to another milestone, or have a **maintainer** label an issue `release:waived-by-maintainer` to accept that it stays open; the label is never set by a bot or by the author of the change, and every waived issue is named in the release log (`::warning::release proceeds with waived issues: #…`) and the job summary. Open pull requests in the milestone do not count. A release **without** a milestone merge (Dependabot, a single fix) never looks at a milestone. After the release, close the GitHub milestone.

**Fixes while a milestone is open.** Fixes go to `main` and ship as nightly patch releases. When `main` moves, the [Milestone sync](.github/workflows/milestone-sync.yml) workflow opens a PR `main` → `milestone/x.y.0` (`chore: sync main into milestone/x.y.0`) for every milestone branch that does not contain `main` yet. Merge it with a merge commit. The workflow opens these PRs with `GITHUB_TOKEN`, and GitHub does not start other workflows for them: close and reopen the PR to run the checks.

**Pull requests from outside into a milestone.** A feature from a contributor targets `milestone/x.y.0` like any other (table above). The maintainer takes it over as far as needed, and the contributor's branch is never rewritten:

1. A maintainer may edit the contributor's branch (the PR allows edits by maintainers) and push commits to it.
2. To bring the branch up to date, the maintainer **merges the milestone branch into the contributor's branch**. A maintainer never rebases it or force-pushes to it: the contributor's history and any commits they have not pulled yet stay intact.
3. The PR is merged into the milestone with **squash**, as every other PR (table above).
4. CI for a PR from a fork waits until the maintainer approves the run.
5. When Codex cannot review a fork's PR, the maintainer mirrors it: the PR head goes to a branch `review/pr<N>` of this repository, and a PR with the title `chore: review mirror of #N for Codex` is opened against the same milestone branch. Codex reviews the mirror (`@codex review`), the findings are passed on in the original PR, and the mirror is closed without merging. Only the original PR is ever merged.

**Preview images.** Before a milestone is released, a maintainer can build a preview image from the milestone branch with the **Preview image** workflow (Actions → Preview image → Run workflow, branch `milestone/x.y.0`, version `x.y.0`). Each run publishes the next tag `x.y.0-rc.N` to GHCR and Docker Hub (the same tag on both; the rc number is counted from the GHCR tags):

```bash
docker pull ghcr.io/strausmann/labelyard:1.7.0-rc.1
docker pull docker.io/bstrausmann/labelyard:1.7.0-rc.1
```

A preview is not a release: it gets no Git tag, no GitHub Release, no changelog entry, no `latest` / `x.y` / `x` tags. Previews are removed from both registries once their release exists.

For a patch milestone `x.y.x` use version `x.y.x`: the workflow builds `x.y.<next free patch>-rc.N`. A weekly **Registry cleanup** run prunes `labelyard` on both registries with one rule: it keeps the releases from 1.4.0, their floating tags, `dev` and open previews. On GHCR it also removes every other tag and untagged images, and never touches anything younger than a day; on Docker Hub it deletes closed previews and only lists tags the rule does not know (untagged images there age out by Docker Hub's own policy). It only deletes when the repository variable `GHCR_CLEANUP_ENABLED` is `true`; a manual run defaults to dry-run. Cleanup and preview runs share one concurrency group, so they never overlap, and a newer queued run replaces an older *pending* one: a skipped cleanup or preview run is expected, so re-dispatch it if needed. The rules live in `scripts/ghcr_rules.py` (tests: `scripts/test_ghcr_rules.py`).

**Docker Hub secrets.** The workflows use four repository secrets for Docker Hub:

| Secret | Holds | Used by |
|---|---|---|
| `DOCKERHUB_USERNAME` | The login of the organization access token | Image push (release, preview) |
| `DOCKERHUB_TOKEN` | An organization access token with push rights on `bstrausmann/labelyard` | Image push (release, preview) |
| `DOCKERHUB_ADMIN_USERNAME` | The **personal** username of a member of the `bstrausmann` organization | Docker Hub description, registry cleanup |
| `DOCKERHUB_ADMIN_TOKEN` | A **personal** access token of that account, scope Read, Write, Delete | Docker Hub description, registry cleanup |

An organization access token cannot edit repository metadata (the description answers 403), so the description and the cleanup use the personal pair. The two admin secrets belong together: a username that does not own the token answers 401 at sign-in. The description workflow checks both pairs first and names a failed sign-in in its summary.

**Two guards keep the numbering honest.**

1. The **`release-impact`** check runs on every pull request into `main`. It classifies the PR title (used by a squash merge) and every commit (kept by a merge commit) with the release rules of `.releaserc.json`. From any branch other than `milestone/*` only patch-level or non-releasing changes pass; a `feat`, `!` or `BREAKING CHANGE:` fails and names the milestone branch to target instead. From `milestone/x.y.z` the last release plus the highest impact must equal `x.y.z`, and the GitHub milestone `x.y.z` must be open; from `milestone/x.y.x` it must be a patch `x.y.Z` (a minor or major change fails) and the milestone `x.y.x` must be open. The job summary lists each commit with its impact.
2. The **release guard** runs inside the release itself (`verifyReleaseCmd` in `.releaserc.json`), before anything is tagged or published. The version semantic-release computed must be the next patch of the last release or covered by the title of an open GitHub milestone (`x.y.0` covers itself, `x.y.x` every patch `x.y.Z`, `Z >= 1`). Otherwise the run stops, nothing is released, and an issue `release blocked: computed <version>` is opened. For a minor or major version the guard also checks provenance: the releasing range must contain the merge `Merge pull request #<n> from <owner>/milestone/<version>` on the first-parent line of `main`, and every `feat`, breaking or other above-patch commit must have come in through that merge (a `feat` pushed to `main` and then synced into the milestone does not count). This catches what the PR check cannot see, such as a direct push to `main`. If the releasing range contains a milestone merge (`Merge pull request #<n> from <owner>/milestone/<title>` on the first-parent line), the title must cover the computed version and the milestone must have no open issue except `release:waived-by-maintainer` ones (see above); an API error blocks the release rather than letting it through.

Both use [`scripts/release_impact.py`](scripts/release_impact.py) (tests: `python3 -m unittest discover -s scripts -p 'test_*.py'`).

To see which version semantic-release would compute for a commit message, without publishing anything, run `scripts/release_dry_run.sh "fix: x"` (after `npm ci --ignore-scripts` in `.github/release-tools`); `scripts/release_dry_run.sh --all` replays every sample message of the impact tests and compares the result with `release_impact.py`. The **Release tools** workflow (check `release-tools dry run`) runs `--all` and `--notes` on every PR and push to `main` or `milestone/**`; it does the work only when `.github/release-tools`, `.releaserc.json` or the release scripts changed and otherwise passes at once, so it can be a required check without blocking unrelated PRs.

## Releases

Releases are **scheduled, not on every merge.** Merging to `main` does NOT publish a release — it only bundles changes for the next scheduled release window. Releases are made from `main` only; which changes may reach `main` is described in [Milestones, branches and releases](#milestones-branches-and-releases).

| Trigger | When |
|---|---|
| `cron: '0 4 * * *'` | Nightly at 04:00 UTC. semantic-release analyses commits since the last tag and publishes if there's anything releasable, otherwise skips silently |
| `workflow_dispatch` | Manual button in the Actions tab. Optional `dry-run` input lets a maintainer preview what would be released without publishing |

Every minor and major release must have a maintainer-written `release-notes/<version>.md`, committed on the milestone branch. The file must follow [`release-notes/TEMPLATE.md`](release-notes/TEMPLATE.md). The summary paragraph and `### Highlights` (4 to 7 items, each with an issue link) are required. Optional sections must be the template's, in its order and with its heading texts, and no other headings are allowed. The release prints the file above the generated lists in the GitHub release and in `CHANGELOG.md`. The release guard ([#408](https://github.com/strausmann/labelyard/issues/408)) refuses a release whose file is missing or does not match. The style rules are in [`release-notes/README.md`](release-notes/README.md).

How the file gets into the notes and where it is checked:

- **Position.** The notes plugin [`.github/release-tools/highlights-notes.mjs`](.github/release-tools/highlights-notes.mjs) takes the place of the release notes generator in `.releaserc.json`. It calls the generator, then `python3 scripts/release_impact.py highlights --next <version>`, and puts the file right under the `## [x.y.z]` version heading, above `### Features`. The GitHub release and `CHANGELOG.md` get the same notes, so the text stands at the same place in both. HTML comments are removed before the file is printed.
- **Rules.** `validate_highlights` in `scripts/release_impact.py` checks the template's rules. A summary paragraph comes first, then `### Highlights` with 4 to 7 top-level items (`- ` or `* `) that each name an issue (`#123` or the issue URL). After it only `### Upgrade notes`, `### Hardware and compatibility` and `### Thanks` may follow, each at most once and in that order. No other heading is allowed (lines in fenced code blocks do not count), nor the licence marker, and the file must not be empty. No code fence or HTML comment may stay open at the end of the file, a fence starts at the beginning of its line (not indented, in a list item or in a quote, `fence_not_at_line_start`), and the file holds no raw HTML at all (`raw_html`), not even in a code span or a fenced block: an open element such as `<details>` would turn the generated lists and the licence section that follow into code or hide them, and no check short of a full HTML parser can tell. Write `&lt;details&gt;` to show a tag; this works in prose only, not inside a code span (Markdown shows `&lt;` literally there), so a tag in a code span cannot be written in the highlights at all. Every reason names the line of the file (`unclosed_fence (line 12)`). Every violated rule is reported. `release-notes/TEMPLATE.md` itself must pass with one example item.
- **Pull requests.** The `release-notes` job of `release-impact.yml` runs on pull requests into `main` and `milestone/**`. It validates every changed `release-notes/<version>.md` and the template, and on the milestone PR into `main` it also requires the file of the computed version for a minor or major.
- **Release.** The guard (`verifyReleaseCmd`) refuses a minor or major without a valid file, one line per reason (`release blocked: release-notes/1.8.0.md: highlights_count (3, expected 4–7)`). A patch release needs no file; a file that exists is checked anyway. The `highlights` step checks again before printing, so a refused file never reaches the notes.
- **Preview.** `scripts/release_dry_run.sh --notes 'feat: x' --highlights release-notes/1.8.0.md` prints the notes the release would compute, and `--changelog` instead of `--notes` prints the `CHANGELOG.md` entry. Both run in a throw-away repository and publish nothing (run `npm ci --ignore-scripts` in `.github/release-tools` first).

The release tooling (semantic-release and its plugins, pinned to exact versions with a lockfile) lives only in `.github/release-tools/`; `release.yml` installs it from there. The root `package.json` holds only commitlint.

Behind the scenes, semantic-release reads the Conventional Commit messages on `main` since the previous tag, decides the next semver version and checks it against the release guard (next patch or an open milestone). It then generates the `CHANGELOG.md` entry, pushes the Git tag and creates the GitHub Release as a **draft**.

The repository has GitHub [immutable releases](https://docs.github.com/en/code-security/supply-chain-security/understanding-your-software-supply-chain/immutable-releases) enabled: once a release is published, its assets and its tag are locked. So the release is published last. The jobs of `release.yml` run in this order:

| Job | Does |
|---|---|
| `semantic-release` | Pushes the tag `v<version>` and creates the draft release (`draftRelease` in `.releaserc.json`) |
| `Release images` | Builds and signs the images from the tag and pushes them to GHCR and Docker Hub; its `SBOM` job generates `labelyard-<version>.cdx.json` from the published image |
| `Release SBOM` | Attaches `labelyard-<version>.cdx.json` to the draft |
| `Publish release` | Checks that the draft carries exactly that asset, then publishes it. It is marked "Latest" only when no published release has a higher version |
| `Comment on delivered issues` | Runs only after `Publish release` succeeded. Comments on every delivered issue and adds `status:released` (see below) |
| `Report unpublished release` | Runs only when the release was not published. Its step summary lists the result of each job and the command to finish the release |

**Comments and labels.** After the release is published, every delivered issue gets the comment "This issue has been resolved in version X.Y.Z" with a link to the release, and the label `status:released`. Which issues count: for a milestone release, the closed issues of the milestone except those closed as not planned or duplicate or labelled `status:wontfix` / `status:duplicate`, plus the issues closed by direct fix PRs in the same release range; for any other release, the released PRs and the issues they close. A release that delivers nothing posts nothing. The job is idempotent: a rerun posts no second comment and adds a missing label. If it fails, finish it with `gh run rerun <run-id> --failed`. The job checks the script out **at the release tag**, so a rerun uses the script as it was at the tag. After a fix on `main`, use the manual path from a checkout of `main`: run `git fetch --tags` (the script needs the release tags locally to find the previous one), then put a token with issues write into the shell environment for that one run without typing it into the history: `read -rs GH_TOKEN && export GH_TOKEN` (prompted, not echoed), or `export GH_TOKEN="$(gh auth token)"` when `gh` is logged in with such a token (never put it in a file or a command line). Run `python3 scripts/release_comments.py --repo strausmann/labelyard --version X.Y.Z --dry-run` first, then again without `--dry-run`. The script finds the previous tag itself and is idempotent. A failed comment job does not make the release count as unpublished.

A job that fails stops the jobs after it, so the release stays a draft: nothing half-finished is published. In every case the fix is `gh run rerun <run-id> --failed`; it reruns the failed jobs and the ones after them on `refs/heads/main`. A draft that is left behind is not published by a later release run. `Release SBOM` refuses a release that is already published, because an immutable release takes no further asset.

**A scheduled run only skips publishing when there are no releasable commits since the last tag.** semantic-release evaluates the entire history since the previous release, not just "today's" commits. If a `feat`, `fix`, or `perf` commit is already on `main` from an earlier merge, the next scheduled run **will** publish — adding a `chore` or `docs` commit on top doesn't suppress that. To genuinely skip a release window, the only options are: rely on there being no releasable commits, or postpone merges that would bump the version. A milestone is released at the first release run after its PR is merged.

Maintainers do not manually tag releases. If a hotfix needs to ship before the next scheduled window, use the **Run workflow** button on the Release workflow in the Actions tab. The dry-run input lets a maintainer preview which version would be published before committing.

## Trademarks

Please remember Brother trademarks are the property of Brother Industries, Ltd. (see [README](README.md#trademarks-and-disclaimer)). Don't add wording that suggests endorsement, partnership, or affiliation with Brother Industries, Ltd.
