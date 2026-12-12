<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0072 — Release comments are posted after the release is published, not by semantic-release

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** Björn Strausmann
- **Decision labels:** D58
- **Applies to:** `.github/workflows/release.yml` (job `comment-release`), `.releaserc.json`, `scripts/release_comments.py`, CONTRIBUTING "Milestones, branches and releases"
- **Related:** 0057 (milestone branches), 0042 (draft-first release flow)

## Decision

1. A separate job `comment-release` of `release.yml` (`needs: [release, publish-release]`, no status function, `issues: write` and `pull-requests: write`, because comments and labels on pull requests go through the issues endpoints) comments each delivered issue once, after `publish-release` succeeded. The comment has the semantic-release success format and links the published release URL. The job also sets `status:released` and, on issues, removes `status:implemented`.
2. `.releaserc.json` keeps `@semantic-release/github` commenting off with `successCommentCondition: false` and `failCommentCondition: false`.
3. A milestone release delivers the closed issues of its milestone, except those closed as not planned or duplicate (or labelled `status:wontfix` / `status:duplicate`), and no pull requests. In addition it delivers the issues closed by the non-milestone PRs in the same release range.
4. Any other release delivers the released PRs and the issues they close.
5. The job is idempotent: a target that already carries a comment with this version's first line gets no second one, and a missing label is still added. A target that already carries `status:released` without a comment for this version was announced by an earlier version (a single fix on `main` before its patch milestone was merged); it is skipped, reported as "already released earlier" and gets no comment and no label call. It never writes for a draft release, writes nothing and exits 0 when nothing was delivered, and fails when more than 200 targets would be commented.
6. **Deviation from the wording of D20 and #514** ("last step of `publish-release`"): a separate job, so that `release-unfinished` (it fires on `publish-release.result != 'success'`) never reports a published release as unfinished, a failed comment run is rerun alone, and `publish-release` keeps `contents: write` only.

## Context

The success step of `@semantic-release/github` runs while the release is still a draft, so the release link it posts dies when the draft is published. Issues are also closed by the milestone merge, which semantic-release does not read as a closing keyword of a released PR, so most delivered issues got no comment (1.8.0 needed a manual run).

## Rejected alternatives

- `successComment` on: the link is a draft URL and most issues are missed.
- A last step inside `publish-release`: its failure would make `release-unfinished` report a published release as unpublished, and the job would need `issues: write`.
- A manual script after the release (the 1.8.0 run): it depends on someone remembering it.

## Consequences

- A failed comment run never blocks or un-publishes a release; it is finished with `gh run rerun <run-id> --failed`.
- The script runs from the release tag; a fix made after the tag needs the manual path in CONTRIBUTING.
- An issue of a patch milestone `x.y.x` that a single fix already released (and labelled `status:released`) is not announced again when the milestone merge is released. The guard relies on the label: an issue released before the label existed, or whose label was removed by hand, would be commented again.
- A fork or repository without the label `status:released` gets a warning and no label changes; the label is never created here.

## Enforced by

- `scripts/test_release_workflow.py::test_comment_job_runs_only_after_a_successful_publish`, `::test_comment_job_has_minimal_permissions`, `::test_comment_job_failure_does_not_trigger_the_unpublished_report`, `::test_github_plugin_comments_are_off_without_deprecated_false`
- `scripts/test_release_comments.py::test_draft_release_writes_nothing`, `::test_rerun_after_partial_failure_posts_no_second_comment`, `::test_issue_released_earlier_is_not_commented_again`, `::test_union_of_milestone_issues_and_direct_fix_closures`, `::test_not_planned_duplicate_and_wontfix_are_not_delivered`

## Revisit when

semantic-release can run its success step after the draft is published, or the repository stops using draft-first releases.

## References

- #514 and the plan `2026-12-10-p1-release-image-hygiene`.
