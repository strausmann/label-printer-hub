# P0 — CI per touched area (#510) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A pull request runs only the CI jobs for the areas it touches; pushes to `main`/`milestone/**` and milestone PRs run everything; contributors can run only the affected tests locally.

**Architecture:** The `web` job is split in two: `web` (typecheck, lint, unit tests, build) and `web-e2e` (API types up to date, build, end-to-end and component layout tests against the real backend), so a backend-only PR skips `web` but still runs the cross-area checks. A stdlib-only script `scripts/ci_changes.py` maps the changed paths of a pull request to areas and writes them as job outputs; a new `changes` job in `ci.yml` runs it, and every area job gets `needs: changes` plus an `if:` that also runs it when `changes` did not succeed (fail open). Codecov carries the backend coverage forward for PRs that skip the backend.

**Tech Stack:** GitHub Actions, Python 3.12 stdlib (+ PyYAML in the workflow tests), `unittest`, Codecov, pytest-testmon.

**Spec:** `docs/superpowers/specs/2026-12-09-milestone-1.9.0-design.md` (package P0) and issue #510 (goal and acceptance).

## Global Constraints

- Public repository: English prose, no real hostnames, addresses or personal data.
- Every action pinned by commit SHA; this plan adds no new action.
- Scripts under `scripts/` are stdlib-only (workflow tests may use PyYAML 6.0.3, already installed by the `scripts` job); `ruff check scripts/` and `ruff format --check scripts/` stay clean (`scripts/ruff.toml`).
- SPDX header on every new file (`AGPL-3.0-or-later`, "Björn Strausmann and Labelyard contributors").
- Full test suite only in CI; locally ruff, the changed test files and counter-tests.
- Conventional Commits, author `projects@strausmann.ch`, no Claude trailers.
- Target branch `milestone/1.9.0`.

## Review Focus

1. **The `changes` job fails or is cancelled** (bad base SHA after a force-push, git error): every area job must still run, never report "skipped" — a skipped required check counts as passed. Test in Task 2.
2. **A file moved out of an area** (`backend/x.py` → `docs/x.py`): the old path must count, so the backend runs. Test in Task 1 (`--no-renames`).
3. **A milestone PR (`milestone/1.9.0` → `main`) that only touches docs since its last push:** still runs everything. Test in Task 1.
4. **Paths with spaces or non-ASCII characters:** parsed from NUL-separated output, never split on whitespace. Test in Task 1.
5. **A backend change that breaks the UI or the generated API types:** a backend-only PR skips `web` but must run `web-e2e` (API types check, end-to-end tests against the real backend). Test in Task 2 (wiring).

---

### Task 1: `scripts/ci_changes.py` — changed paths → areas

**Files:**
- Create: `scripts/ci_changes.py`
- Test: `scripts/test_ci_changes.py`

**Interfaces:**
- Produces:
  - `AREAS: tuple[str, ...] = ("backend", "web", "docker", "scripts", "usb_bridge")`
  - `areas_for(paths: Iterable[str]) -> frozenset[str]`
  - `run_all(event: str, base_ref: str, head_ref: str) -> bool`
  - `changed_paths(base: str, head: str) -> list[str]` (runs `git diff --no-renames --name-only -z <base>...<head>`, splits on NUL)
  - CLI: `python3 scripts/ci_changes.py --event E --base-ref B --head-ref H [--base SHA --head SHA]` writes one `<area>=true|false` line per area to the file named by `$GITHUB_OUTPUT` (stdout when unset); exit 0 on success, non-zero on any git error.

Mapping (first match per path; a path can add several areas):

| Path | Areas |
|---|---|
| `.github/workflows/**`, `.github/actions/**`, `scripts/ci_changes.py`, `codecov.yml`, `package.json`, `pnpm-lock.yaml` (root), `Makefile` | all areas |
| `backend/**` | backend, docker |
| `frontend/**` | web, docker |
| `.dockerignore` | docker |
| `scripts/**` | scripts |
| `examples/usb-bridge/**` | usb_bridge |
| anything else (`docs/**`, `*.md`, `website/**`, …) | none |

`run_all` is true for `push`, and for `pull_request` when `head_ref` starts with `milestone/` and `base_ref == "main"`.

- [ ] **Step 1: Write the failing tests** (`unittest`, stdlib only)

```python
class AreasFor(unittest.TestCase):
    def test_docs_only_touches_no_area(self):
        self.assertEqual(areas_for(["docs/x.md", "README.md", "website/src/a.mdx"]), frozenset())
    def test_backend_runs_backend_and_docker_not_web(self):
        self.assertEqual(areas_for(["backend/app/main.py"]), {"backend", "docker"})
    def test_frontend_runs_web_and_docker_not_backend(self):
        self.assertEqual(areas_for(["frontend/src/App.tsx"]), {"web", "docker"})
    def test_workflow_change_runs_everything(self):
        self.assertEqual(areas_for([".github/workflows/ci.yml"]), frozenset(AREAS))
    def test_lockfile_and_root_manifest_run_everything(self):
        for p in ("pnpm-lock.yaml", "package.json", "codecov.yml"):
            self.assertEqual(areas_for([p]), frozenset(AREAS), p)
    def test_the_script_itself_runs_everything(self):
        self.assertEqual(areas_for(["scripts/ci_changes.py"]), frozenset(AREAS))
    def test_usb_bridge_and_scripts(self):
        self.assertEqual(areas_for(["examples/usb-bridge/bridge.py", "scripts/glossary.py"]), {"usb_bridge", "scripts"})
    def test_path_with_space_and_umlaut(self):
        self.assertEqual(areas_for(["backend/tests/fixtures/Grüne Datei.json"]), {"backend", "docker"})

class RunAll(unittest.TestCase):
    def test_push_runs_all(self): self.assertTrue(run_all("push", "", ""))
    def test_milestone_pr_into_main_runs_all(self): self.assertTrue(run_all("pull_request", "main", "milestone/1.9.0"))
    def test_feature_pr_into_milestone_is_selective(self): self.assertFalse(run_all("pull_request", "milestone/1.9.0", "fix/x"))
    def test_fix_pr_into_main_is_selective(self): self.assertFalse(run_all("pull_request", "main", "fix/x"))

class ChangedPaths(unittest.TestCase):
    # builds a throwaway git repo in a TemporaryDirectory
    def test_rename_out_of_backend_reports_the_old_path(self): ...  # git mv backend/a.py docs/a.py → "backend/a.py" in result
    def test_nul_separated_paths_keep_spaces(self): ...             # file "docs/a b.md" → exactly that string

class Cli(unittest.TestCase):
    def test_writes_one_line_per_area_to_github_output(self): ...   # docs-only diff → every area "=false", lines in AREAS order
    def test_run_all_writes_true_for_every_area(self): ...           # --event push → every area "=true", no git call needed
    def test_bad_base_sha_exits_non_zero(self): ...                  # --base deadbeef → returncode != 0, no output file lines
```

- [ ] **Step 2: Run and see them fail**

Run: `python3 -m unittest scripts/test_ci_changes.py -v`
Expected: FAIL / ERROR — `ModuleNotFoundError: ci_changes`.

- [ ] **Step 3: Implement `scripts/ci_changes.py`** with the interfaces and mapping above (`fnmatch`-free prefix checks; `subprocess.run([...], check=True, capture_output=True)`; no shell).

- [ ] **Step 4: Run tests, lint, format**

Run: `python3 -m unittest scripts/test_ci_changes.py -v && ruff check scripts/ && ruff format --check scripts/`
Expected: all OK.

- [ ] **Step 5: Counter-test** — change the `backend/**` row to only `backend`; `test_backend_runs_backend_and_docker_not_web` must fail; revert.

- [ ] **Step 6: Commit** — `ci(changes): map a pull request's changed paths to CI areas (#510)`

### Task 2: Wire the `changes` job into `ci.yml`

**Files:**
- Modify: `.github/workflows/ci.yml` (new job `changes`; split `web` into `web` and `web-e2e`; `needs`/`if` on `python`, `swatch-text-metrics`, `web`, `web-e2e`, `docker-build`, `scripts`, `usb-bridge`)
- Test: `scripts/test_ci_workflow_areas.py`

**Interfaces:**
- Consumes: the CLI of Task 1.
- Produces: job `changes` with `outputs: {backend, web, docker, scripts, usb_bridge}` (strings `"true"`/`"false"`).

Job `changes`: `runs-on: ubuntu-24.04`, `timeout-minutes: 5`, checkout with `fetch-depth: 0` and `persist-credentials: false`, one step running the CLI with `--event ${{ github.event_name }} --base-ref ${{ github.base_ref }} --head-ref ${{ github.head_ref }} --base ${{ github.event.pull_request.base.sha }} --head ${{ github.event.pull_request.head.sha }}`. Pass the `${{ }}` values through `env:` and quote them in `run:` (no expression in the script body).

Area job condition, fail-open (example for `python`; `<area>` per the table):

```yaml
needs: changes
if: ${{ !cancelled() && (needs.changes.result != 'success' || needs.changes.outputs.backend == 'true') }}
```

| Job | Output that runs it |
|---|---|
| `python`, `swatch-text-metrics` | `backend` |
| `web` (name "Web — typecheck, lint, test, build": install, typecheck, lint, unit tests with coverage, build-script tests, build, built-output checks) | `web` |
| `web-e2e` (name "Web — API types and end-to-end": install, backend install, "API types are up to date", build, browser install, `pnpm e2e`, `pnpm e2e:harness`, Playwright report on failure) | `backend` **or** `web` |
| `docker-build` | `docker` |
| `scripts` | `scripts` |
| `usb-bridge` | `usb_bridge` |
| `brand-guard`, `privacy-scan`, `reuse` | unchanged: no `needs`, always run |

- [ ] **Step 1: Write the failing tests** (`unittest` + PyYAML, reading `.github/workflows/ci.yml`)
  - `test_changes_job_checks_out_full_history` — `fetch-depth` is `0`.
  - `test_each_area_job_needs_changes_and_runs_on_its_output` — for every row of the table: `needs` contains `changes` and the `if` string contains `needs.changes.outputs.<output> == 'true'` (for `web-e2e` both `backend` and `web`).
  - `test_split_web_jobs_keep_every_former_step` — the union of step names of `web` and `web-e2e` contains every step name the old `web` job had (list them in the test as a literal set); `API types are up to date` and `End-to-end tests` are in `web-e2e`, `Unit tests (coverage threshold 70)` is in `web`.
  - `test_each_area_job_fails_open` — every area job's `if` contains `needs.changes.result != 'success'` and `!cancelled()`.
  - `test_always_jobs_do_not_depend_on_changes` — `brand-guard`, `privacy-scan`, `reuse` have no `needs: changes`.
  - `test_no_expression_inside_run_scripts_of_changes` — the `run:` text of `changes` contains no `${{`.
- [ ] **Step 2: Run and see them fail** — `python3 -m unittest scripts/test_ci_workflow_areas.py -v` → FAIL (no `changes` job).
- [ ] **Step 3: Edit `ci.yml`** as specified; keep a comment above `changes` naming #510 and the fail-open reason.
- [ ] **Step 4: Run tests and lint** — `python3 -m unittest discover -s scripts -p "test_ci_*.py" -v && ruff check scripts/` → OK.
- [ ] **Step 5: Counter-test** — remove `needs.changes.result != 'success' ||` from `web`; `test_each_area_job_fails_open` must fail; revert.
- [ ] **Step 6: Commit** — `ci: run only the jobs for the areas a pull request touches (#510)`

### Task 3: Codecov carry-forward and local selective tests

**Files:**
- Modify: `codecov.yml` (flag `backend` with `carryforward: true`)
- Modify: `backend/pyproject.toml` (dev extra `pytest-testmon>=2.1`, with a one-line comment: purpose and licence MIT)
- Modify: `.gitignore` (`.testmondata*`)
- Modify: `CONTRIBUTING.md` (section "Running only the tests your change touches" next to the existing `pytest` commands at lines 97–100; and a paragraph "Which CI jobs run" with the area table of Task 2 and the run-all cases)
- Test: `scripts/test_ci_workflow_areas.py` (extend)

- [ ] **Step 1: Failing test** `test_backend_coverage_is_carried_forward` — `codecov.yml` → `flag_management.individual_flags` (or `flags.backend`) has `carryforward: true` for `backend`; the `flags: backend` upload in `ci.yml` stays.
- [ ] **Step 2: Run it** → FAIL.
- [ ] **Step 3: Edit the four files.** CONTRIBUTING text: first run `pytest --testmon` once to build the map, afterwards `pytest --testmon` runs only tests touched by changed code; the full suite and coverage stay CI's job; delete `.testmondata` after switching branches with many changes.
- [ ] **Step 4: Verify** — test passes; locally in `backend/`: `pip install -e '.[dev]'` then `pytest --testmon tests/unit -q -x` on a small subset only (no full suite) → runs; a second call with no change reports the tests as deselected.
- [ ] **Step 5: Commit** — `ci(codecov): carry backend coverage forward; docs: local selective test runs (#510)`

### Task 4: Outcome check in CI (no code)

Verify the acceptance of #510 on real pull requests against `milestone/1.9.0` after Tasks 1–3 are merged there. Close each probe PR unmerged and delete its branch.

- [ ] **Step 1: Docs-only probe PR** (one changed line in `docs/`): `python`, `swatch-text-metrics`, `web`, `web-e2e`, `docker-build`, `scripts`, `usb-bridge` → **skipped**; `brand-guard`, `privacy-scan`, `reuse`, `changes` → success.
- [ ] **Step 2: Frontend-only probe PR** (a comment in a `frontend/src/` file): `web`, `web-e2e`, `docker-build` run; `python`, `swatch-text-metrics` skipped.
- [ ] **Step 3: Backend-only probe PR** (a comment in a `backend/app/` file): `python`, `swatch-text-metrics`, `web-e2e`, `docker-build` run; `web`, `scripts`, `usb-bridge` skipped; Codecov reports project coverage (not missing).
- [ ] **Step 4: The P0 PR itself** (touches `.github/workflows/`) ran every job — check its run.
- [ ] **Step 5:** Record the four runs (job → state, links) in a comment on #510 and tick its acceptance boxes; the push to `milestone/1.9.0` after the merge ran every job.
