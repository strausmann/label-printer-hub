<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0057 — Minor and major releases come from milestone branches, with maintainer-written highlights

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** D21, D38
- **Applies to:** `scripts/release_impact.py`, `.releaserc.json`, `.github/workflows/release-impact.yml`, `milestone-sync.yml`, `release.yml`, `preview-image.yml`, `.github/release-tools/highlights-notes.mjs`, `release-notes/`, CONTRIBUTING "Milestones, branches and releases"
- **Supersedes:** 0025
- **Related:** 0041 (image tags), 0042 (Conventional Commits and semantic-release), 0018 (register), 0031 (supply chain)

## Decision

1. **Branches.** Each minor or major version is developed on `milestone/x.y.0`, created by a maintainer from `main` when work starts, together with the open GitHub milestone `x.y.0`. Feature PRs (`feat/…`) target it. A major version comes only through a milestone `x.0.0`. A group of fixes may use a patch milestone `x.y.x` (branch `milestone/x.y.x`); it takes only non-`feat`, non-breaking commits and its merge gets the next free patch number.
2. **Merge styles.** Topic PRs are squash-merged. The milestone PR `milestone/x.y.0` → `main` and the sync PRs `main` → `milestone/*` are merged with a **merge commit**, so semantic-release sees every feature commit and computes exactly `x.y.0`. This is the one exception to 0042's squash default.
3. **Fixes go to `main`** and ship as nightly patch releases. After `main` moves, `milestone-sync.yml` opens a `main` → `milestone/*` PR for every milestone branch that lacks `main`.
4. **Releases are made on `main` only** (semantic-release, nightly 04:00 UTC plus manual dispatch). A milestone branch is never released; previews `x.y.0-rc.N` are built from it by the Preview image workflow and are not releases.
5. **PR check `release-impact`.** On every PR into `main`: from a non-milestone branch the title and all commits may only be patch or none; from `milestone/x.y.z` the last release bumped by the highest impact must equal `x.y.z` and the GitHub milestone `x.y.z` must be open; from `milestone/x.y.x` the change must be a patch.
6. **Release guard** (`verifyReleaseCmd`, before anything is tagged): the computed version is the next patch of the last release or covered by the title of an open milestone, else the run aborts and opens an issue `release blocked: computed <v>`. For a minor or major it also requires provenance: the milestone merge (`Merge pull request #<n> from <owner>/milestone/<v>`) on the first-parent line, every above-patch commit reachable through its second parent and not already on its first parent. A release that contains a milestone merge needs that milestone free of open issues, except issues a maintainer labelled `release:waived-by-maintainer`; each waiver is named in the release log.
7. **D38 — highlights.** Every minor and major release has `release-notes/<version>.md` following `release-notes/TEMPLATE.md`: a summary paragraph, `### Highlights` with 4 to 7 items that each name an issue, then only `### Upgrade notes`, `### Hardware and compatibility`, `### Thanks`, each at most once and in that order, no other heading, no licence marker. One validator (`validate_highlights`) checks this everywhere; the template passes it in template mode.
8. **No raw HTML, nothing left open.** Highlights refuse raw HTML entirely (elements, processing instructions, declarations), also in code spans and fences; a fence must start at the beginning of a line; an unclosed fence or comment is refused; every reason names the line. Complete HTML comments (the template's) are ignored by the structure rules and dropped from the printed text. Reason: the generated lists and the licence section follow the file in the same release text, an open construct would swallow them.
9. **Where it is enforced.** The guard refuses a minor or major whose file is missing or invalid (one line per reason); the `release-notes` job of `release-impact.yml` checks every changed file and the template on PRs into `main` and `milestone/**` and, on the milestone PR, requires the file of the computed version; the local plugin `highlights-notes.mjs` replaces `@semantic-release/release-notes-generator` and inserts the file right under the `## [x.y.z]` heading, above `### Features`.
10. **Milestone end audit.** Before a milestone branch is merged into `main` the maintainer runs the ADR and register audit (`docs/decisions/README.md`) and records its result as a table in the milestone PR; a missing record is written then, no ADR was edited in its text, no `Proposed` ADR whose change shipped remains.

## Context

semantic-release derived every version from the commits on `main`, so the version was a side effect of merge order: a milestone planned as 1.5.0 could leave `main` as 1.5.0, 1.6.0 and 1.7.0, nobody could test it as a whole, and one stray `feat:` title or `BREAKING CHANGE:` footer moved the version by accident. We want planned version numbers, testable previews and fixes that still ship quickly, and a release text that tells users what they get.

## Rejected alternatives

- Release every `feat` from `main` with labels or a freeze: versions still depend on merge order, a freeze stops fixes.
- semantic-release pre-release channels on the milestone branch: tags and GitHub Releases for every preview, a second release configuration, and the numbering still needs the same guard.
- Highlights as generated text only: users get commit subjects, not what changed for them.
- Read and strip HTML in the highlights by hand: four review rounds found a way past every hand-written reading of HTML blocks.

## Consequences

- CI, CodeQL and the licence checks also run on pull requests into `milestone/**`; commitlint runs on every PR.
- One more long-lived branch per milestone; `main` is merged into it after fixes; the milestone PR must be merged with a merge commit (the guard catches numbering, not merge style).
- Sync PRs are opened with `GITHUB_TOKEN` and start no workflows; their checks start by closing and reopening the PR.
- A release cannot ship with open milestone issues unless a maintainer waives each.
- The maintainer writes the highlights file in the release task of the milestone.

## Enforced by

- `scripts/test_release_impact.py::EvaluatePrTest::test_feat_title_on_non_milestone_branch_fails`, `::test_matching_milestone_passes`, `::test_patch_milestone_passes`
- `scripts/test_release_impact.py::GuardTest` (provenance), `::MilestoneRuleGuardTest::test_milestone_merge_with_open_issue_blocks`
- `scripts/test_release_impact.py::ValidateHighlightsTest::test_template_passes_its_own_validator`, `::test_refuses_raw_html`, `::test_closing_fence_with_info_string_does_not_close`
- `scripts/test_release_impact.py::HighlightsGuardTest::test_guard_refuses_minor_without_file`, `::ReleaseImpactWorkflowTest::test_release_impact_workflow_runs_release_notes_on_milestone_prs`
- Not enforced: rule 10 (maintainer process; `backend/tests/unit/test_decision_register.py` guards the amendment and template rules only).

## Revisit when

Releases move off semantic-release, or a second maintainer needs a different branch model.

## References

- Supersedes ADR 0025, which holds the history.
- Issues: #408, #474; spec `docs/superpowers/specs/2026-11-21-milestone-1-8-0-design.md` section 9.8
- Workflows and script: `.github/workflows/release-impact.yml`, `milestone-sync.yml`, `release.yml`; `scripts/release_impact.py`
