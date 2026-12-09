# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Unit tests for scripts/release_impact.py.

Run with: python3 -m unittest discover -s scripts -p 'test_*.py' -v
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import release_impact as ri

RULES = ri.load_release_rules()


def impact(message: str) -> str | None:
    return ri.commit_impact(ri.parse_commit(message, "0123456789abcdef"), RULES)


def commits(*messages: str) -> list[ri.Commit]:
    return [ri.parse_commit(m, f"{i:040x}") for i, m in enumerate(messages, start=1)]


def milestones(*titles: str) -> Any:
    return lambda: set(titles)


class ReleaseRulesTest(unittest.TestCase):
    def test_rules_are_read_from_releaserc(self) -> None:
        types = {r.get("type"): r["release"] for r in RULES if "type" in r}
        self.assertEqual(types["feat"], "minor")
        self.assertEqual(types["fix"], "patch")
        self.assertIs(types["chore"], False)
        self.assertIn({"breaking": True, "release": "major"}, RULES)


TYPE_CASES: dict[str, str | None] = {
    "feat: add x": "minor",
    "feat(ui): add x": "minor",
    "fix: repair x": "patch",
    "fix(api): repair x (#12)": "patch",
    "perf: faster": "patch",
    "refactor: move": None,
    "docs: words": None,
    "chore: tidy": None,
    "ci: pipeline": None,
    "test: more": None,
    "style: format": None,
    "build: image": None,
    "chore(release): 1.4.1\n\n[skip ci]": None,
    "Merge pull request #7 from owner/milestone/1.5.0": None,
    "Merge branch 'main' into milestone/1.5.0": None,
    "update readme": None,
    "": None,
}
BREAKING_BANGS = ("feat!: x", "fix(api)!: x", "docs!: x", "chore(deps)!: x")
BREAKING_FOOTERS = (
    "BREAKING CHANGE: gone",
    "BREAKING-CHANGE: gone",
    "breaking change: gone",
    "* BREAKING CHANGE: gone",
)
NON_BREAKING_BODIES = (
    "chore: x\n\nThis is not a BREAKING CHANGE: inline",
    "chore: x\n\nBREAKING CHANGES: plural is not a keyword",
)
DEFAULT_RULE_CASES = (
    "FEAT: shout",
    'Revert "feat: a"\n\nThis reverts commit abc123.',
    "Feat: capitalised type matches no rule",
)


def sample_messages() -> list[str]:
    """Every commit message the impact tests use; scripts/release_dry_run.sh --all replays them."""
    footers = [f"fix: small\n\n{footer}" for footer in BREAKING_FOOTERS]
    messages = [*TYPE_CASES, *BREAKING_BANGS, *footers, *NON_BREAKING_BODIES, *DEFAULT_RULE_CASES]
    return list(dict.fromkeys(messages))


class CommitImpactTest(unittest.TestCase):
    def test_types(self) -> None:
        for message, expected in TYPE_CASES.items():
            with self.subTest(message=message):
                self.assertEqual(impact(message), expected)

    def test_breaking_bang_is_major_for_every_type(self) -> None:
        for message in BREAKING_BANGS:
            with self.subTest(message=message):
                self.assertEqual(impact(message), "major")

    def test_breaking_footers(self) -> None:
        for footer in BREAKING_FOOTERS:
            with self.subTest(footer=footer):
                self.assertEqual(impact(f"fix: small\n\n{footer}"), "major")

    def test_breaking_word_inside_a_sentence_is_not_a_footer(self) -> None:
        for message in NON_BREAKING_BODIES:
            with self.subTest(message=message):
                self.assertIsNone(impact(message))

    def test_default_rules_apply_when_no_custom_rule_matches(self) -> None:
        # commit-analyzer falls back to its default rules (uppercase JSHint types, reverts).
        shout, revert, capitalised = DEFAULT_RULE_CASES
        self.assertEqual(impact(shout), "minor")
        self.assertEqual(impact(revert), "patch")
        self.assertIsNone(impact(capitalised))

    def test_reverted_pair_is_dropped(self) -> None:
        original = ri.parse_commit("feat: a", "abc1234000")
        revert = ri.parse_commit('Revert "feat: a"\n\nThis reverts commit abc1234.', "fff0000")
        self.assertEqual(ri.filter_reverted([revert, original]), [])

    def test_max_impact(self) -> None:
        self.assertEqual(ri.max_impact([None, "patch", "minor", None]), "minor")
        self.assertEqual(ri.max_impact(["minor", "major", "patch"]), "major")
        self.assertIsNone(ri.max_impact([None, None]))


class VersionTest(unittest.TestCase):
    def test_bump(self) -> None:
        self.assertEqual(ri.bump("1.4.1", "patch"), "1.4.2")
        self.assertEqual(ri.bump("1.4.1", "minor"), "1.5.0")
        self.assertEqual(ri.bump("1.4.1", "major"), "2.0.0")
        self.assertIsNone(ri.bump("1.4.1", None))
        self.assertEqual(ri.bump(None, "patch"), "1.0.0")

    def test_last_release_ignores_prereleases_and_other_tags(self) -> None:
        tags = ["v1.2.0", "v1.10.0", "v1.4.1", "v2.0.0-rc.1", "release-9", "v1.9.9"]
        self.assertEqual(ri.last_release_from_tags(tags), "1.10.0")
        self.assertIsNone(ri.last_release_from_tags(["foo"]))


class EvaluatePrTest(unittest.TestCase):
    def evaluate(self, **kw: Any) -> ri.CheckResult:
        args: dict[str, Any] = {
            "title": "fix: x",
            "commits": [],
            "head_ref": "fix/x",
            "same_repo": True,
            "last_release": "1.4.1",
            "base_impact": None,
            "milestones": milestones("1.5.0"),
            "rules": RULES,
        }
        args.update(kw)
        return ri.evaluate_pr(**args)

    def test_fix_from_fix_branch_passes(self) -> None:
        self.assertTrue(self.evaluate(commits=commits("fix: a", "test: b")).ok)

    def test_non_releasing_pr_passes(self) -> None:
        self.assertTrue(self.evaluate(title="docs: a", commits=commits("docs: a")).ok)

    def test_feat_title_on_non_milestone_branch_fails(self) -> None:
        result = self.evaluate(title="feat: new", commits=commits("fix: a"), head_ref="feat/new")
        self.assertFalse(result.ok)
        self.assertIn("PR title", result.errors[0])
        self.assertIn("milestone/1.5.0", result.errors[0])

    def test_feat_commit_hidden_behind_fix_title_fails(self) -> None:
        # A merge commit keeps the commits, so they count even when the title is a fix.
        result = self.evaluate(title="fix: a", commits=commits("fix: a", "feat: sneaky"))
        self.assertFalse(result.ok)
        self.assertIn("feat: sneaky", result.errors[0])

    def test_breaking_change_on_non_milestone_branch_points_to_major_milestone(self) -> None:
        result = self.evaluate(commits=commits("fix: a\n\nBREAKING CHANGE: b"))
        self.assertFalse(result.ok)
        self.assertIn("milestone/2.0.0", result.errors[0])

    def test_milestone_branch_from_fork_is_not_a_milestone(self) -> None:
        result = self.evaluate(title="feat: a", head_ref="milestone/1.5.0", same_repo=False)
        self.assertFalse(result.ok)
        self.assertIsNone(result.milestone)

    def test_matching_milestone_passes(self) -> None:
        result = self.evaluate(
            title="feat: milestone 1.5.0",
            head_ref="milestone/1.5.0",
            commits=commits("feat(ui): a", "fix: b", "Merge branch 'main' into milestone/1.5.0"),
        )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.computed, "1.5.0")

    def test_milestone_name_that_does_not_match_the_computed_version_fails(self) -> None:
        result = self.evaluate(
            title="feat: a",
            head_ref="milestone/1.6.0",
            commits=commits("feat: a"),
            milestones=milestones("1.6.0"),
        )
        self.assertFalse(result.ok)
        self.assertIn("compute version 1.5.0", result.errors[0])
        self.assertIn("milestone/1.6.0", result.errors[0])

    def test_breaking_change_in_minor_milestone_fails(self) -> None:
        result = self.evaluate(
            title="feat: a", head_ref="milestone/1.5.0", commits=commits("feat!: a")
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.computed, "2.0.0")

    def test_major_milestone_passes(self) -> None:
        result = self.evaluate(
            title="feat!: v2",
            head_ref="milestone/2.0.0",
            commits=commits("feat!: a"),
            milestones=milestones("2.0.0"),
        )
        self.assertTrue(result.ok, result.errors)

    def test_milestone_without_open_github_milestone_fails(self) -> None:
        result = self.evaluate(
            title="feat: a",
            head_ref="milestone/1.5.0",
            commits=commits("feat: a"),
            milestones=milestones("1.6.0"),
        )
        self.assertFalse(result.ok)
        self.assertIn("no open GitHub milestone titled '1.5.0'", result.errors[-1])

    def test_milestone_without_releasable_change_fails(self) -> None:
        result = self.evaluate(
            title="chore: a", head_ref="milestone/1.5.0", commits=commits("docs: a")
        )
        self.assertFalse(result.ok)
        self.assertIn("no releasable change", result.errors[0])

    def test_unreleased_commits_on_main_count_for_the_milestone(self) -> None:
        result = self.evaluate(
            title="fix: a",
            head_ref="milestone/1.4.2",
            commits=commits("fix: a"),
            base_impact="minor",
            milestones=milestones("1.4.2"),
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.computed, "1.5.0")

    def test_patch_milestone_passes(self) -> None:
        result = self.evaluate(
            title="fix: a",
            head_ref="milestone/1.4.2",
            commits=commits("fix: a"),
            milestones=milestones("1.4.2"),
        )
        self.assertTrue(result.ok, result.errors)

    def test_patch_milestone_title_matches_any_patch(self) -> None:
        self.assertTrue(ri.milestone_matches("1.5.x", "1.5.1"))
        self.assertTrue(ri.milestone_matches("1.5.x", "1.5.7"))
        self.assertFalse(ri.milestone_matches("1.5.x", "1.5.0"))
        self.assertFalse(ri.milestone_matches("1.5.x", "1.6.0"))
        self.assertTrue(ri.milestone_matches("1.6.0", "1.6.0"))
        self.assertFalse(ri.milestone_matches("1.6.0", "1.6.1"))
        for bad in ("1.x.x", "1.5", "x", "1.5.x-rc.1"):
            self.assertFalse(ri.milestone_matches(bad, "1.5.1"), bad)
        self.assertFalse(ri.milestone_matches("1.5.x", "1.5.1-rc.1"))

    def test_patch_milestone_branch_with_patch_passes(self) -> None:
        result = self.evaluate(
            title="fix: a",
            head_ref="milestone/1.5.x",
            commits=commits("fix: a"),
            last_release="1.5.0",
            milestones=milestones("1.5.x"),
        )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.computed, "1.5.1")

    def test_patch_milestone_branch_after_dependabot_release_passes(self) -> None:
        result = self.evaluate(
            title="fix: a",
            head_ref="milestone/1.5.x",
            commits=commits("fix: a"),
            last_release="1.5.2",
            milestones=milestones("1.5.x"),
        )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.computed, "1.5.3")

    def test_patch_milestone_branch_with_feat_fails(self) -> None:
        result = self.evaluate(
            title="fix: a",
            head_ref="milestone/1.5.x",
            commits=commits("fix: a", "feat: b"),
            last_release="1.5.0",
            milestones=milestones("1.5.x"),
        )
        self.assertFalse(result.ok)
        self.assertIn("minor", result.errors[0])
        self.assertIn("milestone/1.5.x", result.errors[0])

    def test_patch_milestone_branch_with_breaking_change_fails(self) -> None:
        result = self.evaluate(
            title="fix: a",
            head_ref="milestone/1.5.x",
            commits=commits("fix!: b"),
            last_release="1.5.0",
            milestones=milestones("1.5.x"),
        )
        self.assertFalse(result.ok)
        self.assertIn("major", result.errors[0])

    def test_patch_milestone_without_open_github_milestone_fails(self) -> None:
        result = self.evaluate(
            head_ref="milestone/1.5.x",
            commits=commits("fix: a"),
            last_release="1.5.0",
            milestones=milestones("1.6.0"),
        )
        self.assertFalse(result.ok)
        self.assertIn("no open GitHub milestone titled '1.5.x'", result.errors[-1])

    def test_minor_milestone_branch_with_feat_passes(self) -> None:
        result = self.evaluate(
            title="feat: a",
            head_ref="milestone/1.6.0",
            commits=commits("feat: a"),
            last_release="1.5.3",
            milestones=milestones("1.6.0"),
        )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.computed, "1.6.0")

    def test_first_release(self) -> None:
        result = self.evaluate(
            title="feat: a",
            head_ref="milestone/1.0.0",
            commits=commits("feat: a"),
            last_release=None,
            milestones=milestones("1.0.0"),
        )
        self.assertTrue(result.ok, result.errors)

    def test_milestone_pr_title_is_ignored(self) -> None:
        # Milestone PRs are merged with a merge commit, never squashed: the title
        # never reaches main, so only the commits decide the impact.
        result = self.evaluate(
            title="feat: x", head_ref="milestone/1.5.0", commits=commits("docs: a")
        )
        self.assertFalse(result.ok)
        self.assertIn("no releasable change", result.errors[0])
        self.assertNotIn("PR title", [e.label for e in result.entries])

    def test_non_milestone_pr_title_counts(self) -> None:
        # Other branches are squash-merged: the title becomes the commit on main.
        result = self.evaluate(title="feat: x", head_ref="fix/x", commits=commits("docs: a"))
        self.assertFalse(result.ok)
        self.assertIn("PR title", result.errors[0])

    def test_malformed_milestone_branch_keeps_the_title(self) -> None:
        # milestone/1.5 is not a milestone branch (MILESTONE_BRANCH_RE): it is squash-merged
        # like any other branch, so its title becomes the commit on main and must be checked.
        result = self.evaluate(
            title="feat: x", head_ref="milestone/1.5", commits=commits("chore: a")
        )
        self.assertFalse(result.ok)
        self.assertIn("PR title", result.errors[0])


class GuardTest(unittest.TestCase):
    def test_next_patch_is_allowed_without_milestone(self) -> None:
        self.assertTrue(ri.guard_allows("1.4.2", "1.4.1", milestones()))

    def test_open_milestone_is_allowed(self) -> None:
        self.assertTrue(ri.guard_allows("1.5.0", "1.4.1", milestones("1.5.0")))

    def test_minor_without_milestone_is_blocked(self) -> None:
        self.assertFalse(ri.guard_allows("1.5.0", "1.4.1", milestones("1.6.0")))

    def test_skipped_patch_is_blocked(self) -> None:
        self.assertFalse(ri.guard_allows("1.4.3", "1.4.1", milestones()))

    def test_first_release_needs_a_milestone(self) -> None:
        self.assertFalse(ri.guard_allows("1.0.0", None, milestones()))
        self.assertTrue(ri.guard_allows("1.0.0", None, milestones("1.0.0")))

    def test_invalid_version_raises(self) -> None:
        with self.assertRaises(ValueError):
            ri.guard_allows("1.5.0-rc.1", "1.4.1", milestones())

    def run_guard(self, next_version: str, env: dict[str, str]) -> tuple[int, str, list[Any]]:
        calls: list[Any] = []

        def fake_request(method: str, url: str, body: Any = None) -> Any:
            calls.append((method, url, body))
            if "/milestones" in url:
                return [{"title": "1.6.0"}]
            if method == "GET":
                return []
            return {"number": 99}

        out = io.StringIO()
        with (
            mock.patch.object(ri, "_request", fake_request),
            mock.patch.object(ri, "provenance_violation", lambda *a, **k: None),
            mock.patch.object(ri, "milestone_merges", lambda *a, **k: []),
            mock.patch.dict(os.environ, env, clear=False),
            redirect_stdout(out),
        ):
            code = ri.main(["guard", "--repo", "o/r", "--next", next_version, "--last", "1.4.1"])
        return code, out.getvalue(), calls

    def test_blocked_release_opens_issue(self) -> None:
        code, out, calls = self.run_guard("1.5.0", {"DRY_RUN": "false"})
        self.assertEqual(code, 1)
        self.assertIn("::error::release blocked: computed 1.5.0", out)
        posts = [c for c in calls if c[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][2]["title"], "release blocked: computed 1.5.0")

    def test_blocked_dry_run_opens_no_issue(self) -> None:
        code, _, calls = self.run_guard("1.5.0", {"DRY_RUN": "true"})
        self.assertEqual(code, 1)
        self.assertFalse([c for c in calls if c[0] == "POST"])

    def test_allowed_release_exits_zero(self) -> None:
        code, _, calls = self.run_guard("1.6.0", {"DRY_RUN": "false"})
        self.assertEqual(code, 0)
        self.assertFalse([c for c in calls if c[0] == "POST"])

    def test_existing_issue_is_not_duplicated(self) -> None:
        def fake_request(method: str, url: str, body: Any = None) -> Any:
            assert method == "GET", "must not create a second issue"
            return [{"title": "release blocked: computed 1.5.0", "number": 5}]

        out = io.StringIO()
        with redirect_stdout(out):
            ri.open_block_issue("o/r", "1.5.0", "1.4.1", request=fake_request)
        self.assertIn("#5", out.getvalue())

    def run_provenance_guard(
        self, env: dict[str, str], violation: Any
    ) -> tuple[int, str, list[Any]]:
        calls: list[Any] = []

        def fake_request(method: str, url: str, body: Any = None) -> Any:
            calls.append((method, url, body))
            if "/milestones" in url:
                return [{"title": "1.6.0"}]
            return [] if method == "GET" else {"number": 42}

        out = io.StringIO()
        with (
            mock.patch.object(ri, "_request", fake_request),
            mock.patch.object(ri, "provenance_violation", violation),
            mock.patch.object(ri, "milestone_merges", lambda *a, **k: []),
            mock.patch.dict(os.environ, env, clear=False),
            redirect_stdout(out),
        ):
            code = ri.main(["guard", "--repo", "o/r", "--next", "1.6.0", "--last", "1.4.1"])
        return code, out.getvalue(), calls

    def test_provenance_violation_blocks_and_opens_an_issue_naming_the_commits(self) -> None:
        reason = "minor/major commits outside the milestone merge: abc1234"
        code, out, calls = self.run_provenance_guard({"DRY_RUN": "false"}, lambda *a, **k: reason)
        self.assertEqual(code, 1)
        self.assertIn("abc1234", out)
        posts = [c for c in calls if c[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0][2]["title"], "release blocked: computed 1.6.0")
        self.assertIn("abc1234", posts[0][2]["body"])
        self.assertIn("does not come from the milestone merge", posts[0][2]["body"])
        self.assertNotIn("neither the next patch", posts[0][2]["body"])

    def test_provenance_violation_dry_run_opens_no_issue(self) -> None:
        code, out, calls = self.run_provenance_guard({"DRY_RUN": "true"}, lambda *a, **k: "abc1234")
        self.assertEqual(code, 1)
        self.assertIn("dry run", out)
        self.assertFalse([c for c in calls if c[0] == "POST"])

    def test_provenance_is_checked_against_the_repository_owner(self) -> None:
        seen: dict[str, Any] = {}

        def spy(*a: Any, **k: Any) -> None:
            seen.update(k)

        code, _, _ = self.run_provenance_guard({"DRY_RUN": "false"}, spy)
        self.assertEqual(code, 0)
        self.assertEqual(seen.get("owner"), "o")

    def test_git_failure_in_the_provenance_check_refuses_to_release(self) -> None:
        def broken(*a: Any, **k: Any) -> None:
            raise subprocess.CalledProcessError(128, ["git", "log"])

        code, out, _calls = self.run_provenance_guard({"DRY_RUN": "false"}, broken)
        self.assertEqual(code, 1)
        self.assertIn("refusing to release", out)

    def test_api_failure_refuses_to_release(self) -> None:
        def broken(method: str, url: str, body: Any = None) -> Any:
            raise ri.urllib.error.URLError("down")

        out = io.StringIO()
        with mock.patch.object(ri, "_request", broken), redirect_stdout(out):
            code = ri.main(["guard", "--repo", "o/r", "--next", "1.5.0", "--last", "1.4.1"])
        self.assertEqual(code, 1)
        self.assertIn("refusing to release", out.getvalue())


class TempRepoCase(unittest.TestCase):
    """A throw-away git repository: milestone merges are a property of the graph."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.commit("chore: seed")
        self.git("tag", "v1.4.1")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, message: str) -> str:
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def merge_milestone(self, version: str, number: int = 7) -> None:
        self.git(
            "merge",
            "-q",
            "--no-ff",
            f"milestone/{version}",
            "-m",
            f"Merge pull request #{number} from o/milestone/{version}",
        )


class GitCommitsTest(TempRepoCase):
    """``git_commits`` reads the log in NUL-separated records (audit 1.8.0 run 1, R1-5)."""

    def commits(self) -> list[ri.Commit]:
        with mock.patch.object(ri, "REPO_ROOT", self.repo):
            return ri.git_commits("v1.4.1..HEAD")

    def test_a_forged_record_in_a_commit_body_hides_no_feat(self) -> None:
        """The old reader split the log at the record separator ``0x1e`` and the sha at ``0x1f``,
        both of which a commit body may contain: a body could add a forged revert record that
        filters the real ``feat`` out of the PR check. A commit is exactly one record now."""
        real = self.commit("feat: add the shelf view")
        forged = f'chore: tidy\n\n\x1e{"f" * 40}\x1fRevert "feat: add the shelf view"\n\n'
        forged += f"This reverts commit {real[:7]}."
        self.commit(forged)

        commits = self.commits()

        self.assertEqual(len(commits), 2)  # the forged record is no commit of its own
        kept = ri.filter_reverted(commits)
        self.assertEqual(len(kept), 2)
        self.assertEqual(ri.max_impact(ri.commit_impact(c, RULES) for c in kept), "minor")

    def test_the_body_keeps_its_separators_and_the_sha_is_the_commits_own(self) -> None:
        sha = self.commit("fix: a\n\nbody with \x1e and \x1f inside\n\nsecond paragraph")
        (only,) = self.commits()
        self.assertEqual(only.hash, sha)
        self.assertIn("body with \x1e and \x1f inside", only.message)
        self.assertIn("second paragraph", only.message)

    def test_the_range_lists_commits_newest_first_without_a_trailing_empty_record(self) -> None:
        first = self.commit("fix: one")
        second = self.commit("feat: two")
        self.assertEqual([c.hash for c in self.commits()], [second, first])


class ProvenanceTest(TempRepoCase):
    def violation(self, next_version: str = "1.5.0") -> str | None:
        return ri.provenance_violation(next_version, "1.4.1", RULES, cwd=self.repo)

    def test_feat_pushed_to_main_with_open_milestone_blocks(self) -> None:
        sha = self.commit("feat: sneaked in")
        message = self.violation()
        assert message is not None
        self.assertIn("minor/major commits outside the milestone merge", message)
        self.assertIn(sha[:7], message)

    def test_feat_inside_milestone_merge_allows(self) -> None:
        self.git("switch", "-q", "-c", "milestone/1.5.0")
        self.commit("feat: inside")
        self.git("switch", "-q", "main")
        self.commit("fix: on main meanwhile")
        self.merge_milestone("1.5.0")
        self.assertIsNone(self.violation())

    def test_release_without_milestone_merge_blocks(self) -> None:
        self.commit("fix: a")
        message = self.violation()
        assert message is not None
        self.assertIn("no merge of milestone/1.5.0", message)

    def test_feat_on_main_synced_into_milestone_blocks(self) -> None:
        self.git("switch", "-q", "-c", "milestone/1.5.0")
        inside = self.commit("feat: inside")
        self.git("switch", "-q", "main")
        outside = self.commit("feat: pushed to main")
        self.git("switch", "-q", "milestone/1.5.0")
        self.git("merge", "-q", "--no-ff", "main", "-m", "Merge branch 'main' into milestone/1.5.0")
        self.git("switch", "-q", "main")
        self.merge_milestone("1.5.0")
        message = self.violation()
        assert message is not None
        self.assertIn(outside[:7], message)
        self.assertNotIn(inside[:7], message)

    def test_merge_of_another_milestone_does_not_count(self) -> None:
        self.git("switch", "-q", "-c", "milestone/1.6.0")
        self.commit("feat: other")
        self.git("switch", "-q", "main")
        self.merge_milestone("1.6.0")
        self.assertIsNotNone(self.violation("1.5.0"))

    def test_merge_from_another_owner_does_not_count(self) -> None:
        self.git("switch", "-q", "-c", "milestone/1.5.0")
        self.commit("feat: inside")
        self.git("switch", "-q", "main")
        self.git(
            "merge",
            "-q",
            "--no-ff",
            "milestone/1.5.0",
            "-m",
            "Merge pull request #7 from fork-owner/milestone/1.5.0",
        )
        self.assertIsNone(ri.provenance_violation("1.5.0", "1.4.1", RULES, cwd=self.repo))
        message = ri.provenance_violation("1.5.0", "1.4.1", RULES, cwd=self.repo, owner="o")
        assert message is not None
        self.assertIn("no merge of milestone/1.5.0", message)

    def test_feat_pushed_to_main_and_reverted_there_does_not_block(self) -> None:
        # T1: a sneaked-in feat that was reverted on main carries no impact, like in commit-analyzer.
        self.git("switch", "-q", "-c", "milestone/1.5.0")
        self.commit("feat: inside")
        self.git("switch", "-q", "main")
        sneaked = self.commit("feat: sneaked in")
        self.commit(f'Revert "feat: sneaked in"\n\nThis reverts commit {sneaked}.')
        self.merge_milestone("1.5.0")
        self.assertIsNone(self.violation())

    def test_a_revert_of_another_commit_does_not_hide_a_feat_on_main(self) -> None:
        self.git("switch", "-q", "-c", "milestone/1.5.0")
        self.commit("feat: inside")
        self.git("switch", "-q", "main")
        other = self.commit("fix: something")
        sneaked = self.commit("feat: sneaked in")
        self.commit(f'Revert "fix: something"\n\nThis reverts commit {other}.')
        self.merge_milestone("1.5.0")
        message = self.violation()
        assert message is not None
        self.assertIn(sneaked[:7], message)

    def test_a_forged_revert_in_a_commit_body_does_not_hide_a_feat_on_main(self) -> None:
        """R2-3: ``provenance_violation`` split ``git log`` on 0x1e/0x1f itself, so a body with
        those bytes added a forged revert record that hid a ``feat`` pushed to main."""
        self.git("switch", "-q", "-c", "milestone/1.5.0")
        self.commit("feat: inside")
        self.git("switch", "-q", "main")
        sneaked = self.commit("feat: sneaked in")
        forged = f'chore: tidy\n\n\x1e{"f" * 40}\x1fRevert "feat: sneaked in"\n\n'
        forged += f"This reverts commit {sneaked[:7]}."
        self.commit(forged)
        self.merge_milestone("1.5.0")
        message = self.violation()
        assert message is not None
        self.assertIn(sneaked[:7], message)

    def test_real_git_failure_raises(self) -> None:
        with self.assertRaises(subprocess.CalledProcessError):
            ri.provenance_violation("1.5.0", "9.9.9", RULES, cwd=self.repo)

    def test_patch_release_needs_no_milestone_merge(self) -> None:
        self.commit("fix: a")
        self.assertIsNone(ri.provenance_violation("1.4.2", "1.4.1", RULES, cwd=self.repo))


class MilestoneMergesTest(TempRepoCase):
    def merges(self) -> list[str]:
        return ri.milestone_merges("v1.5.0..HEAD", cwd=self.repo)

    def setUp(self) -> None:
        super().setUp()
        self.git("tag", "-d", "v1.4.1")
        self.git("tag", "v1.5.0")

    def test_merges_inside_the_milestone_are_not_milestone_merges(self) -> None:
        self.git("switch", "-q", "-c", "milestone/1.5.x")
        # a feature PR merged into the milestone, and an R1 sync of main
        self.git("switch", "-q", "-c", "ci/topic")
        self.commit("fix: topic")
        self.git("switch", "-q", "milestone/1.5.x")
        self.git(
            "merge", "-q", "--no-ff", "ci/topic", "-m", "Merge pull request #269 from o/ci/topic"
        )
        self.git("switch", "-q", "main")
        self.commit("fix: released from main")
        self.git("switch", "-q", "milestone/1.5.x")
        self.git("merge", "-q", "--no-ff", "main", "-m", "Merge branch 'main' into milestone/1.5.x")
        self.git("switch", "-q", "main")
        self.assertEqual(self.merges(), [])
        self.merge_milestone("1.5.x", number=300)
        self.assertEqual(self.merges(), ["1.5.x"])

    def test_milestone_merge_on_a_side_branch_is_not_on_the_first_parent_line(self) -> None:
        # The merge subject matches, but it sits on a topic branch that main later merged.
        self.git("switch", "-q", "-c", "milestone/1.5.x")
        self.commit("fix: inside")
        self.git("switch", "-q", "main")
        self.git("switch", "-q", "-c", "side")
        self.git(
            "merge",
            "-q",
            "--no-ff",
            "milestone/1.5.x",
            "-m",
            "Merge pull request #9 from o/milestone/1.5.x",
        )
        self.git("switch", "-q", "main")
        self.commit("fix: on main")
        self.git("merge", "-q", "--no-ff", "side", "-m", "Merge pull request #10 from o/side")
        self.assertEqual(self.merges(), [])

    def test_unmatched_merge_subject_is_not_a_milestone_merge(self) -> None:
        self.git("switch", "-q", "-c", "milestone/1.5.x")
        self.commit("fix: inside")
        self.git("switch", "-q", "main")
        self.git(
            "merge",
            "-q",
            "--no-ff",
            "milestone/1.5.x",
            "-m",
            "Merge remote-tracking branch 'origin/milestone/1.5.x'",
        )
        self.assertEqual(self.merges(), [])

    def test_local_merge_subject_is_a_milestone_merge(self) -> None:
        self.git("switch", "-q", "-c", "milestone/1.6.0")
        self.commit("fix: inside")
        self.git("switch", "-q", "main")
        self.git(
            "merge", "-q", "--no-ff", "milestone/1.6.0", "-m", "Merge branch 'milestone/1.6.0'"
        )
        self.assertEqual(self.merges(), ["1.6.0"])

    def test_rebased_or_squashed_milestone_has_no_merge(self) -> None:
        self.commit("fix: squashed milestone (#300)")
        self.assertEqual(self.merges(), [])


def issue(number: int, *labels: str, pr: bool = False) -> dict[str, Any]:
    row: dict[str, Any] = {"number": number, "labels": [{"name": n} for n in labels]}
    if pr:
        row["pull_request"] = {"url": "x"}
    return row


class MilestoneIssuesTest(unittest.TestCase):
    def getter(self, rows: list[dict[str, Any]], milestone: str = "1.5.x") -> Any:
        urls: list[str] = []

        def get(url: str) -> Any:
            urls.append(url)
            if "/milestones" in url:
                return [{"title": "1.4.0", "number": 3}, {"title": milestone, "number": 12}]
            page = int(url.rsplit("page=", 1)[1])
            return rows[(page - 1) * 100 : page * 100]

        get.urls = urls  # type: ignore[attr-defined]
        return get

    def test_open_pull_request_in_milestone_is_ignored(self) -> None:
        found = ri.milestone_issues("o/r", "1.5.x", get=self.getter([issue(4, pr=True), issue(5)]))
        assert found is not None
        self.assertEqual(found.open, [5])

    def test_issue_pages_are_read(self) -> None:
        rows = [issue(n) for n in range(1, 102)]
        get = self.getter(rows)
        found = ri.milestone_issues("o/r", "1.5.x", get=get)
        assert found is not None
        self.assertIn(101, found.open)
        self.assertEqual(len(found.open), 101)
        self.assertTrue(any("milestone=12" in u and "state=open" in u for u in get.urls))

    def test_waived_issues_are_separated_and_sorted(self) -> None:
        found = ri.milestone_issues(
            "o/r",
            "1.5.x",
            get=self.getter(
                [issue(9), issue(150, ri.WAIVER_LABEL), issue(3, "bug", ri.WAIVER_LABEL)]
            ),
        )
        self.assertEqual(found, ri.MilestoneIssues(open=[9], waived=[3, 150]))

    def test_milestone_title_with_surrounding_spaces_is_found(self) -> None:
        found = ri.milestone_issues(
            "o/r", "1.5.x", get=self.getter([issue(5)], milestone=" 1.5.x ")
        )
        assert found is not None
        self.assertEqual(found.open, [5])

    def test_unknown_milestone_is_none(self) -> None:
        self.assertIsNone(ri.milestone_issues("o/r", "9.9.x", get=self.getter([issue(1)])))

    def test_closed_milestone_is_found(self) -> None:
        get = self.getter([])
        ri.milestone_issues("o/r", "1.5.x", get=get)
        self.assertIn("state=all", get.urls[0])


class GuardDecisionTest(unittest.TestCase):
    def test_no_merge_needs_no_milestone(self) -> None:
        self.assertEqual(ri.guard_decision("1.5.1", "1.5.0", [], set(), {}), (True, [], []))

    def test_open_issues_block_in_ascending_order(self) -> None:
        issues = {"1.5.x": ri.MilestoneIssues(open=[3, 7], waived=[])}
        allowed, errors, warnings = ri.guard_decision(
            "1.5.1", "1.5.0", ["1.5.x"], {"1.5.x"}, issues
        )
        self.assertFalse(allowed)
        self.assertEqual(errors, ["release blocked: milestone 1.5.x has open issues: #3, #7"])
        self.assertEqual(warnings, [])

    def test_waived_only_allows_with_warning(self) -> None:
        issues = {"1.5.x": ri.MilestoneIssues(open=[], waived=[150])}
        self.assertEqual(
            ri.guard_decision("1.5.1", "1.5.0", ["1.5.x"], {"1.5.x"}, issues),
            (True, [], ["release proceeds with waived issues: #150"]),
        )

    def test_waived_and_unwaived_lists_only_the_unwaived_as_blocking(self) -> None:
        issues = {"1.5.x": ri.MilestoneIssues(open=[9], waived=[150])}
        allowed, errors, _ = ri.guard_decision("1.5.1", "1.5.0", ["1.5.x"], {"1.5.x"}, issues)
        self.assertFalse(allowed)
        self.assertIn("#9", errors[0])
        self.assertNotIn("#150", errors[0])

    def test_merged_title_must_match_version(self) -> None:
        issues = {"1.5.x": ri.MilestoneIssues(open=[], waived=[])}
        allowed, errors, _ = ri.guard_decision("1.6.0", "1.5.3", ["1.5.x"], {"1.6.0"}, issues)
        self.assertFalse(allowed)
        self.assertIn("1.5.x", errors[0])
        self.assertIn("1.6.0", errors[0])

    def test_missing_milestone_blocks(self) -> None:
        allowed, errors, _ = ri.guard_decision(
            "1.5.1", "1.5.0", ["1.5.x"], {"1.5.x"}, {"1.5.x": None}
        )
        self.assertFalse(allowed)
        self.assertIn("1.5.x", errors[0])

    def test_neither_patch_nor_open_milestone_blocks(self) -> None:
        allowed, errors, _ = ri.guard_decision("1.6.0", "1.5.3", [], set(), {})
        self.assertFalse(allowed)
        self.assertIn("neither the next patch nor an open milestone", errors[0])

    def test_patch_milestone_title_opens_its_patch_releases(self) -> None:
        self.assertTrue(ri.guard_allows("1.5.4", "1.5.0", milestones("1.5.x")))
        self.assertFalse(ri.guard_allows("1.6.0", "1.5.0", milestones("1.5.x")))


class MilestoneRuleGuardTest(unittest.TestCase):
    """run_guard end to end with a faked API, as ``test_blocked_release_opens_issue`` does."""

    def run_guard(
        self,
        merged: list[str],
        rows: list[dict[str, Any]],
        *,
        next_version: str = "1.5.1",
        last: str = "1.5.0",
        env: dict[str, str] | None = None,
        broken_issues: bool = False,
        merges_fn: Any = None,
    ) -> tuple[int, str, list[Any], str]:
        calls: list[Any] = []

        def fake_request(method: str, url: str, body: Any = None) -> Any:
            calls.append((method, url, body))
            if "/milestones" in url:
                return [{"title": "1.5.x", "number": 12}, {"title": "1.6.0", "number": 13}]
            if method == "GET" and "milestone=" in url:
                if broken_issues:
                    raise ri.urllib.error.URLError("down")
                page = int(url.rsplit("page=", 1)[1])
                return rows[(page - 1) * 100 : page * 100]
            return [] if method == "GET" else {"number": 99}

        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary.md"
            summary.write_text("")
            with (
                mock.patch.object(ri, "_request", fake_request),
                mock.patch.object(ri, "provenance_violation", lambda *a, **k: None),
                mock.patch.object(ri, "milestone_merges", merges_fn or (lambda *a, **k: merged)),
                mock.patch.dict(
                    os.environ,
                    {"DRY_RUN": "false", "GITHUB_STEP_SUMMARY": str(summary), **(env or {})},
                ),
                redirect_stdout(out),
            ):
                code = ri.main(["guard", "--repo", "o/r", "--next", next_version, "--last", last])
            text = summary.read_text()
        return code, out.getvalue(), calls, text

    def test_range_passed_to_milestone_merges(self) -> None:
        for last, expected in (("1.5.0", "v1.5.0..HEAD"), ("", "HEAD")):
            seen: list[str] = []

            def spy(rev_range: str, *a: Any, **k: Any) -> list[str]:
                seen.append(rev_range)
                return []

            self.run_guard(
                ["1.5.x"], [], last=last, next_version="1.5.1" if last else "1.6.0", merges_fn=spy
            )
            self.assertEqual(seen, [expected])

    def test_fix_only_release_ignores_open_milestone(self) -> None:
        # The range holds a Dependabot commit and a fix, but no milestone merge.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            for args in (
                ["init", "-q", "-b", "main"],
                ["config", "user.name", "T"],
                ["config", "user.email", "t@example.invalid"],
                ["config", "commit.gpgsign", "false"],
                ["commit", "-q", "--allow-empty", "-m", "chore: seed"],
                ["tag", "v1.5.0"],
                ["commit", "-q", "--allow-empty", "-m", "chore(deps): bump x"],
                ["commit", "-q", "--allow-empty", "-m", "fix: y"],
            ):
                subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
            calls: list[Any] = []

            def fake_request(method: str, url: str, body: Any = None) -> Any:
                calls.append(url)
                return [{"title": "1.5.x", "number": 12}] if "/milestones" in url else []

            out = io.StringIO()
            with (
                mock.patch.object(ri, "_request", fake_request),
                mock.patch.object(ri, "provenance_violation", lambda *a, **k: None),
                mock.patch.object(ri, "REPO_ROOT", repo),
                redirect_stdout(out),
            ):
                code = ri.main(["guard", "--repo", "o/r", "--next", "1.5.1", "--last", "1.5.0"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertFalse([u for u in calls if "milestone=" in u], calls)

    def test_milestone_merge_with_open_issue_blocks(self) -> None:
        code, out, calls, _ = self.run_guard(["1.5.x"], [issue(7), issue(3)])
        self.assertEqual(code, 1)
        self.assertIn("#3, #7", out)
        posts = [c for c in calls if c[0] == "POST"]
        self.assertEqual(len(posts), 1)
        self.assertIn("#3, #7", posts[0][2]["body"])

    def test_milestone_merge_with_open_issue_dry_run_opens_no_issue(self) -> None:
        code, _, calls, _ = self.run_guard(["1.5.x"], [issue(7)], env={"DRY_RUN": "true"})
        self.assertEqual(code, 1)
        self.assertFalse([c for c in calls if c[0] == "POST"])

    def test_milestone_merge_with_empty_milestone_allows(self) -> None:
        code, _, calls, _ = self.run_guard(["1.5.x"], [])
        self.assertEqual(code, 0)
        self.assertFalse([c for c in calls if c[0] == "POST"])

    def test_milestone_merge_with_waived_issue_allows_with_warning(self) -> None:
        code, out, _, summary = self.run_guard(["1.5.x"], [issue(150, ri.WAIVER_LABEL)])
        self.assertEqual(code, 0)
        self.assertIn("::warning::release proceeds with waived issues: #150", out)
        self.assertIn("#150", summary)

    def test_waived_and_unwaived_blocks(self) -> None:
        code, out, _, _ = self.run_guard(["1.5.x"], [issue(150, ri.WAIVER_LABEL), issue(9)])
        self.assertEqual(code, 1)
        self.assertIn("#9", out)
        self.assertNotIn("#150", out)

    def test_merged_milestone_title_must_match_version(self) -> None:
        code, out, _, _ = self.run_guard(["1.5.x"], [], next_version="1.6.0", last="1.5.3")
        self.assertEqual(code, 1)
        self.assertIn("1.5.x", out)

    def test_api_error_blocks_release(self) -> None:
        code, out, _, _ = self.run_guard(["1.5.x"], [], broken_issues=True)
        self.assertEqual(code, 1)
        self.assertIn("refusing to release", out)

    def test_git_error_reading_milestone_merges_blocks_release(self) -> None:
        def broken(*a: Any, **k: Any) -> list[str]:
            raise subprocess.CalledProcessError(128, ["git", "log"])

        out = io.StringIO()
        with (
            mock.patch.object(ri, "_request", lambda *a, **k: [{"title": "1.5.x", "number": 12}]),
            mock.patch.object(ri, "provenance_violation", lambda *a, **k: None),
            mock.patch.object(ri, "milestone_merges", broken),
            redirect_stdout(out),
        ):
            code = ri.main(["guard", "--repo", "o/r", "--next", "1.5.1", "--last", "1.5.0"])
        self.assertEqual(code, 1)
        self.assertIn("refusing to release", out.getvalue())


class MilestonePaginationTest(unittest.TestCase):
    def test_all_pages_are_read(self) -> None:
        pages = {1: [{"title": str(i)} for i in range(100)], 2: [{"title": "1.5.0"}]}

        def get(url: str) -> Any:
            page = int(url.rsplit("page=", 1)[1])
            return pages.get(page, [])

        titles = ri.open_milestones("o/r", get=get)
        self.assertIn("1.5.0", titles)
        self.assertEqual(len(titles), 101)


class OutputTest(unittest.TestCase):
    def test_annotation_escapes_newlines(self) -> None:
        self.assertEqual(ri.annotation("error", "a%b\nc"), "::error::a%25b%0Ac")

    def test_markdown_cells_escape_pipes(self) -> None:
        table = ri.summary_table([ri.Entry("abc1234", "feat: a | b `c`", "minor")])
        self.assertIn("feat: a \\| b 'c'", table)


# --------------------------------------------------------------------------- highlights (#408)

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "scripts" / "fixtures" / "release-notes-valid.md"


def item(n: int, ref: str = "") -> str:
    ref = ref or f"([#{n}](https://github.com/strausmann/labelyard/issues/{n}))"
    return f"- **Item {n}.** Something the user gets. {ref}"


def notes(
    *,
    summary: str = "Labelyard 9.9.0 is a sample release.",
    items: int = 5,
    after: str = "",
    before_highlights: str = "",
) -> str:
    parts = [summary, ""] if summary else []
    if before_highlights:
        parts += [before_highlights, ""]
    parts += ["### Highlights", ""] + [item(n) for n in range(1, items + 1)]
    if after:
        parts += ["", after]
    return "\n".join(parts) + "\n"


class ValidateHighlightsTest(unittest.TestCase):
    def test_template_passes_its_own_validator(self) -> None:
        text = (ROOT / "release-notes" / "TEMPLATE.md").read_text(encoding="utf-8")
        self.assertEqual(ri.validate_highlights(text, template=True), [])

    def test_template_fails_as_a_version_file(self) -> None:
        text = (ROOT / "release-notes" / "TEMPLATE.md").read_text(encoding="utf-8")
        self.assertEqual(
            ri.validate_highlights(text, template=False), ["highlights_count (1, expected 4–7)"]
        )

    def test_released_1_6_0_and_1_7_0_pass(self) -> None:
        for version in ("1.6.0", "1.7.0"):
            text = (ROOT / "release-notes" / f"{version}.md").read_text(encoding="utf-8")
            self.assertEqual(ri.validate_highlights(text), [], version)

    def test_valid_fixture_passes(self) -> None:
        self.assertEqual(ri.validate_highlights(FIXTURE.read_text(encoding="utf-8")), [])

    def test_refuses_missing_summary(self) -> None:
        self.assertEqual(ri.validate_highlights(notes(summary="")), ["no_summary"])

    def test_refuses_missing_highlights(self) -> None:
        text = "A summary.\n\n### Upgrade notes\n\n- **x.** y\n"
        self.assertEqual(ri.validate_highlights(text), ["highlights_missing"])

    def test_refuses_highlights_not_first(self) -> None:
        text = notes(before_highlights="### Upgrade notes\n\n- **x.** y")
        reasons = ri.validate_highlights(text)
        self.assertIn("highlights_not_first", reasons)

    def test_refuses_three_items(self) -> None:
        self.assertEqual(
            ri.validate_highlights(notes(items=3)), ["highlights_count (3, expected 4–7)"]
        )

    def test_refuses_eight_items(self) -> None:
        self.assertEqual(
            ri.validate_highlights(notes(items=8)), ["highlights_count (8, expected 4–7)"]
        )

    def test_refuses_item_without_issue(self) -> None:
        text = notes().replace(item(3), "- **Item 3.** No issue named here.")
        self.assertEqual(ri.validate_highlights(text), ["highlight_without_issue (item 3)"])

    def test_accepts_full_issue_url(self) -> None:
        text = notes().replace(
            item(2), item(2, "(https://github.com/strausmann/labelyard/issues/2)")
        )
        self.assertEqual(ri.validate_highlights(text), [])
        other = notes().replace(item(2), item(2, "(https://github.com/other/repo/issues/2)"))
        self.assertEqual(ri.validate_highlights(other), ["highlight_without_issue (item 2)"])

    def test_image_after_the_list_is_not_an_item(self) -> None:
        image = "![Sample](https://raw.githubusercontent.com/strausmann/labelyard/main/x.png)"
        text = notes(items=7).replace(item(7), item(7) + "\n\n" + image)
        self.assertEqual(ri.validate_highlights(text), [])

    def test_refuses_sections_out_of_order(self) -> None:
        text = notes(after="### Thanks\n\n- @a for b\n\n### Upgrade notes\n\n- **x.** y")
        self.assertEqual(ri.validate_highlights(text), ["section_order (### Upgrade notes)"])

    def test_refuses_repeated_section(self) -> None:
        text = notes(after="### Thanks\n\n- @a for b\n\n### Thanks\n\n- @c for d")
        self.assertEqual(ri.validate_highlights(text), ["section_repeated (### Thanks)"])

    def test_refuses_unknown_heading(self) -> None:
        text = notes(after="## Something else\n\nText.")
        self.assertEqual(ri.validate_highlights(text), ["heading_not_allowed (## Something else)"])

    def test_refuses_heading_with_other_text(self) -> None:
        text = notes(after="### Upgrade Notes\n\n- **x.** y")
        self.assertEqual(ri.validate_highlights(text), ["heading_not_allowed (### Upgrade Notes)"])

    def test_accepts_hash_line_in_code_fence(self) -> None:
        text = notes(after="### Upgrade notes\n\n```bash\n# not a heading\n## nor this\n```")
        self.assertEqual(ri.validate_highlights(text), [])

    def test_heading_inside_a_comment_is_ignored(self) -> None:
        text = notes(after="<!--\n## A heading in a comment\n### Highlights\n-->")
        self.assertEqual(ri.validate_highlights(text), [])

    def test_fenced_list_line_is_not_an_item(self) -> None:
        text = notes(items=3).replace(item(3), item(3) + "\n\n```text\n- not an item (#9)\n```")
        self.assertEqual(ri.validate_highlights(text), ["highlights_count (3, expected 4–7)"])

    def test_closing_fence_with_info_string_does_not_close(self) -> None:
        # CommonMark: a closing fence carries no info string, so "```python" is content.
        text = notes(after="### Upgrade notes\n\n```bash\n```python\n# y\n```")
        self.assertEqual(ri.validate_highlights(text), [])

    def test_shorter_fence_does_not_close(self) -> None:
        text = notes(after="### Upgrade notes\n\n````\n```\n# y\n````")
        self.assertEqual(ri.validate_highlights(text), [])

    def test_refuses_setext_heading(self) -> None:
        for underline, heading in (("-----", "## Other"), ("===", "# Other")):
            text = notes(after=f"Other\n{underline}\n\nText.")
            self.assertEqual(
                ri.validate_highlights(text), [f"heading_not_allowed ({heading})"], underline
            )

    def test_setext_heading_before_highlights_is_not_a_summary(self) -> None:
        text = "Title\n=====\n\n" + notes(summary="")
        self.assertEqual(
            ri.validate_highlights(text),
            ["no_summary", "highlights_not_first", "heading_not_allowed (# Title)"],
        )

    def test_thematic_break_is_not_a_heading(self) -> None:
        for after in (
            "### Thanks\n\n- @a for b\n\n---\n\nMore text.",
            "### Thanks\n\n- @a for b\n---",
            "### Thanks\n\n---",
            "### Thanks\n\n- @a for b\n  and c\n---",
            "### Thanks\n\n- @a for b\nand c\n---",
        ):
            self.assertEqual(ri.validate_highlights(notes(after=after)), [], after)

    def test_refuses_licence_marker_comment(self) -> None:
        text = notes(after=ri.LICENCE_MARKER)
        self.assertEqual(ri.validate_highlights(text), ["licence_marker"])

    def test_refuses_a_licence_marker_split_by_another_comment(self) -> None:
        """Audit run 31, R31-4: one pass of comment removal turned this into the marker."""
        split = "<!-<!-- x -->- labelyard:licence-changes -->"
        self.assertIn("licence_marker", ri.validate_highlights(notes(after=split)))
        self.assertNotIn(ri.LICENCE_MARKER, ri.strip_comments(notes(after=split)))

    def test_strip_comments_leaves_no_comment_that_nested_ones_build(self) -> None:
        for text in (
            "a <!-<!-- x -->- y --> b",
            "a <!<!-- x -->-- y --> b",
            "a <!-<!-<!-- x -->- y -->- z --> b",
        ):
            self.assertNotIn("<!--", ri.strip_comments(text), text)

    def test_refuses_a_construct_that_swallows_the_text_after_it(self) -> None:
        """Review of #471: the notes and the licence section follow the highlights, so an
        unclosed fence, comment or HTML element would turn them into code or hide them."""
        for after, reason in (
            ("```\ncode", "unclosed_fence"),
            ("~~~python\ncode", "unclosed_fence"),
            ("````\ncode\n```", "unclosed_fence"),  # a shorter fence does not close it
            ("<!-- open", "unclosed_comment"),
            ("Text <!-- open\nmore", "unclosed_comment"),
            ("<div>\n~~~\n<!-- open\n~~~\n</div>", "unclosed_comment"),
            # A fence inside a list item or quote ends with its container, so the scan cannot
            # pair fences across it; only fences at the start of a line are allowed.
            (
                "### Upgrade notes\n\n- Example:\n  ```\n  code\n\nOutside the list.\n\n```\ntext",
                "fence_not_at_line_start",
            ),
            ("> ```\n> code", "fence_not_at_line_start"),
            ("- ```\n  code", "fence_not_at_line_start"),
            ("1. ~~~\n   code", "fence_not_at_line_start"),
            ("   ```\n   code\n   ```", "fence_not_at_line_start"),
            # The other HTML blocks that run to their own end marker (CommonMark types 3 to 5).
            ("<?php open", "raw_html (<?)"),
            ("<![CDATA[ open", "raw_html (<!)"),
            ("<!DOCTYPE html", "raw_html (<!)"),
        ):
            self.assertTrue(
                any(
                    r == reason
                    or r.startswith(f"{reason} (")
                    or r.startswith(f"{reason[:-1]}, line")
                    for r in ri.validate_highlights(notes(after=after))
                ),
                after,
            )

    def test_names_the_line_of_an_unclosed_construct(self) -> None:
        """Each reason says where, as the 1-based line in the release-note FILE, also when
        comments above it were removed before the check."""
        head = notes()  # 9 lines (summary, blank, heading, blank, 5 items); line 10 stays blank
        cases = (
            ("```\ncode", "unclosed_fence (line 11)"),
            ("> ```\n> code", "fence_not_at_line_start (line 11)"),
            ("<!-- open", "unclosed_comment (line 11)"),
            (
                "Text\n\n\nmore <details>",
                "raw_html (<details>, line 14, write &lt; for a literal <)",
            ),
            ("<?php", "raw_html (<?, line 11, write &lt; for a literal <)"),
            ("<!DOCTYPE html", "raw_html (<!, line 11, write &lt; for a literal <)"),
            # A comment above the construct shifts the checked text, not the line in the file.
            ("<!-- one\ntwo\nthree -->\n```\ncode", "unclosed_fence (line 14)"),
        )
        for after, reason in cases:
            self.assertIn(reason, ri.validate_highlights(f"{head}\n{after}"), after)

    def test_raw_html_reason_hints_at_the_entity(self) -> None:
        reasons = ri.validate_highlights(notes(after="<details>"))
        self.assertIn("raw_html (<details>, line 11, write &lt; for a literal <)", reasons)

    def test_names_a_tag_once_at_its_first_line(self) -> None:
        reasons = ri.validate_highlights(notes(after="<br>\n\n<br>"))
        self.assertEqual(
            [r for r in reasons if "<br>" in r],
            ["raw_html (<br>, line 11, write &lt; for a literal <)"],
        )

    def test_refuses_raw_html(self) -> None:
        """Review of #474: whether an element stays open depends on HTML blocks, code spans,
        fences inside HTML and the slash rules of HTML; four review rounds found a way past
        every reading of them. The highlights are Markdown, so raw HTML is refused outright,
        wherever it stands. A tag is shown as ``&lt;details&gt;``."""
        for after, tag in (
            ("<details>\n<summary>More</summary>\n\nShown on click.\n\n</details>", "<details>"),
            ("<details>\n\nUse `</details>` as the closing tag.", "<details>"),
            ("<div>\n```\n</div>\n\n```\ntext", "<div>"),
            ('<details title="Size < 10">\n\nHidden.', "<details>"),
            ("<details />", "<details>"),
            ("Some </details> text.", "</details>"),
            ("Line one<br>line two.", "<br>"),
            ('<svg viewBox="0 0 1 1" />', "<svg>"),
            ("Inline `<details>` too.", "<details>"),
            ("```\ncode with <details>\n```", "<details>"),
            ("    <pre>", "<pre>"),
            # An HTML block starts at "<pre" and whitespace or the line end; no ">" is needed.
            ("<pre", "<pre>"),
            ('<pre class="unfinished', "<pre>"),
            ("</details", "</details>"),
        ):
            found = ri.validate_highlights(notes(after=after))
            self.assertTrue(any(r.startswith(f"raw_html ({tag}, line ") for r in found), after)

    def test_accepts_closed_fences_and_text_that_only_looks_like_html(self) -> None:
        for after in (
            "```\nplain code\n```",
            "~~~\nplain code\n~~~",
            "````\nA fence ``` inside a longer one\n````",
            "A sentence that names ``` in passing.",
            "A link <https://labelyard.app> and an entity &lt;details&gt; stay text.",
            "Sizes 3 < 5 and 7 > 2, an arrow -> and a heart <3.",
            "![Screenshot](https://raw.githubusercontent.com/o/r/main/x.png)",
        ):
            self.assertEqual(ri.validate_highlights(notes(after=after)), [], after)

    def test_the_template_has_no_unclosed_construct(self) -> None:
        text = (ri.REPO_ROOT / ri.TEMPLATE_NOTES).read_text(encoding="utf-8")
        self.assertEqual(ri.validate_highlights(text, template=True), [])

    def test_refuses_licence_changes_heading(self) -> None:
        text = notes(after="## Licence changes\n\nSomething.")
        self.assertIn("licence_marker", ri.validate_highlights(text))

    def test_refuses_empty_file(self) -> None:
        for text in ("", "  \n\t\n"):
            self.assertEqual(ri.validate_highlights(text), ["empty"])

    def test_reports_several_reasons_at_once(self) -> None:
        text = notes(summary="", items=3, after="#### Extra\n\n" + ri.LICENCE_MARKER)
        self.assertEqual(
            ri.validate_highlights(text),
            [
                "no_summary",
                "highlights_count (3, expected 4–7)",
                "heading_not_allowed (#### Extra)",
                "licence_marker",
            ],
        )


class HighlightsCommandTest(unittest.TestCase):
    def run_highlights(self, version: str, files: dict[str, str]) -> tuple[int, str, str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "release-notes").mkdir()
            for name, text in files.items():
                (root / "release-notes" / name).write_text(text, encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with (
                mock.patch.object(ri, "REPO_ROOT", root),
                redirect_stdout(out),
                mock.patch.object(sys, "stderr", err),
            ):
                code = ri.main(["highlights", "--next", version])
        return code, out.getvalue(), err.getvalue()

    def test_highlights_prints_valid_file_without_comments_then_blank_line(self) -> None:
        text = "<!-- a comment -->\n" + notes(after="<!--\nmore\n-->\n### Thanks\n\n- @a for b")
        code, out, err = self.run_highlights("1.8.0", {"1.8.0.md": text})
        self.assertEqual(code, 0, err)
        self.assertNotIn("<!--", out)
        self.assertNotIn("more", out)
        self.assertTrue(out.startswith("Labelyard 9.9.0 is a sample release.\n\n### Highlights"))
        self.assertTrue(out.endswith("- @a for b\n\n"), repr(out))
        self.assertNotIn("\n\n\n", out)

    def test_highlights_prints_nothing_when_missing(self) -> None:
        self.assertEqual(self.run_highlights("1.8.0", {}), (0, "", ""))

    def test_highlights_exits_1_on_invalid_file(self) -> None:
        code, out, err = self.run_highlights("1.8.0", {"1.8.0.md": notes(items=3)})
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("release-notes/1.8.0.md: highlights_count (3, expected 4–7)", err)

    def test_highlights_refuses_a_malformed_version(self) -> None:
        for version in ("1.8", "../1.8.0"):
            code, out, err = self.run_highlights(version, {"1.8.0.md": notes()})
            self.assertNotEqual(code, 0, version)
            self.assertEqual(out, "")
            self.assertIn("not a release version", err)


class HighlightsGuardTest(unittest.TestCase):
    def decide(self, version: str, highlights: str | None) -> tuple[bool, list[str]]:
        allowed, errors, _ = ri.guard_decision(
            version, "1.7.3", [], {"1.8.0", "2.0.0", "1.7.x"}, {}, highlights=highlights
        )
        return allowed, errors

    def test_guard_refuses_minor_without_file(self) -> None:
        self.assertEqual(
            self.decide("1.8.0", None),
            (False, ["release blocked: release-notes/1.8.0.md is missing"]),
        )

    def test_guard_refuses_major_without_file(self) -> None:
        self.assertEqual(
            self.decide("2.0.0", None),
            (False, ["release blocked: release-notes/2.0.0.md is missing"]),
        )

    def test_guard_refuses_invalid_file_one_line_per_reason(self) -> None:
        allowed, errors = self.decide("1.8.0", notes(summary="", items=3))
        self.assertFalse(allowed)
        self.assertEqual(
            errors,
            [
                "release blocked: release-notes/1.8.0.md: no_summary",
                "release blocked: release-notes/1.8.0.md: highlights_count (3, expected 4–7)",
            ],
        )

    def test_guard_passes_minor_with_valid_file(self) -> None:
        self.assertEqual(self.decide("1.8.0", notes()), (True, []))

    def test_guard_passes_patch_without_file(self) -> None:
        self.assertEqual(self.decide("1.7.4", None), (True, []))

    def test_guard_validates_patch_with_file(self) -> None:
        self.assertEqual(
            self.decide("1.7.4", notes(items=3)),
            (
                False,
                ["release blocked: release-notes/1.7.4.md: highlights_count (3, expected 4–7)"],
            ),
        )

    def test_run_guard_reads_the_file(self) -> None:
        def fake_request(method: str, url: str, body: Any = None) -> Any:
            if "/milestones" in url:
                return [{"title": "1.8.0", "number": 3}]
            return [] if method == "GET" else {"number": 99}

        for files, expected in (({}, 1), ({"1.8.0.md": notes()}, 0)):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "release-notes").mkdir()
                for name, text in files.items():
                    (root / "release-notes" / name).write_text(text, encoding="utf-8")
                out = io.StringIO()
                with (
                    mock.patch.object(ri, "_request", fake_request),
                    mock.patch.object(ri, "provenance_violation", lambda *a, **k: None),
                    mock.patch.object(ri, "milestone_merges", lambda *a, **k: []),
                    mock.patch.object(ri, "REPO_ROOT", root),
                    mock.patch.dict(os.environ, {"DRY_RUN": "true"}),
                    redirect_stdout(out),
                ):
                    code = ri.main(["guard", "--repo", "o/r", "--next", "1.8.0", "--last", "1.7.3"])
            self.assertEqual(code, expected, out.getvalue())
            if expected:
                self.assertIn("release-notes/1.8.0.md is missing", out.getvalue())


class HighlightsCheckTest(TempRepoCase):
    """``check`` reads the PR's release-notes changes from a real repository."""

    def setUp(self) -> None:
        super().setUp()
        self.git("tag", "v1.7.0")
        self.base = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "milestone/1.8.0")
        self.commit("feat(ui): a feature")

    def write(self, path: str, text: str) -> None:
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        self.git("add", path)
        self.git("commit", "-q", "-m", f"docs: {path}")

    def check(self, head_ref: str, base_ref: str = "main", *extra: str) -> tuple[int, str]:
        head = self.git("rev-parse", "HEAD")
        out = io.StringIO()
        with (
            mock.patch.object(ri, "REPO_ROOT", self.repo),
            mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}),
            redirect_stdout(out),
        ):
            code = ri.main(
                [
                    "check",
                    "--highlights-only",
                    "--repo",
                    "o/r",
                    "--title",
                    "anything",
                    "--head-ref",
                    head_ref,
                    "--head-repo",
                    "o/r",
                    "--base-repo",
                    "o/r",
                    "--base-ref",
                    base_ref,
                    "--base-sha",
                    self.base,
                    "--head-sha",
                    head,
                    *extra,
                ]
            )
        return code, out.getvalue()

    def test_full_check_leaves_release_notes_to_the_release_notes_job(self) -> None:
        # Spec 9.8: the version check of PRs into main stays unchanged; only the
        # release-notes job (--highlights-only) reports a missing or invalid file.
        head = self.git("rev-parse", "HEAD")
        out = io.StringIO()
        with (
            mock.patch.object(ri, "REPO_ROOT", self.repo),
            mock.patch.object(ri, "open_milestones", lambda *a, **k: {"1.8.0"}),
            mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}),
            redirect_stdout(out),
        ):
            code = ri.main(
                [
                    "check",
                    "--repo", "o/r",
                    "--title", "anything",
                    "--head-ref", "milestone/1.8.0",
                    "--head-repo", "o/r",
                    "--base-repo", "o/r",
                    "--base-ref", "main",
                    "--base-sha", self.base,
                    "--head-sha", head,
                ]
            )  # fmt: skip
        self.assertEqual(code, 0, out.getvalue())
        self.assertNotIn("release-notes", out.getvalue())
        self.assertEqual(self.check("milestone/1.8.0")[0], 1)

    def test_check_reports_missing_file_on_milestone_pr(self) -> None:
        code, out = self.check("milestone/1.8.0")
        self.assertEqual(code, 1)
        self.assertIn("::error::release-notes/1.8.0.md is missing", out)

    def test_check_passes_milestone_pr_with_valid_file(self) -> None:
        self.write("release-notes/1.8.0.md", notes())
        code, out = self.check("milestone/1.8.0")
        self.assertEqual(code, 0, out)

    def test_check_validates_changed_release_notes_on_any_pr(self) -> None:
        self.write("release-notes/1.8.0.md", notes(items=3))
        code, out = self.check("docs/notes", "milestone/1.8.0")
        self.assertEqual(code, 1)
        self.assertIn("::error::release-notes/1.8.0.md: highlights_count (3, expected 4–7)", out)

    def test_check_validates_template_when_changed(self) -> None:
        self.write("release-notes/TEMPLATE.md", "No highlights here.\n")
        code, out = self.check("docs/template", "milestone/1.8.0")
        self.assertEqual(code, 1)
        self.assertIn("::error::release-notes/TEMPLATE.md: highlights_missing", out)
        self.write("release-notes/TEMPLATE.md", notes(items=1))
        self.assertEqual(self.check("docs/template", "milestone/1.8.0")[0], 0)

    def test_check_ignores_prs_without_release_notes_changes(self) -> None:
        self.write("docs/other.md", "### Not release notes\n")
        code, out = self.check("docs/other", "milestone/1.8.0")
        self.assertEqual(code, 0, out)

    def test_check_does_not_validate_release_notes_readme(self) -> None:
        self.write("release-notes/README.md", "# Release notes\n\nNot a version file.\n")
        code, out = self.check("docs/readme", "main")
        self.assertEqual(code, 0, out)


class ReleaseImpactWorkflowTest(unittest.TestCase):
    def test_release_impact_workflow_runs_release_notes_on_milestone_prs(self) -> None:
        import yaml  # only this test needs PyYAML; the runner's Python ships it

        wf = yaml.safe_load(
            (ROOT / ".github" / "workflows" / "release-impact.yml").read_text(encoding="utf-8")
        )
        on = wf.get("on", wf.get(True))
        self.assertEqual(on["pull_request"]["branches"], ["main", "milestone/**"])
        jobs = wf["jobs"]
        for name in ("tests", "release-impact"):
            self.assertEqual(jobs[name]["if"], "github.base_ref == 'main'", name)
        job = jobs["release-notes"]
        self.assertNotIn("if", job)
        self.assertEqual(job["permissions"], {"contents": "read"})
        checkout = job["steps"][0]
        self.assertTrue(checkout["uses"].startswith("actions/checkout@"))
        self.assertEqual(checkout["with"], {"fetch-depth": 0, "persist-credentials": False})
        run = job["steps"][1]
        self.assertIn("release_impact.py check", run["run"])
        self.assertIn("--highlights-only", run["run"])
        self.assertNotIn("${{", run["run"])
        for key in ("BASE_SHA", "HEAD_SHA", "BASE_REF", "HEAD_REF"):
            self.assertIn(key, run["env"])


if __name__ == "__main__":
    unittest.main()
