<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0042 — Conventional Commits decide the version; semantic-release publishes it on a schedule from `main`

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `commitlint.config.cjs`, `.github/workflows/commitlint.yml`, `.github/workflows/release.yml`, `.releaserc.json`, `.github/release-tools/`, `CHANGELOG.md`
- **Supersedes:** 0008
- **Related:** 0041 (image tags built from the release), 0057 (milestone branches, release guard, release notes), CONTRIBUTING.md (contributor-facing steps)

## Decision

1. Commit messages, and the **pull-request title** that becomes the squash commit, follow **Conventional Commits 1.0.0**: `<type>(<scope>): <subject>`. `commitlint` validates the PR title in CI (`commitlint.yml`). Allowed types: `feat`, `fix`, `perf`, `docs`, `style`, `refactor`, `test`, `chore`, `ci`, `build`, `revert`; the subject has no trailing full stop and no upper-case, Pascal or start case; the header is at most 120 characters.
2. **The scope list is the `scope-enum` rule of `commitlint.config.cjs`** and is the only list in force; it has level 1, so a scope outside it warns and does not fail.
3. **The version is derived from the commits** by semantic-release: `feat` is a minor bump; `fix` and `perf` are patch bumps; a `BREAKING CHANGE:` footer or `!` is a major bump on any type; `docs`, `style`, `refactor`, `test`, `chore` and `ci` release nothing. A minor or major version only reaches `main` through a milestone merge (0057).
4. **Merging to `main` publishes nothing.** The Release workflow runs nightly at 04:00 UTC and on `workflow_dispatch` (optionally as a dry run), and only on `main`; it refuses any other ref. semantic-release judges all commits since the last tag, so a run skips only when none of them is releasable.
5. Maintainers never tag by hand. An unscheduled release is the manual workflow run.
6. **semantic-release and its plugins are pinned by a lockfile** in `.github/release-tools/`, installed with `npm ci --ignore-scripts` before the deploy key is loaded; the root `package.json` holds only commitlint.
7. The release is created as a **GitHub draft**; the single image `labelyard` (0041) and the SBOM are built from the tag and attached, and only then is the draft published, so a failed image job leaves a draft, never a published release with missing assets.
8. `CHANGELOG.md` is written by semantic-release; contributors never edit it.
9. Pull requests are squash-merged by default; milestone merges into `main` and sync merges use a merge commit (0057).

## Context

Releases need a version, a changelog, a tag, a GitHub release and an image push. Doing that by hand is slow and error-prone, and a commit history that states intent makes "what changed since X" answerable by tooling. Releasing on a schedule keeps merging cheap and releasing a deliberate, reviewable event.

## Rejected alternatives

- Manual versioning and a hand-written changelog: forgotten steps, inconsistent entries, the maintainer as bottleneck.
- Calendar versioning: says nothing about breaking changes and does not fit the tag scheme of 0041, which assumes semantic versions.
- Releasing on every merge to `main`: versions then depend on merge order (the reason for 0057).

## Consequences

- Contributors learn the title format once; a wrong title fails the commitlint check.
- A `BREAKING CHANGE:` footer in any commit body moves the major version, on purpose; 0057's guards stop an accidental one.
- Postponing a release means postponing the merge of the releasable commit, not editing the schedule.

## Enforced by

- `.github/workflows/commitlint.yml` ("Validate PR title")
- `backend/tests/unit/test_release_workflows.py::test_release_plugin_order_with_highlights`, `::test_release_toolchain_is_locked_to_exact_versions`, `::test_release_jobs_declare_minimal_permissions`, `::test_semantic_release_pushes_over_ssh`
- Rule 7 (draft first) is not enforced by a test.

## Revisit when

Releases need a channel other than `main` (for example a long-lived maintenance branch), or semantic-release can no longer be pinned and run from the lockfile.

## References

- Supersedes ADR 0008, which holds the history (amendment 2026-11-21: scopes, tooling, single image); its amending ADR 0025 is related, not folded in: the milestone rules live in 0057.
- Issue [#183](https://github.com/strausmann/labelyard/issues/183) (image build called from the release workflow).
- [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/), [semantic-release](https://semantic-release.gitbook.io/).
