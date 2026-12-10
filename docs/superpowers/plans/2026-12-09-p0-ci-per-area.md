<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# P0 — CI per touched area (#510) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pull request runs only the heavy CI jobs for the areas it touches; pushes to `main`/`milestone/**` and milestone PRs run everything; contributors can run only the affected tests locally.

**Architecture:** A stdlib-only script `scripts/ci_changes.py` maps a pull request's changed paths to areas (**fail-safe: a path no rule knows runs every area**; "no area" only for an explicit list). A new `changes` job runs it; the heavy jobs (`python`, `swatch-text-metrics`, `web`, `web-e2e`, `docker-build`, `usb-bridge`) get `needs: changes` and a fail-open `if`. Cheap jobs that read files all over the repository always run: `scripts`, `brand-guard`, `privacy-scan`, `reuse`, and a new `repo-guards` job with the backend tests that read files outside `backend/`. The `web` job is split so a backend-only PR skips the frontend checks but still runs the API-types check and the end-to-end tests.

**Tech Stack:** GitHub Actions, Python 3.12 stdlib (+ PyYAML 6.0.3 in workflow tests), `unittest`, pytest markers, Codecov, pytest-testmon.

**Spec:** `docs/superpowers/specs/2026-12-09-milestone-1.9.0-design.md` (package P0) and issue #510 (goal and acceptance).

## Global Constraints

- Public repository: English prose, no real hostnames, addresses or personal data.
- Every action pinned by commit SHA; this plan adds no new action.
- Scripts under `scripts/` are stdlib-only (workflow tests may use PyYAML); `ruff check scripts/` and `ruff format --check scripts/` stay clean; a new script module is added to `known-first-party` in `scripts/ruff.toml`.
- Script tests import their module with the pattern of `scripts/test_brand_guard.py:19-21` (`sys.path.insert(0, …)` + `# noqa: E402`); temporary git repos in tests set `user.name`, `user.email` and `commit.gpgsign=false` like `scripts/test_release_impact.py:524-526`.
- SPDX header on every new file (`AGPL-3.0-or-later`, "Björn Strausmann and Labelyard contributors").
- Full test suite only in CI; locally ruff, the changed test files and counter-tests.
- Conventional Commits, author `projects@strausmann.ch`, no Claude trailers. Target branch `milestone/1.9.0`.
- `website.yml` and `prose.yml` keep their own `paths:` filters; the `changes` job knows no website area.

## Review Focus

1. **The `changes` job fails or is cancelled** (bad base SHA after a force-push, git error): every heavy job must still run, never report "skipped" — a skipped required check counts as passed (`Docker — build smoke test` is required on `main`). Task 2.
2. **A test that reads a file outside its job's area** (ADR index, website docs, examples, SPDX headers of new files, licence files): must still run for a PR that only touches that file. Task 1 (fail-safe mapping, licence files → docker) and Task 2 (`repo-guards` always runs).
3. **A file moved out of an area** (`backend/x.py` → `docs/x.py`): the old path counts, so the backend runs. Task 1 (`--no-renames`).
4. **Paths with spaces or non-ASCII characters:** read as bytes, NUL-separated, decoded as UTF-8, never split on whitespace. Task 1.
5. **A backend change that breaks the UI or the generated API types:** a backend-only PR skips `web` but runs `web-e2e`. Task 2.

---

### Task 1: `scripts/ci_changes.py` — changed paths → areas

**Files:**
- Create: `scripts/ci_changes.py`
- Modify: `scripts/ruff.toml` (`known-first-party` += `"ci_changes"`)
- Test: `scripts/test_ci_changes.py`

**Interfaces:**
- Produces:
  - `AREAS: tuple[str, ...] = ("backend", "web", "docker", "usb_bridge")`
  - `areas_for(paths: Iterable[str]) -> frozenset[str]` — the union over all paths of the areas each matching rule adds; a path that matches no rule adds **every** area.
  - `run_all(event: str, base_ref: str, head_ref: str) -> bool` — true for `push`; for `pull_request` true when `head_ref` starts with `milestone/` and `base_ref == "main"`.
  - `changed_paths(base: str, head: str) -> list[str]` — `git diff --no-renames --name-only -z <base>...<head>`, output taken as bytes, split on `\0`, decoded UTF-8; no shell.
  - CLI: `python3 scripts/ci_changes.py --event E --base-ref B --head-ref H [--base SHA --head SHA]`. Decides `run_all` before any git call (on `push` the base values are empty). Writes one `<area>=true|false` line per area, in `AREAS` order, to the file named by `$GITHUB_OUTPUT` (stdout when unset). Non-zero exit and no output lines on a git error.

Rules (prefix or exact match; rules add up, a path can match several):

| Paths | Areas |
|---|---|
| `.github/workflows/**`, `.github/actions/**`, `scripts/ci_changes.py`, `codecov.yml`, `backend/pyproject.toml`, `frontend/package.json`, `frontend/pnpm-lock.yaml`, `frontend/.nvmrc`, `package.json`, `Makefile`, `licence-policy.yml` | all |
| `backend/**` | backend, docker |
| `frontend/**`, `docs/brand/labelyard/**` (byte-compared by `frontend/src/pwa.test.ts`), `docs/licence-test-vectors.json` (read by `frontend/src/licences/build.test.ts`) | web, docker |
| `.dockerignore`, `licences/**`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `scripts/licence_snapshot.py` | docker |
| `examples/usb-bridge/**` | usb_bridge |
| **No area** (read only by always-running jobs or by none): `docs/**` (except the two `docs/` entries above), `website/**`, `examples/**` (other than usb-bridge), `release-notes/**`, `dev/**`, `scripts/**` (other than the two above), `LICENSES/**`, `README.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `CLA.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `CLAUDE.md`, `REUSE.toml`, `.releaserc.json`, `commitlint.config.cjs`, `.vale.ini`, `.vale/**`, `.github/ISSUE_TEMPLATE/**`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/copilot-instructions.md`, `.github/labels.yml`, `.github/CODEOWNERS`, `.github/dependabot.yml`, `.github/dockerhub/**`, `.github/release-tools/**`, `.gemini/**`, `.well-known/**` | none |
| anything else | all (fail-safe) |

- [ ] **Step 1: Write the failing tests** (`unittest`, stdlib only)

```python
class AreasFor(unittest.TestCase):
    def test_docs_only_touches_no_area(self):
        self.assertEqual(areas_for(["docs/x.md", "README.md", "website/src/a.mdx", "release-notes/1.9.0.md"]), frozenset())
    def test_backend_runs_backend_and_docker_not_web(self):
        self.assertEqual(areas_for(["backend/app/main.py"]), {"backend", "docker"})
    def test_frontend_runs_web_and_docker_not_backend(self):
        self.assertEqual(areas_for(["frontend/src/App.tsx"]), {"web", "docker"})
    def test_unknown_path_runs_everything(self):
        self.assertEqual(areas_for(["some-new-top-level.toml"]), frozenset(AREAS))
    def test_manifests_lockfiles_and_workflows_run_everything(self):
        for p in (".github/workflows/ci.yml", "backend/pyproject.toml", "frontend/package.json",
                  "frontend/pnpm-lock.yaml", "licence-policy.yml", "scripts/ci_changes.py"):
            self.assertEqual(areas_for([p]), frozenset(AREAS), p)
    def test_licence_files_run_docker(self):
        for p in ("licences/snapshot.json", "LICENSE", "THIRD_PARTY_NOTICES.md", "scripts/licence_snapshot.py"):
            self.assertIn("docker", areas_for([p]), p)
    def test_brand_and_licence_vectors_run_web(self):
        for p in ("docs/brand/labelyard/logo.svg", "docs/licence-test-vectors.json"):
            self.assertEqual(areas_for([p]), {"web", "docker"}, p)
    def test_usb_bridge(self):
        self.assertEqual(areas_for(["examples/usb-bridge/bridge.py"]), {"usb_bridge"})
    def test_path_with_space_and_umlaut(self):
        self.assertEqual(areas_for(["backend/tests/fixtures/Grüne Datei.json"]), {"backend", "docker"})

class RunAll(unittest.TestCase):
    def test_push_runs_all(self): self.assertTrue(run_all("push", "", ""))
    def test_milestone_pr_into_main_runs_all(self): self.assertTrue(run_all("pull_request", "main", "milestone/1.9.0"))
    def test_feature_pr_into_milestone_is_selective(self): self.assertFalse(run_all("pull_request", "milestone/1.9.0", "fix/x"))
    def test_fix_pr_into_main_is_selective(self): self.assertFalse(run_all("pull_request", "main", "fix/x"))

class ChangedPaths(unittest.TestCase):  # throwaway git repo in a TemporaryDirectory
    def test_rename_out_of_backend_reports_the_old_path(self): ...  # git mv backend/a.py docs/a.py → "backend/a.py" in result
    def test_nul_separated_paths_keep_spaces_and_umlauts(self): ...  # "docs/a b.md", "docs/grün.md" → exactly these strings

class Cli(unittest.TestCase):
    def test_docs_only_diff_writes_false_for_every_area(self): ...   # lines in AREAS order, all "=false"
    def test_push_writes_true_without_calling_git(self): ...          # --event push --base "" → all "=true", runs outside a git repo
    def test_bad_base_sha_exits_non_zero_and_writes_nothing(self): ...
```

- [ ] **Step 2: Run and see them fail** — `python3 -m unittest scripts/test_ci_changes.py -v` → ERROR `ModuleNotFoundError: ci_changes`.
- [ ] **Step 3: Implement `scripts/ci_changes.py`** with the interfaces and rules above; add `ci_changes` to `scripts/ruff.toml`.
- [ ] **Step 4: Run tests, lint, format** — `python3 -m unittest scripts/test_ci_changes.py -v && ruff check scripts/ && ruff format --check scripts/` → OK.
- [ ] **Step 5: Counter-tests**, each reverted after:
  - `backend/**` row to only `backend` → `test_backend_runs_backend_and_docker_not_web` red.
  - fail-safe default to "none" → `test_unknown_path_runs_everything` red.
  - drop `--no-renames` → `test_rename_out_of_backend_reports_the_old_path` red.
  - drop `-z` (split on newlines) → `test_nul_separated_paths_keep_spaces_and_umlauts` red.
  - `run_all` always `False` → `test_push_runs_all` red.
- [ ] **Step 6: Commit** — `ci(changes): map a pull request's changed paths to CI areas (#510)`

### Task 2: Wire `changes`, split `web`, add `repo-guards`

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `backend/pyproject.toml` (marker `repo_guard: reads files outside backend/; runs in the always-on repo-guards CI job (#510)`)
- Modify: the backend test modules that read files outside `backend/` (add `pytestmark = pytest.mark.repo_guard`)
- Test: `scripts/test_ci_workflow_areas.py`, `backend/tests/unit/test_repo_guard_marker.py`

**Interfaces:**
- Consumes: the CLI of Task 1.
- Produces: job `changes` (`id` on the CLI step, e.g. `areas`; `outputs: {backend, web, docker, usb_bridge}` = `${{ steps.areas.outputs.<area> }}`).

**`changes` job:** `runs-on: ubuntu-24.04`, `timeout-minutes: 5`, checkout with `fetch-depth: 0` and `persist-credentials: false`, one step `id: areas` running the CLI; `github.event_name`, `github.base_ref`, `github.head_ref`, `github.event.pull_request.base.sha`, `github.event.pull_request.head.sha` passed through `env:` and quoted in `run:` (no `${{` in the script body).

**Heavy jobs and their condition** — the `if:` is exactly this string (fail-open):

```yaml
needs: changes
if: ${{ !cancelled() && (needs.changes.result != 'success' || needs.changes.outputs.<OUT> == 'true') }}
```

| Job | `<OUT>` |
|---|---|
| `python`, `swatch-text-metrics` | `backend` |
| `web` | `web` |
| `web-e2e` | `backend` and `web`: `… || needs.changes.outputs.backend == 'true' || needs.changes.outputs.web == 'true')` |
| `docker-build` | `docker` |
| `usb-bridge` | `usb_bridge` |
| `scripts`, `brand-guard`, `privacy-scan`, `reuse`, `repo-guards` | no `needs: changes`, always run |

**Split of today's `web` job** (`ci.yml:286-365`); both keep `defaults.run.working-directory: frontend`:
- `web` — "Web — typecheck, lint, test, build": checkout, `pnpm/action-setup`, `setup-node`, Install dependencies, Typecheck, Lint, Unit tests (coverage threshold 70), Unit tests of the build scripts, Build, Built output checks (keeps `env: REQUIRE_DIST: "1"`). No `setup-python`, no backend install.
- `web-e2e` — "Web — API types and end-to-end": checkout, `pnpm/action-setup`, `setup-node`, Install dependencies, `setup-python` (with its pip cache), Install backend (for the OpenAPI export), API types are up to date, Install the browser, End-to-end tests (`E2E_PYTHON`), Component layout checks, Keep the Playwright report (`if: failure()`). No separate Build step: `frontend/playwright.config.ts:48` builds before serving.

**`repo-guards` job** — "Repo guards — tests that read files outside backend/": checkout, `setup-python` 3.12 with pip cache, `pip install -e '.[dev]'` in `backend/`, then `pytest -m repo_guard -n 4 -p no:cacheprovider --no-cov -q` in `backend/`. The `python` job keeps running these tests too (no `-m "not repo_guard"`), so coverage is unchanged.

Which modules get the marker: every test module under `backend/tests/` that opens a path outside `backend/` (the reviewer found at least `unit/test_adr_index.py`, `test_docs_paths.py`, `test_spdx_headers.py`, `test_licence_metadata.py`, `test_examples_compose.py`, `test_workflow_pins.py`, `test_release_workflows.py`, `test_decision_register.py`, `test_licence_workflows.py`, `test_documented_image_version.py`, `test_brand_identity.py`, `test_config_reference_ui_claims.py`, `test_placeholder_secrets.py`; candidates from `grep -rlE 'parents\[[2-9]\]|REPO_ROOT|git ls-files' backend/tests`). Decide per module by reading it; list the result in the commit message.

- [ ] **Step 1: Write the failing workflow tests** (`unittest` + PyYAML on `.github/workflows/ci.yml`)
  - `test_changes_job_checks_out_full_history` — `fetch-depth` is `0`; the CLI step has an `id`; each job output references `steps.<id>.outputs.<area>`.
  - `test_heavy_jobs_have_the_exact_fail_open_condition` — for each row of the table, `needs` contains `changes` and `if` equals the template with `<OUT>` filled in (exact string, after stripping whitespace).
  - `test_always_jobs_do_not_depend_on_changes` — `scripts`, `brand-guard`, `privacy-scan`, `reuse`, `repo-guards` have no `needs: changes` and no `if`.
  - `test_no_expression_inside_the_changes_script` — the `run:` text of `changes` contains no `${{`.
  - `test_web_split_keeps_every_former_step_and_action` — the union of `web` and `web-e2e` contains every step name and every `uses:` action of the former `web` job (both as literal sets in the test); `API types are up to date`, `End-to-end tests`, `Keep the Playwright report` only in `web-e2e`; `Unit tests (coverage threshold 70)` only in `web`; `setup-python` only in `web-e2e`; both have `defaults.run.working-directory == "frontend"`; `REQUIRE_DIST` on `Built output checks` in `web`.
  - `test_repo_guards_runs_the_marked_tests` — the job runs `pytest -m repo_guard`.
- [ ] **Step 2: Write the failing marker test** `backend/tests/unit/test_repo_guard_marker.py::test_every_module_reading_outside_backend_is_marked` — scans `backend/tests/**/test_*.py` source for `REPO_ROOT`, `git ls-files`, and `Path(__file__)…parents[N]` where N is evaluated **per file**: it reaches above `backend/` when N ≥ the file's depth below `backend/` (e.g. `tests/unit/x.py` → `parents[3]` is the repository root, `tests/integration/api/x.py` → `parents[3]` is still `backend/`). It asserts those modules set `pytestmark` with `repo_guard`. Its docstring states what it cannot see (paths built from strings such as `"../frontend/dist"`, `conftest.py` and `tests/helpers/` are not scanned, strings in comments) and why no behavioural test is possible; its failure message names file and line. Pin the depth rule with two cases in the same file: a module under `tests/integration/api/` using `parents[3]` is **not** flagged, `tests/unit/scripts/test_licence_report.py` (`parents[4]`) **is**.
- [ ] **Step 3: Run and see them fail** — `python3 -m unittest scripts/test_ci_workflow_areas.py -v` → FAIL; in `backend/`: `pytest tests/unit/test_repo_guard_marker.py -q` → FAIL.
- [ ] **Step 4: Edit `ci.yml`, `pyproject.toml` and the test modules** as specified; a comment above `changes` names #510 and the fail-open reason.
- [ ] **Step 5: Run** — the two test files above → OK; in `backend/`: only the test modules whose marker you changed, `pytest <those files> -q --no-cov -x` (local, sequential; the full `-m repo_guard` set runs in CI) → passes; `ruff check scripts/ backend/tests/unit/test_repo_guard_marker.py`.
- [ ] **Step 6: Counter-tests**, reverted after: `&&` instead of `||` in `web`'s `if` → exact-condition test red; remove the marker from `test_adr_index.py` → marker test red; move `Unit tests (coverage threshold 70)` into `web-e2e` → split test red.
- [ ] **Step 7: Commit** — `ci: run only the heavy jobs for the areas a pull request touches (#510)`

### Task 3: Codecov and local selective tests

**Files:**
- Modify: `codecov.yml` — add `flag_management: individual_flags: [{name: backend, carryforward: true}]`
- Modify: `backend/pyproject.toml` — dev extra `pytest-testmon>=2.1` with a one-line comment (purpose, licence MIT)
- Modify: `.gitignore` — `.testmondata*`
- Modify: `CONTRIBUTING.md` — section "Running only the tests your change touches" next to the `pytest` commands (lines 97–100); paragraph "Which CI jobs run" (the area rules and always-on jobs of Tasks 1–2, the run-all cases, the local preview `python3 scripts/ci_changes.py --event pull_request --base-ref main --head-ref x --base origin/main --head HEAD`)
- Test: `scripts/test_ci_workflow_areas.py` (extend)

Expected Codecov behaviour, documented in CONTRIBUTING: a PR that skips the backend uploads nothing, so Codecov posts no status and no comment for it (not red; not a required check); a PR that runs the backend uploads with flag `backend`, and carry-forward keeps the flag's coverage when a later commit of the same PR skips it.

- [ ] **Step 1: Failing test** `test_backend_coverage_is_carried_forward` — `codecov.yml` has `flag_management.individual_flags` with an entry `{name: backend, carryforward: true}`; the upload step in `ci.yml` still sends `flags: backend`.
- [ ] **Step 2: Run it** → FAIL.
- [ ] **Step 3: Edit the four files.** CONTRIBUTING: run `pytest --testmon` once to build the map, afterwards it runs only the tests touched by changed code; full suite and coverage stay CI's job; delete `.testmondata` after switching to a branch with many changes.
- [ ] **Step 4: Verify** — test passes; in `backend/`: `pip install -e '.[dev]'`, then `pytest --testmon tests/unit/test_adr_index.py -q` twice: the second run deselects the unchanged tests; once more with `--cov` added, and note in CONTRIBUTING whether the combination works.
- [ ] **Step 5: Commit** — `ci(codecov): carry backend coverage forward; docs: local selective test runs (#510)`

### Task 4: Outcome check in CI (no code)

After Tasks 1–3 are merged into `milestone/1.9.0`, open probe PRs against it; close each unmerged and delete its branch.

- [ ] **Step 1: Docs-only probe** (one line in `docs/learnings/print-feasibility.md`): `python`, `swatch-text-metrics`, `web`, `web-e2e`, `docker-build`, `usb-bridge` **skipped**; `changes`, `scripts`, `repo-guards`, `brand-guard`, `privacy-scan`, `reuse` success; no Codecov status.
- [ ] **Step 2: Frontend-only probe** (a comment in a `frontend/src/` file): `web`, `web-e2e`, `docker-build` run; `python`, `swatch-text-metrics`, `usb-bridge` skipped.
- [ ] **Step 3: Backend-only probe** (a comment in a `backend/app/` file): `python`, `swatch-text-metrics`, `web-e2e`, `docker-build` run; `web`, `usb-bridge` skipped; Codecov project and patch statuses present.
- [ ] **Step 4:** The P0 PR itself (touches `.github/workflows/`) and the push to `milestone/1.9.0` after its merge ran every job.
- [ ] **Step 5:** Comment on #510: the runs (job → state, links); note that "backend-only skips the web job" is met by the split (`web` skipped, `web-e2e` runs on purpose); tick the acceptance boxes.
