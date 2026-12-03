<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0025 — Minor and major releases come from milestone branches

- **Status:** Superseded by 0057
- **Date:** 2026-11-09
- **Deciders:** maintainer
- **Amends:** [0008](0008-conventional-commits-and-semantic-release.md) (squash-merge default; release guard before publishing)
- **Amended:** 2026-12-01 (#408) — every minor and major release needs a valid maintainer-written `release-notes/<version>.md`, printed under the version heading (D38), see "Amendment — 2026-12-01" at the end

## Context

[ADR 0008](0008-conventional-commits-and-semantic-release.md) lets semantic-release derive every version from the commits on `main`, released nightly. That made the version a side effect of merge order: every `feat` merged to `main` produced its own minor release the next night, so a milestone planned as `1.5.0` could leave `main` as `1.5.0`, `1.6.0` and `1.7.0` before it was complete, and nobody could test the milestone as a whole before users got it. One stray `feat:` title on a bug fix, or a `BREAKING CHANGE:` footer in a squash body, was enough to move the minor or major version by accident, with nothing stopping it.

We want planned version numbers (a GitHub milestone `x.y.0` ships as release `x.y.0`), testable previews of a milestone before it is released, and fixes that still ship on their own, quickly.

## Decision

We develop each minor and major version on an integration branch `milestone/x.y.0`, ship it as one pull request into `main` merged with a merge commit, and allow only patch-level or non-releasing changes to reach `main` any other way.

- A maintainer opens the GitHub milestone `x.y.0` and creates `milestone/x.y.0` from `main` when work on it starts. Feature PRs (`feat/…`) target that branch. Major versions only come through a milestone `x.0.0`.
- The milestone ships as **one** PR `milestone/x.y.0` → `main`, merged with a **merge commit** (not squash), so semantic-release sees every feature commit, computes exactly `x.y.0` and keeps every changelog entry.
- Bug and security fixes (`fix/…`) go to `main` directly and ship as nightly patch releases. After `main` moves, `main` is merged into every open `milestone/*` branch (the `milestone-sync.yml` workflow opens those PRs).
- Releases are still made by semantic-release on `main` only (`.releaserc.json`, `release.yml`, nightly 04:00 UTC plus manual dispatch). A milestone branch is never released itself; previews `x.y.0-rc.N` are built from it with the Preview image workflow and published to GHCR only.

Two guards enforce the rule, both implemented in `scripts/release_impact.py`, which classifies commits with the same release rules as `.releaserc.json`:

1. The PR check `release-impact` (`release-impact.yml`) on every PR into `main`: from a non-milestone branch, the PR title and all commits may only be patch or none; from `milestone/x.y.z`, the last release bumped by the highest impact must equal `x.y.z`, and the GitHub milestone `x.y.z` must be open.
2. The release guard, wired as `verifyReleaseCmd` of `@semantic-release/exec`, runs before anything is tagged or published: the computed version must be the next patch of the last release or the title of an open GitHub milestone. Otherwise the run aborts and opens an issue `release blocked: computed <v>`. For a minor or major version it also requires provenance: the milestone merge (`Merge pull request #<n> from <owner>/milestone/<v>`) on the first-parent line, with every above-patch commit reachable through its second parent and not already on its first parent. It covers what a PR check cannot see, such as a direct push by an admin.

## Options considered

### Option A — milestone integration branches with two guards (chosen)
- Pros: version numbers follow the plan; a milestone can be previewed and tested as a whole; fixes still ship nightly; mistakes fail before merge and, at the latest, before publishing.
- Cons: one more long-lived branch per milestone; main has to be merged into it after fixes; the milestone PR must be merged with a merge commit, which is easy to get wrong by habit (the PR check and the guard catch the numbering, not the merge style).

### Option B — keep releasing every `feat` from `main`, with labels or a release freeze
- Pros: no extra branches.
- Cons: versions still depend on merge order; a freeze stops fixes as well; no preview of the whole milestone.

### Option C — semantic-release pre-release channels (`next`, `beta`) on the milestone branch
- Pros: native semantic-release feature, previews get Git tags.
- Cons: pre-release tags and GitHub Releases for every preview; a second release configuration to maintain; the `next` channel numbering does not map to planned GitHub milestones without the same guard anyway.

## Consequences

- New workflows `release-impact.yml` (PR check; intended as a required check on `main`) and `milestone-sync.yml`; `.releaserc.json` gains a `verifyReleaseCmd`.
- CI, CodeQL and the licence checks also run on pull requests into `milestone/**` (commitlint already ran on every PR).
- CONTRIBUTING.md, section "Milestones, branches and releases", is the contributor-facing description; CLAUDE.md and `.github/copilot-instructions.md` carry the short rule for AI assistants.
- ADR 0008 still holds; its "squash-merge is the default" is amended: milestone PRs into `main` and sync PRs into a milestone branch are merged with a merge commit.
- Sync PRs are opened with `GITHUB_TOKEN`, which starts no other workflows; their checks have to be started by closing and reopening the PR.
- Register label D21.

## References

- [ADR 0008](0008-conventional-commits-and-semantic-release.md) — Conventional Commits + semantic-release (amended by this ADR)
- [ADR 0007](0007-docker-image-tag-scheme.md) — Docker image tag scheme (previews are `x.y.0-rc.N`, GHCR only)
- Workflows: [`release-impact.yml`](../../.github/workflows/release-impact.yml), [`milestone-sync.yml`](../../.github/workflows/milestone-sync.yml), [`release.yml`](../../.github/workflows/release.yml)
- Script: [`scripts/release_impact.py`](../../scripts/release_impact.py)

## Amendment — 2026-12-01 (#408): maintainer-written release highlights (D38)

The decision stands. A minor or major release also carries text the maintainer wrote for users, and the guard enforces it:

- **The file.** Every minor and major release has `release-notes/<version>.md`, committed on the milestone branch and following `release-notes/TEMPLATE.md`. It starts with a summary paragraph and `### Highlights` with 4 to 7 items that each name an issue. After that only `### Upgrade notes`, `### Hardware and compatibility` and `### Thanks` may follow, each at most once and in that order, with no other heading and no licence marker. One validator, `validate_highlights` in `scripts/release_impact.py`, checks these rules everywhere; HTML comments are removed before the rules run, except for the licence-marker check. The template itself must pass in template mode (one example item), so the template and the check cannot drift apart.
- **The guard.** The release guard refuses a minor or major whose file is missing (`release blocked: release-notes/<v>.md is missing`) or breaks a rule (one line per reason). A patch release needs no file; a file that exists is checked anyway.
- **The PR check.** The job `release-notes` of `release-impact.yml` runs on pull requests into `main` and `milestone/**`. It checks every changed version file and the template, and on the milestone PR into `main` it requires the file of the computed version for a minor or major. It fails early, because the guard only runs in the release itself.
- **The position.** The local plugin `.github/release-tools/highlights-notes.mjs` takes the place of `@semantic-release/release-notes-generator` in `.releaserc.json`, with the generator's options unchanged. It calls the generator and inserts the file, without its comments, right under the `## [x.y.z]` version heading and above `### Features`. A second plugin before the generator would have put the text above the heading, so in `CHANGELOG.md` it would have landed under the previous release. The plugin runs `python3 scripts/release_impact.py highlights --next <version>`, which checks the file again and stops the release on a violation. The generator is a direct, pinned dependency of `.github/release-tools`.
- **The dry run.** `release-tools.yml` proves the position with a sample file (`scripts/fixtures/release-notes-valid.md`), both in the computed release body (`scripts/release_dry_run.sh --notes … --highlights …`) and in `CHANGELOG.md` (`--changelog`, a release into the throw-away repository's local bare remote only).

The file for a release is written in the release task of its milestone. Register label D38. Spec: `docs/superpowers/specs/2026-11-21-milestone-1-8-0-design.md`, section 9.8 and change S13.
