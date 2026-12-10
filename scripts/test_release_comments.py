# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for scripts/release_comments.py (pure logic, no network, no git)."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import release_comments  # noqa: E402

LABELS_FILE = Path(__file__).resolve().parent.parent / ".github" / "labels.yml"


class CommentTextTest(unittest.TestCase):
    def test_issue_comment_is_the_semantic_release_text(self) -> None:
        want = "\n\n".join(
            [
                ":tada: This issue has been resolved in version 1.9.0 :tada:",
                "The release is available on [GitHub release](https://example.invalid/r)",
                "Your **[semantic-release](https://github.com/semantic-release/semantic-release)**"
                " bot :package::rocket:",
            ]
        )
        self.assertEqual(
            want, release_comments.comment_body("issue", "1.9.0", "https://example.invalid/r")
        )

    def test_pr_comment_says_included(self) -> None:
        body = release_comments.comment_body("pr", "1.9.0", "https://example.invalid/r")
        self.assertEqual(":tada: This PR is included in version 1.9.0 :tada:", body.splitlines()[0])
        self.assertEqual(body.splitlines()[0], release_comments.first_line("pr", "1.9.0"))

    def test_already_commented_sees_a_hand_posted_comment(self) -> None:
        first = release_comments.first_line("issue", "1.9.0")
        self.assertTrue(
            release_comments.already_commented(
                [{"user": {"login": "someone"}, "body": first + "\n\nmore"}], "issue", "1.9.0"
            )
        )
        old = release_comments.first_line("issue", "1.8.0")
        self.assertFalse(release_comments.already_commented([{"body": old}], "issue", "1.9.0"))
        self.assertFalse(
            release_comments.already_commented([{"body": "intro\n" + first}], "issue", "1.9.0")
        )
        self.assertFalse(release_comments.already_commented([], "issue", "1.9.0"))


class DeliveredTest(unittest.TestCase):
    def test_not_planned_duplicate_and_wontfix_are_not_delivered(self) -> None:
        for reason in ("not_planned", "duplicate"):
            self.assertFalse(release_comments.is_delivered({"state_reason": reason, "labels": []}))
        for name in ("status:wontfix", "status:duplicate"):
            self.assertFalse(
                release_comments.is_delivered(
                    {"state_reason": "completed", "labels": [{"name": name}]}
                )
            )
        self.assertTrue(release_comments.is_delivered({"state_reason": "completed", "labels": []}))
        self.assertTrue(release_comments.is_delivered({"state_reason": None, "labels": []}))
        self.assertFalse(release_comments.is_delivered({"pull_request": {}, "labels": []}))


class ReferencesTest(unittest.TestCase):
    def test_closing_references_reads_keywords_only(self) -> None:
        self.assertEqual(
            {12, 7, 3}, release_comments.closing_references("Closes #12, fixes: #7 and resolved #3")
        )
        for text in ("see #9", "Closes strausmann/other#5", "disclose #4"):
            self.assertEqual(set(), release_comments.closing_references(text), text)

    def test_pull_numbers_from_squash_and_merge_subjects(self) -> None:
        subjects = [
            "fix(x): y (#101)",
            "Merge pull request #7 from a/milestone/1.9.0",
            "chore: z",
        ]
        self.assertEqual([7, 101], release_comments.pull_numbers(subjects))

    def test_release_commit_is_not_scanned_for_closing_keywords(self) -> None:
        messages = [
            "chore(release): 1.9.0 [skip ci]\n\n# Release notes\n\nCloses #77",
            "Merge pull request #5 from strausmann/milestone/1.9.0\n\nCloses #78",
            "fix(x): y (#101)\n\nCloses #9",
        ]
        self.assertEqual({9}, release_comments.direct_closures(messages))


class TargetsTest(unittest.TestCase):
    def test_union_of_milestone_issues_and_direct_fix_closures(self) -> None:
        self.assertEqual(
            [("issue", 1), ("issue", 2), ("issue", 9)],
            release_comments.release_targets({1, 2}, {2, 9}, [101], has_milestone_merge=True),
        )
        self.assertEqual(
            [("issue", 2), ("issue", 9), ("pr", 101)],
            release_comments.release_targets(set(), {2, 9}, [101], has_milestone_merge=False),
        )

    def test_label_path_quotes_the_colon(self) -> None:
        self.assertEqual("status%3Areleased", release_comments.label_path("status:released"))


class LabelsManagedTest(unittest.TestCase):
    def test_every_label_the_release_comment_script_sets_is_managed(self) -> None:
        managed = set(re.findall(r'^- name: "([^"]+)"', LABELS_FILE.read_text(), re.M))
        for label in (release_comments.RELEASED_LABEL, release_comments.IMPLEMENTED_LABEL):
            self.assertIn(label, managed)


if __name__ == "__main__":
    unittest.main()
