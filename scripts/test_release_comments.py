# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for scripts/release_comments.py (pure logic, no network, no git)."""

import io
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
from pathlib import Path
from typing import Any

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


def http_error(code: int, headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://example.invalid/x", code, "x", headers or {}, None)  # type: ignore[arg-type]


class ScriptedRequest:
    """A fake ``request(method, url, body)``: answers from a queue, records every call."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, str, Any]] = []

    def __call__(self, method: str, url: str, body: Any = None) -> Any:
        self.calls.append((method, url, body))
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, BaseException):
            raise answer
        return answer


def make_api(*answers: Any) -> tuple[release_comments.Api, ScriptedRequest, list[float]]:
    request = ScriptedRequest(*answers)
    sleeps: list[float] = []
    return release_comments.Api("o/r", request=request, sleep=sleeps.append), request, sleeps


class ApiTest(unittest.TestCase):
    def test_get_builds_a_repo_url_with_the_query(self) -> None:
        api, request, _ = make_api({"ok": 1})
        self.assertEqual({"ok": 1}, api.get("issues/3", state="all"))
        method, url, _ = request.calls[0]
        self.assertEqual("GET", method)
        self.assertTrue(url.endswith("/repos/o/r/issues/3?state=all"), url)

    def test_get_all_follows_pages_until_a_short_one(self) -> None:
        full = [{"n": i} for i in range(100)]
        api, request, _ = make_api(full, [{"n": 100}])
        self.assertEqual(101, len(api.get_all("issues", state="closed")))
        self.assertIn("page=2", request.calls[1][1])

    def test_post_sends_the_body_and_returns_the_answer(self) -> None:
        api, request, _ = make_api({"id": 9})
        self.assertEqual({"id": 9}, api.post("issues/1/comments", {"body": "b"}))
        self.assertEqual(("POST", {"body": "b"}), (request.calls[0][0], request.calls[0][2]))

    def test_delete_is_false_on_404_and_true_otherwise(self) -> None:
        api, _, _ = make_api(http_error(404), [])
        self.assertFalse(api.delete("issues/1/labels/x"))
        self.assertTrue(api.delete("issues/1/labels/x"))

    def test_backend_errors_are_raised_not_swallowed(self) -> None:
        for code in (400, 422, 500, 502):
            api, request, sleeps = make_api(http_error(code))
            with self.assertRaises(urllib.error.HTTPError):
                api.post("issues/1/comments", {"body": "b"})
            self.assertEqual(1, len(request.calls), code)
            self.assertEqual([], sleeps)

    def test_delete_still_raises_on_other_errors(self) -> None:
        api, _, _ = make_api(http_error(500))
        with self.assertRaises(urllib.error.HTTPError):
            api.delete("issues/1/labels/x")

    def test_network_errors_are_raised_and_not_retried(self) -> None:
        api, request, _ = make_api(urllib.error.URLError("down"))
        with self.assertRaises(urllib.error.URLError):
            api.get("issues/1")
        self.assertEqual(1, len(request.calls))

    def test_secondary_rate_limit_waits_and_retries(self) -> None:
        api, request, sleeps = make_api(http_error(403, {"Retry-After": "2"}), {"id": 1})
        self.assertEqual({"id": 1}, api.post("issues/1/comments", {"body": "b"}))
        self.assertEqual([2.0], sleeps)
        self.assertEqual(2, len(request.calls))

    def test_429_is_retried_and_the_wait_is_capped(self) -> None:
        api, _, sleeps = make_api(http_error(429, {"Retry-After": "600"}), {"id": 1})
        api.post("issues/1/comments", {"body": "b"})
        self.assertEqual([60.0], sleeps)

    def test_the_fourth_consecutive_403_raises(self) -> None:
        api, request, sleeps = make_api(*[http_error(403, {"Retry-After": "1"}) for _ in range(4)])
        with self.assertRaises(urllib.error.HTTPError):
            api.post("issues/1/comments", {"body": "b"})
        self.assertEqual(4, len(request.calls))
        self.assertEqual([1.0, 1.0, 1.0], sleeps)

    def test_a_403_without_retry_after_is_a_permission_error(self) -> None:
        api, request, sleeps = make_api(http_error(403))
        with self.assertRaises(urllib.error.HTTPError):
            api.post("issues/1/comments", {"body": "b"})
        self.assertEqual(([], 1), (sleeps, len(request.calls)))

    def test_writes_are_spaced_one_second(self) -> None:
        api, _, sleeps = make_api({"id": 1}, {"id": 2}, {"id": 3})
        api.post("issues/1/comments", {"body": "a"})
        self.assertEqual([], sleeps)
        api.post("issues/2/comments", {"body": "b"})
        api.delete("issues/2/labels/x")
        self.assertEqual([release_comments.WRITE_GAP_SECONDS] * 2, sleeps)
        self.assertGreaterEqual(release_comments.WRITE_GAP_SECONDS, 1.0)

    def test_reads_are_not_spaced(self) -> None:
        api, _, sleeps = make_api({}, {})
        api.get("issues/1")
        api.get("issues/2")
        self.assertEqual([], sleeps)


class ReleaseUrlTest(unittest.TestCase):
    def test_published_release_returns_its_html_url(self) -> None:
        api, request, _ = make_api({"html_url": "https://example.invalid/r", "draft": False})
        self.assertEqual("https://example.invalid/r", release_comments.release_url(api, "1.9.0"))
        self.assertIn("/releases/tags/v1.9.0", request.calls[0][1])

    def test_a_404_means_not_published(self) -> None:
        api, _, _ = make_api(http_error(404))
        self.assertIsNone(release_comments.release_url(api, "1.9.0"))

    def test_a_payload_marked_draft_is_not_published(self) -> None:
        api, _, _ = make_api({"html_url": "https://example.invalid/r", "draft": True})
        self.assertIsNone(release_comments.release_url(api, "1.9.0"))

    def test_other_errors_are_raised(self) -> None:
        for error in (http_error(500), urllib.error.URLError("down")):
            api, _, _ = make_api(error)
            with self.assertRaises(urllib.error.URLError):
                release_comments.release_url(api, "1.9.0")


class PreviousTagTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, message: str) -> None:
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def test_returns_the_tag_before_the_release_tag(self) -> None:
        self.commit("chore: seed")
        self.git("tag", "v1.8.0")
        self.commit("fix: a")
        self.git("tag", "v1.8.1")
        self.commit("feat: b")
        self.git("tag", "v1.9.0")
        self.assertEqual("v1.8.1", release_comments.previous_tag("1.9.0", cwd=self.repo))

    def test_no_earlier_tag_fails_with_an_error_line(self) -> None:
        self.commit("chore: seed")
        self.git("tag", "v1.0.0")
        err = io.StringIO()
        with self.assertRaises(SystemExit) as caught, unittest.mock.patch("sys.stdout", err):
            release_comments.previous_tag("1.0.0", cwd=self.repo)
        self.assertNotEqual(0, caught.exception.code)
        self.assertTrue(err.getvalue().startswith("::error::"))


if __name__ == "__main__":
    unittest.main()
