<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# P1 — Release and image hygiene (#514, #516) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every delivered issue learns its release (comment with the published release URL, label `status:released`); the image vendor label reads `strausmann` and Docker Hub's Specifications tab shows what the image already carries; the QL 62 mm measurements live in `print-feasibility.md`.

**Architecture:** A stdlib-only script `scripts/release_comments.py` decides which issues a release delivered and posts the comments; a new job `comment-release` in `release.yml` runs it after `publish-release` succeeded. `.releaserc.json` keeps commenting off, with the non-deprecated `…CommentCondition: false`. The Docker Hub question is answered by a time-boxed spike first; the build change depends on its result.

**Tech Stack:** GitHub Actions, GitHub REST API, Python 3.12 stdlib + `unittest`, docker/build-push-action (provenance `mode=max`), `docker buildx imagetools`.

**Spec:** `docs/superpowers/specs/2026-12-09-milestone-1.9.0-design.md` (package P1, decision D20, ADR row "Release comments after publishing, `successComment: false` kept") and the issues #514 and #516.

## Global Constraints

- Public repository: English prose, no real hostnames, addresses or personal data.
- Every action pinned by commit SHA; this plan adds **no** new action (the new job reuses `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1`).
- Scripts under `scripts/` are stdlib-only (workflow tests may use PyYAML); `ruff check scripts/` and `ruff format --check scripts/` stay clean; the new module goes into `known-first-party` in `scripts/ruff.toml`.
- Values reach scripts through `env:`, never `${{ }}` inside `run:`; untrusted text (issue titles, comment bodies) is never printed unprefixed and never reaches a shell.
- SPDX header on every new file; Conventional Commits, author `projects@strausmann.ch`, no Claude trailers; target branch `milestone/1.9.0`; branch from `origin/milestone/1.9.0`.
- Full test suite only in CI; locally ruff, the changed test files and counter-tests. `ruff` is not on the VM's `PATH`: install the CI pin in a venv first (`python3 -m venv $TMPDIR/v && $TMPDIR/v/bin/pip install ruff==0.17.6`, as `ci.yml:249-252`); PyYAML for the workflow tests likewise (`pyyaml==6.0.3`).
- Maintainer decisions of 10.12.2026 (binding, do not reopen): the comment job is a **separate job** `comment-release` (`needs: publish-release`, `issues: write`), a deviation from the wording of D20 and #514 that the ADR records; a milestone release delivers the **union** of the milestone's closed issues and the issues closed by the release range's non-milestone PRs.
- ADRs are written by the owner (`docs/decisions/README.md`), English, about 60 lines; the executor drafts, never commits one.
- Comment format, byte for byte as `@semantic-release/github` 12.0.10 (`lib/get-success-comment.js`): `:tada: This issue has been resolved in version X.Y.Z :tada:` (PR: `This PR is included in version X.Y.Z`), blank line, `The release is available on [GitHub release](<published release URL>)`, blank line, `Your **[semantic-release](https://github.com/semantic-release/semantic-release)** bot :package::rocket:`.
- Vendor label value: exactly `strausmann`.

## Review Focus

1. **Rerun after a partial failure** (the job died after 12 of 32 issues, or after the comment but before the label): a rerun posts no second comment on any issue, still adds the missing label, and finishes the rest. Tasks 2 and 3.
2. **The release stays a draft** (image or SBOM job failed): no comment, no label, nothing on any issue. Enforced twice: the job `needs: publish-release` (default `success()`), and the script refuses a draft. Tasks 3 and 4.
3. **A release delivers nothing** (a `fix` PR without a linked issue; a milestone with only "not planned" issues): exit 0, one `::notice::`, no API write. Also: a missing previous tag or an absurd target count (more than 200) fails instead of commenting on the whole history. Task 3.
4. **Closed but not delivered:** issues of the milestone closed as `not_planned` or `duplicate`, or labelled `status:wontfix` / `status:duplicate`, get **no** comment and no label (the comment says "has been resolved", which would be false); pull requests of a milestone release get none either. Issues closed by a direct `fix` PR in the same range **do** count (union rule). Task 2.
5. **A failing comment must not read as an unpublished release:** `release-unfinished` fires on `needs.publish-release.result != 'success'`; a comment step inside `publish-release` would make it report "not published" for a published release. Hence the separate job. Also: the label missing in a fork or repository (skip with a warning, never auto-create: `labels-sync.yml` runs with `delete-other-labels: true`), and rate limits (writes at most one per second, bounded retry on 403/429). Tasks 1, 3 and 4.

---

### Task 1: Release config and label inventory (#514)

**Files:**
- Modify: `.releaserc.json` — in the `@semantic-release/github` options replace `"successComment": false, "failComment": false` by `"successCommentCondition": false, "failCommentCondition": false`; remove `"releasedLabels"` (it only acts inside the success comment step, which stays off, so keeping it suggests labels that are never set). Keep `draftRelease` and `labels`.
- Modify: `.github/labels.yml` — add `status:released` (colour `0e8a16`, description `Shipped in a published release`) after `status:implemented`. The label exists in the repository but **not** in this file, and `labels-sync.yml` runs with `delete-other-labels: true`: the next sync would delete it.
- Modify: `.github/workflows/release.yml:74-76` — the comment on the `release` job's `issues: write` / `pull-requests: write` still says "post comments on closed issues"; after this task semantic-release comments nowhere, so reword it (the release guard still needs `issues: write` to open the blocking issue).
- Test: `scripts/test_release_workflow.py` (extend)

Cited behaviour (`@semantic-release/github` 12.0.10, pinned in `.github/release-tools/package-lock.json`; README "successCommentCondition", `lib/success.js` lines 60-70 and 262-275, read from the published package): `successComment === false` skips commenting **and logs** `DEPRECATION: 'false' for 'successComment' is deprecated … Use 'successCommentCondition' instead.`; `successCommentCondition === false` skips commenting without the warning ("do not create any comments at all: set to `false`"). The same holds for `failComment`/`failTitle` versus `failCommentCondition` (skips opening the failure issue).

**Interfaces:**
- Produces: the label name `status:released` in `labels.yml` (Task 3 uses it); config without deprecated keys.

- [ ] **Step 1: Write the failing tests** in the existing release-workflow test class (they read `.releaserc.json` and `.github/labels.yml` with `json`/`yaml`):
  - `test_github_plugin_comments_are_off_without_deprecated_false`: options of the `@semantic-release/github` entry contain `successCommentCondition is False` and `failCommentCondition is False`, and contain none of `successComment`, `failComment`, `failTitle`, `releasedLabels`; `draftRelease is True`.
  - `test_status_released_label_is_managed`: `labels.yml` names include `status:released` and `status:implemented`.
  - (The test that every label the comment script sets is managed lives in Task 2, in `scripts/test_release_comments.py`, because it imports the module.)
- [ ] **Step 2: Run** `python3 -m unittest scripts/test_release_workflow.py -k comments_are_off -k label_is_managed` → both FAIL.
- [ ] **Step 3: Edit** the two files as listed.
- [ ] **Step 4: Run** the same command → PASS. `scripts/release_dry_run.sh --all` is **not** evidence here: it drops `@semantic-release/github` before the run (`scripts/release_dry_run.sh:88-107`). Instead, after `npm ci --ignore-scripts` in `.github/release-tools`, run the plugin's own option validators against the new options through its public entry (the package exports only `./index.js`, so a deep import fails with `ERR_PACKAGE_PATH_NOT_EXPORTED`): `node -e "import('@semantic-release/github').then(m => m.verifyConditions(OPTIONS, {env: {}, options: {repositoryUrl: 'git@github.com:strausmann/labelyard.git'}, logger: {log(){}, error(){}, warn(){}}}))"` with `OPTIONS` the plugin's options object from `.releaserc.json`. Expected: the **sole** error is `ENOGHTOKEN` (no token in the stub environment; no network call happens before it). A bad option such as `assets: 5` adds `EINVALIDASSETS`, so the check discriminates. It proves the options are **accepted**, not that the deprecation warning is gone (the old `successComment: false` passes the validators too, `lib/verify.js:40-44`); that comes only from the first real release log.
- [ ] **Step 5: Counter-test**, reverted after: put `"successComment": false` back → the first test is red; delete the `status:released` block → the second is red.
- [ ] **Step 6: Commit** — `ci(release): replace deprecated false comment options and manage the status:released label (#514)`, stage the three paths explicitly.

The "deprecation warnings are gone from the release log" acceptance box can only be ticked from the first real release log: a dry run skips the `success` step. State this in the PR.

### Task 2: `scripts/release_comments.py` — what a release delivered (pure logic)

**Files:**
- Create: `scripts/release_comments.py`
- Modify: `scripts/ruff.toml` (`known-first-party` += `"release_comments"`)
- Test: `scripts/test_release_comments.py`

**Interfaces:**
- Consumes (from `scripts/release_impact.py`, same directory): `milestone_merges(rev_range, cwd=None) -> list[str]`, `milestone_matches(title, version) -> bool`, `git(*args, cwd=None) -> str`, `api_url`, `_all_pages`, `VERSION_RE`.
- Produces (constants and pure functions; no network, no git):
  - `RELEASED_LABEL = "status:released"`, `IMPLEMENTED_LABEL = "status:implemented"`, `NOT_DELIVERED_LABELS = frozenset({"status:wontfix", "status:duplicate"})`, `MAX_TARGETS = 200`.
  - `first_line(kind: Literal["issue", "pr"], version: str) -> str` — the first comment line.
  - `comment_body(kind, version: str, release_url: str) -> str` — the full text of the format above.
  - `already_commented(comments: list[dict], kind, version: str) -> bool` — true when **any** comment (any author, so the hand-posted 1.8.0 comments count; per version string: a patch milestone `x.y.x` merged a second time would be commented again with the next number, which does not happen today and is noted in the ADR) has the first line `first_line(kind, version)`.
  - `is_delivered(issue: dict) -> bool` — false for a pull request row, for `state_reason` in `{"not_planned", "duplicate"}`, or when a label of `NOT_DELIVERED_LABELS` is set; true otherwise (a `null` reason on an old closed issue counts as delivered).
  - `closing_references(text: str) -> set[int]` — numbers after GitHub's closing keywords (`close[sd]?`, `fix(e[sd])?`, `resolve[sd]?`, optional colon, `#N`); **not** `owner/repo#N`, not a bare `#N`.
  - `pull_numbers(subjects: list[str]) -> list[int]` — `N` from `… (#N)` squash subjects and `Merge pull request #N from …`, sorted, unique.
  - `release_targets(milestone_issues: set[int], closed_by_direct: set[int], pulls: list[int], has_milestone_merge: bool) -> list[tuple[Literal["issue", "pr"], int]]` — the union rule above, issues first, sorted; PRs only when `has_milestone_merge` is false.
  - `label_path(name: str) -> str` — `urllib.parse.quote(name, safe="")` (`status%3Areleased`); API paths for labels use it and the tests key their fake on that form.

Rules, fixed here so Task 3 only wires them. A release range always delivers the **issues named by `closing_references`** over the commit messages and PR bodies of its **non-milestone** commits (the first-parent commits that are not the milestone merge and not the generated `chore(release): X.Y.Z` commit, whose body is the release notes), each only if it is an issue, closed and `is_delivered`. In addition:
- a range whose first-parent line contains a milestone merge (`milestone_merges`) delivers the **closed issues of that milestone** that pass `is_delivered` (union with the above, deduplicated), and **no pull requests**;
- a range without a milestone merge also delivers the **pull requests** found by `pull_numbers` over the range.
So a nightly window holding the milestone merge and a direct `fix: … (#N)` with `Closes #M` comments on the milestone's issues and on #M. Maintainer decision 10.12.2026.

- [ ] **Step 1: Write the failing tests** (`unittest`, no network):
  - `test_issue_comment_is_the_semantic_release_text`: `comment_body("issue", "1.9.0", "https://example.invalid/r")` equals the three-paragraph text of Global Constraints with `has been resolved`, joined by one blank line, no trailing newline.
  - `test_pr_comment_says_included`: first line equals `:tada: This PR is included in version 1.9.0 :tada:`.
  - `test_already_commented_sees_a_hand_posted_comment`: a comment by any user whose first line matches → true; a comment for `1.8.0` when asked about `1.9.0` → false; the same text in the **second** line only → false.
  - `test_not_planned_duplicate_and_wontfix_are_not_delivered`: `state_reason` `not_planned`, `duplicate`, label `status:wontfix`, label `status:duplicate` → false each; `completed` and `None` → true; a row with a `pull_request` key → false.
  - `test_closing_references_reads_keywords_only`: `"Closes #12, fixes: #7 and resolved #3"` → `{12, 7, 3}`; `"see #9"`, `"Closes strausmann/other#5"`, `"disclose #4"` → empty.
  - `test_union_of_milestone_issues_and_direct_fix_closures`: `release_targets(milestone_issues={1, 2}, closed_by_direct={2, 9}, pulls=[101], has_milestone_merge=True)` → `[("issue", 1), ("issue", 2), ("issue", 9)]`, no `pr` entry; with `has_milestone_merge=False` and `milestone_issues=set()` → `[("issue", 2), ("issue", 9), ("pr", 101)]`.
  - `test_release_commit_is_not_scanned_for_closing_keywords`: a `chore(release): 1.9.0` commit whose body says `Closes #77` adds nothing to `closed_by_direct`.
  - `test_pull_numbers_from_squash_and_merge_subjects`: `["fix(x): y (#101)", "Merge pull request #7 from a/milestone/1.9.0", "chore: z"]` → `[7, 101]`.
  - `test_every_label_the_release_comment_script_sets_is_managed` (Task 1's third test, now it can import).
- [ ] **Step 2: Run** `python3 -m unittest scripts/test_release_comments.py` → FAIL (module missing).
- [ ] **Step 3: Implement** the names above in `scripts/release_comments.py`. Pattern for the import and `sys.path` like `scripts/test_brand_guard.py:19-21`. The keyword regex is anchored with a word boundary on the left (`\b`) so `disclose` does not match.
- [ ] **Step 4: Run** the test file → PASS; `ruff check scripts/ && ruff format --check scripts/`.
- [ ] **Step 5: Counter-tests**, reverted after: return only milestone issues from `release_targets` → the union test is red; drop the `state_reason` check from `is_delivered` → the not-planned test is red; compare any-line instead of first line in `already_commented` → the second-line case is red; remove `\b` → the `disclose` case is red.
- [ ] **Step 6: Commit** — `ci(release): decide which issues a release delivered (#514)`.

### Task 3: `release_comments.py` — API, apply, CLI (mutations: happy, error, network)

**Files:**
- Modify: `scripts/release_comments.py`
- Test: `scripts/test_release_comments.py` (extend)

**Interfaces:**
- Consumes: Task 2; `release_impact._request(method, url, body=None)` (reads `GITHUB_TOKEN`/`GH_TOKEN`).
- Produces:
  - `class Api` with `get(path: str, **query) -> Any`, `get_all(path: str, **query) -> list[Any]` (a thin adapter over `release_impact._all_pages`, which wants `get(full_url)`), `post(path: str, body: dict) -> Any`, `delete(path: str) -> bool` (False on 404). Writes are spaced by at least `WRITE_GAP_SECONDS = 1.0` through an injectable `sleep`; a 403 with `Retry-After` or a 429 is retried at most 3 times after waiting the header value (capped at 60 s); any other error raises. The constructor takes `repo: str` and optional `request`/`sleep` callables, so tests inject fakes.
  - `release_url(api: Api, version: str) -> str | None` — `html_url` of `releases/tags/v<version>`. That endpoint lists **published** releases only: a draft answers **404** (GitHub docs, "Get a release by tag name"; checked: `GET releases/tags/v99.0.0` → 404). A 404 therefore means "not published" and returns `None`; a payload with `draft: true` is a second guard, also `None`. Any other error raises.
  - `previous_tag(version: str, cwd: Path | None = None) -> str` — `git describe --tags --abbrev=0 v<version>^`; raises `SystemExit` with an `::error::` line if there is none.
  - `delivered(api: Api, version: str, rev_range: str, cwd: Path | None = None) -> list[tuple[Literal["issue","pr"], int]]` — Task 2's rules over the real sources: milestone by title (`milestone_matches(title, version)` against the merged titles; looked up with `milestones?state=all`, because the milestone of a finished release is already closed, as in `milestone_issues`, `release_impact.py:743-760`; one that cannot be found raises) → `get_all("issues", milestone=<n>, state="closed")`; plus, always, the commit messages and `GET pulls/<n>` bodies of the non-milestone commits of the range for `closing_references`; each number from `closing_references` is fetched (`GET issues/<n>`) to learn kind (issue or PR), state, `state_reason` and labels before `is_delivered` decides; the result goes through `release_targets`. Sorted, unique; more than `MAX_TARGETS` raises.
  - `apply(api: Api, version: str, url: str, targets, *, dry_run: bool) -> Result` — per target in this order: (1) list comments, post one if `already_commented` is false; (2) `RELEASED_LABEL` is added and, for kinds `issue`, `IMPLEMENTED_LABEL` removed (404 ignored), only when the label exists (`GET labels/status:released`, checked once; a 404 logs `::warning::` and skips all label calls, never creates the label). An error on one target is recorded and the loop continues. `Result` has `commented`, `skipped`, `labelled`, `errors` (lists of numbers or `(number, reason)`). `dry_run` performs reads only.
  - CLI `main(argv)`: `python3 scripts/release_comments.py --repo OWNER/NAME --version X.Y.Z [--dry-run]`. Validates the version against `VERSION_RE` and a version containing `-` (pre-release) exits 0 with a notice before any call; validates `--repo` against `^[\w.-]+/[\w.-]+$`. Exit 0 when nothing is delivered (one `::notice::`), when the release is a draft (`::notice::`, no write), or all succeeded; exit 1 with one `::error::` line listing the failed numbers if any target failed. Prints `release_comments: <verb> #<n>` lines only (fixed prefix, numbers, no titles). Writes a table to `$GITHUB_STEP_SUMMARY` when set.

- [ ] **Step 1: Write the failing tests** with a `FakeApi` that records calls and serves canned issues, comments, milestones and a canned `git log` (a temporary git repo with `user.name`, `user.email`, `commit.gpgsign=false` as in `scripts/test_release_impact.py:524-526`, containing `Merge pull request #5 from o/milestone/1.9.0` and tags `v1.8.0`, `v1.9.0`):
  - `test_each_delivered_issue_gets_one_comment_and_the_label`: three closed milestone issues → three POSTs to `issues/<n>/comments` with the exact body and the release URL, three label adds, three `status:implemented` deletes.
  - `test_rerun_after_partial_failure_posts_no_second_comment`: first run: the comment POST of #2 raises `URLError`; result `errors == [(2, …)]`, exit code 1, #1 and #3 done. Second run on the same fake state (comments now present for #1 and #3): only #2 is commented; no POST for #1 or #3; **labels** of #1 and #3 are not re-added a second time as new calls that fail — a present label is not an error. A third case: the comment of #4 exists but its label call failed before → the rerun adds the label without a new comment.
  - `test_draft_release_writes_nothing`: the fake answers `releases/tags/v1.9.0` with **404** (the real draft behaviour) → exit 0 with a `::notice::`, `post` and `delete` never called; a second case: 200 with `draft: true` → the same.
  - `test_milestone_merge_and_a_direct_fix_in_one_range`: temporary git repo whose range holds the merge `Merge pull request #5 from o/milestone/1.9.0` (milestone 1.9.0 with closed issues 1 and 2) and a direct commit `fix: x (#101)` whose PR body says `Closes #9` (issue 9 closed, no milestone) → comments on 1, 2 and 9, none on PR 101.
  - `test_milestone_lookup_finds_a_closed_milestone`: the fake serves the milestone only under `state=all`.
  - `test_zero_delivered_is_a_notice_not_a_failure`: no targets → exit 0, no write calls.
  - `test_not_planned_issue_of_the_milestone_is_left_alone`: one `completed`, one `not_planned`, one `duplicate` → one comment.
  - `test_patch_release_without_milestone_merge_comments_prs_and_their_issues`: range of one squash commit `fix: x (#101)` whose PR body says `Closes #90`; `#90` closed → comments on PR 101 (text "This PR is included") and issue 90 ("has been resolved").
  - `test_pre_release_version_is_skipped_before_any_call`.
  - `test_missing_previous_tag_fails_instead_of_walking_all_history` and `test_more_than_max_targets_is_refused`.
  - `test_missing_label_is_skipped_with_a_warning_and_never_created`: `GET labels/status:released` → 404 → comments posted, no `POST …/labels`.
  - `test_secondary_rate_limit_waits_and_retries`: first write answers 403 with `Retry-After: 2` → the injected `sleep` got 2, the retry succeeds; the fourth consecutive 403 raises. `test_writes_are_spaced_one_second`: two writes → `sleep` received at least `WRITE_GAP_SECONDS` between them.
  - `test_dry_run_reads_only`: the full 1.8.0-like scenario with `dry_run=True` → zero POST/DELETE.
  - `test_output_never_contains_an_issue_title`: titles in the fake data contain `::error::injected`; captured stdout does not contain them.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the interfaces. Reuse `release_impact._all_pages` where its `get(url)` shape fits `Api.get_all`; one line on why `Api` is its own class: retry and write spacing, which `_request` lacks.
- [ ] **Step 4: Run** `python3 -m unittest scripts/test_release_comments.py -v` → PASS; ruff clean.
- [ ] **Step 5: Counter-tests**, reverted after: post the comment **before** the `already_commented` check → the rerun test is red (second comment); skip the draft check in `release_url` → the draft test is red; remove the `MAX_TARGETS` check → red; let a label 404 fall through to `POST labels` → red.
- [ ] **Step 6: Rehearsal against the real repository, read only** (the controller or the executor with a read token in `GH_TOKEN`; the value is never printed). Checked ranges: `v1.7.1..v1.8.0` holds the merge of milestone `1.8.0`; `v1.7.0..v1.7.1` holds the merge of patch milestone `1.7.x`; `v1.6.1` and `v1.6.2` have no milestone merge.
  - `--version 1.8.0 --dry-run`: the targets are the issues of milestone 1.8.0 (about 32 issue rows among 52 closed rows; the rest are PR rows that `is_delivered` drops), every one reported as already commented, zero planned comments, exit 0. Only this one is expected to show "already commented". Compare with `gh issue list --milestone 1.8.0 --state closed`.
  - `--version 1.7.1 --dry-run` (patch-milestone path, title `1.7.x`) and `--version 1.6.2 --dry-run` (no milestone merge: PRs plus closed issues): planned comments are expected, nothing is written. Note the targets in the PR.
- [ ] **Step 7: Commit in two steps** (two commits inside this task, so each is a smaller review unit): first `Api`, `release_url`, `previous_tag` with their tests — `ci(release): talk to the GitHub API with retry and write spacing (#514)`; then `delivered`, `apply`, the CLI and the rehearsal — `ci(release): post release comments and labels idempotently (#514)`.

### Task 4: Job `comment-release`, wiring tests, CONTRIBUTING

**Files:**
- Modify: `.github/workflows/release.yml` — new job after `publish-release`; update the header comment (one paragraph: comments run after publishing, why a separate job).
- Modify: `CONTRIBUTING.md` — in "Releases": after publishing, every delivered issue gets the comment and `status:released`; which issues count (milestone releases: the closed milestone issues except not-planned/duplicate/wontfix, plus the issues closed by direct fix PRs in the same release range; other releases: released PRs and the issues they close); how to finish a failed run (`gh run rerun <id> --failed`). Recovery caveat: the job checks the script out **at the release tag**, so a rerun runs the script as it was at the tag; after a fix on `main` use the manual path instead: `GH_TOKEN=<token with issues write> python3 scripts/release_comments.py --repo strausmann/labelyard --version X.Y.Z` from a checkout of `main` (export the token into the shell environment for that one run: never put it in a file, a command line or the shell history; `--dry-run` first; the script finds the previous tag itself and is idempotent). Document both. In the `status:implemented` paragraph add: the release replaces it with `status:released`.
- Test: `scripts/test_release_workflow.py` (extend)

**Interfaces:**
- Consumes: `release.outputs.new-release-version`; the script CLI of Task 3.
- Produces: job id `comment-release`.

Job contract: `name: Comment on delivered issues`, `needs: [release, publish-release]`, `if: needs.release.outputs.new-release-published == 'true' && !inputs.dry_run` (no status function: the implicit `success()` requires `publish-release` to have succeeded), `runs-on: ubuntu-24.04`, `timeout-minutes: 15`, `permissions: {contents: read, issues: write, pull-requests: read}` (the read scope removes any doubt about `GET pulls/<n>` with this token); steps: checkout at `ref: v${{ needs.release.outputs.new-release-version }}`, `fetch-depth: 0`, `persist-credentials: false`, sparse-checkout of exactly `scripts/release_comments.py` and `scripts/release_impact.py` (like `release-sbom`); then one step with `env: VERSION, GH_REPO: ${{ github.repository }}, GH_TOKEN: ${{ github.token }}` that validates the version with the same `semver` regex as the neighbouring jobs, strips a leading `v`, and runs `python3 scripts/release_comments.py --repo "$GH_REPO" --version "$VERSION"`. `publish-release` keeps `contents: write` only and gains nothing. `release-unfinished` is not changed and does not list the new job in `needs`.

- [ ] **Step 1: Write the failing tests** (PyYAML over `release.yml`, pattern of the existing workflow tests):
  - `test_comment_job_runs_only_after_a_successful_publish`: `needs` contains `publish-release`; its `if` contains no `always()`/`failure()`/`cancelled()`; contains `!inputs.dry_run`. Evaluate the `if` with the file's existing evaluator (`JobConditionTest`, `test_evaluator_applies_implicit_success`) instead of only string checks: `publish-release` failed → job skipped; skipped → skipped; success → runs; dry run → skipped.
  - `test_comment_job_has_minimal_permissions`: permissions equal `{contents: read, issues: write, pull-requests: read}`; `publish-release` permissions still equal `{contents: write}`.
  - `test_comment_job_pins_actions_by_sha_and_adds_no_new_action`: every `uses:` in the job is `actions/checkout@<40 hex>`.
  - `test_comment_job_passes_values_through_env`: no `${{` inside any `run:` of the job.
  - `test_comment_job_failure_does_not_trigger_the_unpublished_report`: `release-unfinished.needs` does not contain `comment-release`.
  - `test_comment_step_refuses_a_malformed_version`: run the real shell of the step (stand-in `python3` on `PATH` that records its arguments, as the file's `gh` stand-in does) with `VERSION='1.2.3; echo x'` → non-zero, the stand-in never called; with `v1.9.0` → called with `--version 1.9.0`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Add the job, edit CONTRIBUTING and the header comment.**
- [ ] **Step 4: Run** the new tests and the whole file → PASS; `python3 -c "import yaml; yaml.safe_load(open('.github/workflows/release.yml'))"`; `ruff check scripts/`.
- [ ] **Step 5: Counter-tests**, reverted after: add `always()` to the job's `if` → the first test is red; give the job `contents: write` → red; move the step's version into `${{ }}` inside `run:` → red.
- [ ] **Step 6: Commit** — `ci(release): comment on delivered issues after the release is published (#514)`.

### Task 5: ADR draft for the owner (#514)

**Files:** none committed. The draft goes into a comment on #514 and the PR description; the owner commits it as the next free `docs/decisions/00NN-…md` with the next free `D<n>` label, adds the index row to `docs/decisions/README.md` and the register row, and sets the PR label `status:decision-needed` until then (`docs/decisions/README.md`, `CONTRIBUTING.md` section on decisions).

- [ ] **Step 1: Draft** with the template of `docs/decisions/_template.md` (English, about 60 lines): title "Release comments are posted after the release is published, not by semantic-release". Content:
  - **Decision:** (1) A separate job `comment-release` of `release.yml` comments each delivered issue once, after `publish-release` succeeded, in the semantic-release success-comment format, with the published release URL; sets `status:released`, removes `status:implemented`. (2) `.releaserc.json` keeps commenting off with `successCommentCondition: false` and `failCommentCondition: false`. (3) A milestone release delivers the closed issues of its milestone except those closed as not planned or duplicate; any other release delivers the released PRs and the issues they close. (4) A milestone release delivers the union of the milestone's closed issues and the issues closed by the other, non-milestone PRs in the same range (maintainer, 10.12.2026). (5) The job is idempotent (first-line match, per version string) and never runs for a draft. (6) **Deviation from the wording of D20 / #514** ("last step of `publish-release`"): the maintainer decided on 10.12.2026 for a separate job, so that `release-unfinished` (which fires on `publish-release.result != 'success'`) never reports a published release as unfinished, a failed comment job reruns on its own, and `publish-release` keeps `contents: write` only.
  - **Context:** the success step runs while the release is a draft (its URL dies on publishing) and issues are closed by the milestone merge, which semantic-release does not read as a closing keyword of a released PR.
  - **Rejected alternatives:** `successComment` on (draft URL, most issues missed); a last step inside `publish-release` (its failure would make `release-unfinished` report a published release as unpublished, and the job would need `issues: write`); a post-release manual script (the 1.8.0 manual run).
  - **Enforced by:** `scripts/test_release_workflow.py::test_comment_job_runs_only_after_a_successful_publish`, `::test_github_plugin_comments_are_off_without_deprecated_false`.
  - **Consequences:** a failed comment run never blocks or un-publishes a release and is rerun alone; the script runs from the release tag, so a fix after the tag needs the manual path in CONTRIBUTING; a patch milestone `x.y.x` merged twice would be commented again with the next number (not done today).
  - **Header fields to list for the owner:** `Applies to` `.github/workflows/release.yml`, `.releaserc.json`, `scripts/release_comments.py`; `Decision labels` the next free `D<n>` (the register row cites D20's text); `Related` ADR 0057 (milestone branches) and the ADR of the draft-first release flow; `Supersedes` none.
  - **Revisit when:** semantic-release can run its success step after the draft is published, or the repository stops using draft-first releases.
  - **References:** #514 and this plan.
- [ ] **Step 2: Post the draft** as a comment on #514; report in the task result that the owner must commit it before the milestone closes (milestone-end ADR check).

### Task 6: Vendor label `strausmann` (#516)

**Files:**
- Modify: `backend/Dockerfile:155` — `org.opencontainers.image.vendor="strausmann"`.
- Test: `backend/tests/unit/test_release_workflows.py` (extend, next to `test_oci_title_matches_dockerfile`)

`docker/metadata-action` generates no vendor label and the workflow's `labels:` and `annotations:` blocks list none, so the Dockerfile is the only source; the test pins that.

- [ ] **Step 1: Write the failing test** `test_vendor_label_is_strausmann_and_not_overridden`: the Dockerfile label equals exactly `strausmann`; no `image.vendor` line in the `labels:` block of the build `meta` step or the `annotations:` block of the merge `meta` step, or if present equal to `strausmann`; the string `Brother` does not occur in the Dockerfile's LABEL instruction.
- [ ] **Step 2: Run** `pytest backend/tests/unit/test_release_workflows.py -q --no-cov -k vendor` → FAIL.
- [ ] **Step 3: Edit** the Dockerfile.
- [ ] **Step 4: Run** → PASS; `ruff check` on the test file.
- [ ] **Step 5: Counter-test:** restore the old value → red.
- [ ] **Step 6: Commit** — `fix(image): set the vendor label to strausmann (#516)`. The "not affiliated" sentence stays in README and `docs/policies/trademarks.md`; only the label changes.

### Task 7: Spike — what Docker Hub's Specifications tab reads (#516), time box 60 minutes, no repository change

**One question:** which data does the Specifications tab read — the image config of the platform manifest, the SLSA provenance attestation (`configSource`), the index annotations, or Docker Scout's analysis of the image — and what must change so the fields show. **Answer two groups separately**; they can have different sources, so the outcome may be split: (1) the **image-config fields** — entrypoint, CMD, user, working directory, environment variables, ports — which the platform image config already carries (checked on 1.8.0: `User hub`, `ExposedPorts 8000/tcp`, `Env`, `Entrypoint`, `WorkingDir`); a Git-context build cannot change them, so if Hub shows "-" there, branches B and D of Task 8 will not fix them; (2) the **source fields** — Git commit, Dockerfile link, build parameters — which could depend on `configSource`.

**Known before the spike (maintainer, 10.12.2026):** Docker Scout image analysis is already enabled on `bstrausmann/labelyard` (Settings → "Docker Scout image analysis"), and the platform view of tag `1.8.0` (`linux/amd64`) shows a "Specifications" sub-tab next to "Image Layers". So branch C alone ("enable Scout") is ruled out for anything still showing "-"; Step 4 skips the enabling and records the fields of that sub-tab directly (controller asks the maintainer for a screenshot of it).

- [ ] **Step 1: Read** the Docker documentation on Docker Hub repository/tag pages and on Docker Scout image analysis, and the buildx/BuildKit documentation on provenance attestations (`configSource`, `vcs`); cite the pages in the result.
- [ ] **Step 2: Collect the facts of our image** (read only, no credentials). On an index `.Provenance` and `.Image` are maps keyed by platform and `imagetools inspect` has no `--platform` flag, so print the whole map and select the key: `docker buildx imagetools inspect docker.io/bstrausmann/labelyard:1.8.0 --format '{{json .Provenance}}' | jq '.["linux/amd64"].SLSA.buildDefinition.externalParameters'` (a path without the platform key prints `null`, which is not "no configSource"); `… --format '{{json .Image}}' | jq '.["linux/amd64"].config'` for the config fields. The issue records `configSource` as `{"path":"Dockerfile"}` with `vcs.revision` and `vcs.source` in `buildkit_metadata`.
- [ ] **Step 3: Pick a reference image** whose tag page shows every field (an image published by `docker/build-push-action` from a Git context with provenance; name it in the result) and diff its `externalParameters.configSource` and `buildkit_metadata` against ours.
- [ ] **Step 4: Probe Docker Scout first, then look** (controller, in a browser; the executor cannot). Cheapest branch first: enable Docker Scout / image analysis for the repository `bstrausmann/labelyard` in Docker Hub's repository settings (an account setting, so the controller asks the maintainer; note the state before and after) and re-open the tag. Then: `hub.docker.com/r/bstrausmann/labelyard`, tab Tags, open tag `1.8.0`, then the index and **one platform digest** separately; for each note which of the nine fields show a value, **config group and source group separately**; do the same for the reference image. Record the difference between index view and platform view and between before and after enabling Scout. Watch for the per-platform `unknown/unknown` attestation entries in the index (one per arch).
- [ ] **Step 5: Result** as a comment on #516: the finding for each of the two field groups, the evidence (commands and the field table), and the chosen branch of Task 8 for each group (a split outcome, for example C for the config fields and B for the source fields, is allowed). If the time box ends without a finding, post what was ruled out and ask the maintainer whether to enable Docker Scout on the repository (an account setting, not code).

### Task 8: Make the specifications show (#516) — depends on Task 7

**Files:**
- Modify (branch B): `.github/workflows/docker-publish.yml` (step `Build and push by digest`)
- Modify (branch D): `.github/workflows/docker-publish.yml` (`annotations:` of the merge job's `meta` step) and `backend/Dockerfile` if a label is involved
- Test: `backend/tests/unit/test_release_workflows.py` (extend)

Pick the branch the spike names for each field group and implement only those. Branches B and D can only change the source group; they cannot fix the image-config fields.

**Branch B — the tab reads the provenance `configSource`.** Build from the Git context so `configSource` carries `uri` and `digest.sha1`: `context: ${{ github.server_url }}/${{ github.repository }}.git#${{ steps.rev.outputs.sha }}` with `file: backend/Dockerfile` (the action's default Git context already pins the commit, `<server>/<repo>.git#<github.sha>`; the explicit `#<steps.rev.outputs.sha>` is needed only because for a tag release the built commit is the tag's, not the caller's `github.sha`). **Token trap** (docker/build-push-action v7.4.0, `src/context.ts:191-192`, `action.yml:110`): with the default `github-token: ${{ github.token }}` the action adds `--secret id=GIT_AUTH_TOKEN.<host>=<token>` whenever the context starts with the default Git context, i.e. for a dev push or a preview built at `github.sha` but not for a tag release; that is inconsistent, and the provenance then lists the secret **id** (never the value) in `request.secrets`. The repository is public, so set `github-token: ''` on the step: no token for any flavour. `.dockerignore` still applies. Everything the image copies must be committed content at that sha: before changing, list files the Dockerfile `COPY`s that are generated at checkout (none expected; check `frontend/` build inputs) and name them in the PR.
- [ ] **Step 1: Write the failing tests:** `test_build_uses_the_git_context_at_the_resolved_commit` (the step's `context` is `${{ github.server_url }}/${{ github.repository }}.git#${{ steps.rev.outputs.sha }}`, `file` is `backend/Dockerfile`, `provenance` is `mode=max`); `test_no_secret_reaches_build_args_or_provenance_inputs` (`github-token` is present and equals the empty string; no `secrets.` or `github.token` expression in the step's `build-args`, `secrets`, `context`; the build-arg names are exactly `VERSION`, `REVISION`, `BUILD_DATE`).
- [ ] **Step 2: Run** → FAIL. **Step 3: Edit** the step. **Step 4: Run** → PASS.
- [ ] **Step 5: Counter-tests:** put `context: .` back → first red; remove `github-token: ''` → second red; add `TOKEN=${{ secrets.GITHUB_TOKEN }}` to `build-args` → second red.
- [ ] **Step 6: Build parity (local, one image, small):** build the same commit once with `context: .` and once with `<repo-url>#<sha>`, `docker run --rm --entrypoint sh <image> -c 'find /opt/app /opt/venv -xdev -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum'` for both (the app lives under `/opt/app` and `/opt/venv`; `-print0`/`-0` survive file names with spaces), passing the same `--build-arg VERSION/REVISION/BUILD_DATE` to both builds; the two sums must be equal. A difference is a finding, not noise: some input is not committed.
- [ ] **Step 7: Outcome on a preview image** (after the merge into `milestone/1.9.0`; the controller dispatches **Preview image**, branch `milestone/1.9.0`, version `1.9.0`, which publishes `1.9.0-rc.N`): save the whole provenance once, `docker buildx imagetools inspect ghcr.io/strausmann/labelyard:1.9.0-rc.N --format '{{json .Provenance}}' > $TMPDIR/prov.json` (a map keyed by platform; do not print it into a shared log). Then (a) `jq '.["linux/amd64"].SLSA.buildDefinition.externalParameters.configSource' $TMPDIR/prov.json` shows `uri` ending in `.git#<sha>` and a `digest` (a path without the platform key prints `null`); (b) the structural secret check, **not** a keyword grep (a grep hits the word `secrets` in `local.followpaths` from `.dockerignore` even today): per platform, every key of `…externalParameters.request.args` is a `build-arg:` key of exactly `VERSION`, `REVISION`, `BUILD_DATE`, a `label:org.opencontainers.image.*` key, or one of `filename` and `context` (BuildKit records those two for a Git-context build); any other key is a finding to look at; `…request.secrets` is absent or empty (no `GIT_AUTH_TOKEN.*` id); `grep -cE 'ghs_|ghp_|github_pat_|x-access-token|Bearer ' $TMPDIR/prov.json` prints `0`. The controller then repeats the browser check of Task 7 Step 4 on the rc tag, attaches the screenshot to #516 and ticks the acceptance boxes. Also check `org.opencontainers.image.vendor` of the rc: `docker buildx imagetools inspect <ref> --format '{{json .Image}}'` → `strausmann`.

**Branch D — the tab reads index annotations or labels.** Add the missing `org.opencontainers.image.*` keys to the merge job's `annotations:` (the test `test_oci_title_matches_dockerfile` pattern keeps Dockerfile, `labels:` and `annotations:` equal), tests and outcome check as in Steps 1–7 with the annotation keys in place of `configSource`.

**Branch C — the tab needs Docker Scout (an account setting).** No code change. Task result: the exact setting the maintainer must enable (from the Task 7 evidence) and a re-check after he did; the vendor label (Task 6) ships regardless.

- [ ] **Final step (all branches): Commit** — `fix(image): record the Git source in the provenance so Docker Hub shows the specifications (#516)` (or the matching subject for D).

### Task 9: Carry the QL 62 mm measurements into `print-feasibility.md`

**Files:**
- Modify: `docs/learnings/print-feasibility.md`
- Modify: `backend/app/services/ql_layout.py:13`, `backend/tests/unit/services/test_ql_across_layout.py:8` (comments), `backend/app/schemas/label_layout.py:36` (docstring) — they cite `docs/design/ql-layout-presets` and branch `docs/ql-layout-presets`; that path never existed on `main`, and the branch is deleted after the merge. Point them at `docs/learnings/print-feasibility.md`.
- Create: `docs/learnings/img/ql62-across-compact.png`, `ql62-across-small-qr.png`, `ql62-across-standard.png` — the three **approved spike images**, copied byte for byte from `origin/docs/ql-layout-presets:docs/design/ql-layout-presets/` (they differ in the text area from the goldens in `backend/tests/fixtures/ql_layout/`, which only share their dimensions 696×198/234/307 px, so the goldens are not a substitute). Licence: add `"docs/learnings/img/*.png"` to the binary-image `[[annotations]]` path list of `REUSE.toml` (the block that lists `backend/tests/fixtures/ql_layout/*.png`); `backend/tests/unit/test_spdx_headers.py` reads that file.
- Regenerate (because the docstring is part of the API description): `frontend/src/api/schema.gen.ts` (`cd frontend && pnpm gen:api`) and `website/openapi/labelyard.json` (`node website/scripts/export-openapi.mjs`; the website CI job diffs `website/openapi` and the generated reference pages, so run `python website/scripts/gen-config-reference.py` too and commit any change). The PNG references are already in `backend/tests/fixtures/` and are not moved.
- Source: `git show origin/docs/ql-layout-presets:docs/design/ql-layout-presets/README.md` (three commits, last `0683a0a0`).

- [ ] **Step 1: Write the failing test** `test_print_feasibility_records_the_ql62_measurements` in a new `backend/tests/unit/test_print_feasibility_doc.py` with `pytestmark = pytest.mark.repo_guard` (it reads files outside `backend/`, see `test_adr_index.py:27`): the file contains the heading `QL 62 mm across the tape width`, the three preset names `Compact`, `Small QR`, `Standard`, the numbers `696`, `18.8 mm`, `21.9 mm`, and the phrase `about 3 mm` (feed per end), `42 %`, `55 %`, `IBM Plex Mono`, `Atkinson Hyperlegible Next`; the three PNGs exist under `docs/learnings/img/`; and no file under `backend/app`, `backend/tests` (this test file excluded; build the literal in the test by concatenation, `"docs/design/" + "ql-layout-presets"`), `frontend/src` or `website/openapi` contains `docs/design/ql-layout-presets` (the plan and spec under `docs/superpowers/` quote it and are out of scope).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Write the section** under "QR codes" status vocabulary, status **Printed** (QL-820NWB, 62 mm DK endless tape, 2026-11-09, [#258](https://github.com/strausmann/labelyard/issues/258)): the preset table (preset, QR size, quiet zone along the feed, layout margin, feed margin sent, content length: Compact 18.8 mm / 2 modules / 0 mm / 0 dots / 16.8 mm; Small QR 18.8 mm / 4 / 0.5 mm / 12 dots / 19.8 mm; Standard 21.9 mm / 4 / 2 mm / 35 dots / 26.0 mm), the common facts (width exactly `dots_printable[0]` = 696 px at 300 dpi so `brother_ql` never resizes; whole-pixel modules; 4-module quiet zone across the width; QR size fixed per tape width), and the two resolved findings in the **Feed** table: the QL-820NWB keeps about 3 mm of feed at each end whatever feed margin is sent (35, 12 or 0 dots), minimum label length is content plus about 2 × 3 mm; all four printed QR codes scanned reliably with a phone, including Compact with a 2-module quiet zone along the feed. Drop the "open point" about explicit orientation (done in #258/#259). Add what a first reading leaves out: Compact uses 6 px modules at QR version 3; Standard's QR is 42 % of the width; text is rendered in greyscale and thresholded at about 55 % ink; the text block holds the code in IBM Plex Mono Bold (largest), the title in Atkinson Hyperlegible Next Bold, the model in Atkinson Hyperlegible Next Regular, the serial in IBM Plex Mono. Embed the three approved PNGs from `img/` next to the preset table. `render_reference.py` is not carried: it only regenerated the compact preview, which the layout code and the golden tests reproduce, so losing it with the branch is accepted.
- [ ] **Step 4: Edit** the three comments/docstring, regenerate the two generated files, **Step 5: Run** the new test, `pytest backend/tests/unit/test_spdx_headers.py -q --no-cov`, and `pytest backend/tests/unit/services/test_ql_across_layout.py backend/tests/unit/services/test_ql_layout_options.py -q --no-cov`; the generated-file checks of CI (`gen:api` diff) must show no further drift: run the generator twice, the second run changes nothing.
- [ ] **Step 6: Counter-test:** remove the `about 3 mm` sentence → the test is red.
- [ ] **Step 7: Commit** — `docs(learnings): record the QL 62 mm print measurements (#258)`.
- [ ] **Hand-off for the controller (not an executor step):** after the PR that contains this task is merged into `milestone/1.9.0`, delete the remote branch `docs/ql-layout-presets` (`git push origin --delete docs/ql-layout-presets`); its three commits stay reachable only through this record, so check mechanically that every number and font name of the branch's README (`git show origin/docs/ql-layout-presets:docs/design/ql-layout-presets/README.md`) appears in the section and that the three PNGs are byte-identical (`cmp` against `git show`) before deleting.

### Task 10: Image vulnerabilities — fix what is fixable (maintainer decision 10.12.2026)

**Evidence (Docker Scout on `1.8.0`, `linux/amd64`, 10.12.2026):** 0 critical, 21 high, 27 medium, 69 low, 10 unspecified (127). 20 of the 21 high come from the base layer `python:3.12-slim-bookworm`; one high sits in our own layer 15 (the runtime `RUN apt-get install …` step, `backend/Dockerfile:190-199`, 3.71 MB). Filter "Fixable": 11 of 127, all Debian packages (`util-linux`, `glibc`, `pam`, versions `+deb12u…`), so newer Debian builds exist.

**Files:**
- Modify: `backend/Dockerfile` (runtime stage `apt-get` step; builder stage only if the fixable packages are present there too)
- Test: `backend/tests/unit/test_release_workflows.py` or the existing Dockerfile guard test (extend)

- [ ] **Step 1: Identify** the package behind the one high finding in layer 15, read only: `docker scout cves docker.io/bstrausmann/labelyard:1.8.0 --platform linux/amd64 --only-severity high --format packages` (or, without a Scout login, build the runtime stage locally and list `dpkg -l` of the installed set against the Debian security tracker). Record CVE ids and packages in the task report (public repo: CVE ids and package names only).
- [ ] **Step 2: Write the failing test** `test_runtime_stage_applies_debian_security_updates`: the runtime stage's `apt-get` step runs `apt-get upgrade -y` (or `full-upgrade`) with `--no-install-recommends` semantics kept, before the list cleanup; the builder stage stays unchanged unless Step 1 shows it ships into the runtime image (it does not: only `/opt/venv` and `/dist` are copied).
- [ ] **Step 3: Edit** the runtime `RUN apt-get update && apt-get upgrade -y && apt-get install …`; keep `rm -rf /var/lib/apt/lists/*`. Counter-test: drop the upgrade → red.
- [ ] **Step 4: Outcome, local, one build:** build the runtime image of the branch, run `docker scout cves <local-image> --only-fixed` (or `dpkg -l util-linux libc6 libpam0g` and compare with the fixed versions from Step 1). Expected: the 11 fixable findings are gone or reduced to those whose fix is not yet in `bookworm-security`; image size difference noted.
- [ ] **Step 5: Commit** — `fix(image): apply Debian security updates in the runtime image`.
- [ ] **Step 6: Trixie assessment, no code change:** build the runtime stage once with `python:3.12-slim-trixie` in a scratch clone, compare Scout totals (critical/high/medium/low), image size, and run the backend smoke (`/healthz`, one label render) inside it. Post the table as a comment on a new issue "Move the runtime image to Debian trixie" in milestone 1.9.0; the switch itself happens only after the maintainer's yes.
- [ ] **Controller after the merge:** on the next preview image (`1.9.0-rc.N`) check the Scout totals on Docker Hub and note them in #516.

## Self-review notes

- Spec coverage: D20 and the ADR row → Tasks 1–5; #514 acceptance (comment once, no duplicates, draft posts nothing, deprecation gone, ADR) → Tasks 3–5, the log check after the first real release; #516 vendor → Task 6; Specifications fields, no secret in provenance → Tasks 7–8; QL 62 mm → Task 9; image vulnerabilities (maintainer, 10.12.2026) → Task 10.
- Review of 10.12.2026 worked in (blocking: inspect commands, secret check; should-fix: separate-job decision, 404 for drafts, plugin-validator check, rehearsal versions, union rule, Scout-first spike, QL images, manual recovery path).
- Reserved for the controller, not executors: browser checks on Docker Hub, the preview-image dispatch, the branch deletion, ticking the acceptance boxes from real runs, committing the ADR.
