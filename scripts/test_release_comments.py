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
import urllib.parse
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

    def test_already_commented_ignores_leading_blank_lines_and_crlf(self) -> None:
        first = release_comments.first_line("issue", "1.9.0")
        for body in ("\n" + first, "\n\n  " + first + "\n\nmore", first + "\r\n\r\nmore"):
            self.assertTrue(
                release_comments.already_commented([{"body": body}], "issue", "1.9.0"), repr(body)
            )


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
        for text in ("see #9", "Closes strausmann/other#5", "disclose #4", "Fix\n#12", "Closes:#7"):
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

    def test_network_errors_on_label_add_and_delete_are_raised(self) -> None:
        api, _, _ = make_api(urllib.error.URLError("down"))
        with self.assertRaises(urllib.error.URLError):
            api.post("issues/1/labels", {"labels": ["status:released"]})
        api, _, _ = make_api(urllib.error.URLError("down"))
        with self.assertRaises(urllib.error.URLError):
            api.delete("issues/1/labels/status%3Aimplemented")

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

    def test_release_candidate_tags_are_skipped(self) -> None:
        self.commit("chore: seed")
        self.git("tag", "v1.8.0")
        self.commit("fix: a (#1)")
        self.commit("feat: b")
        self.git("tag", "v1.9.0-rc.1")
        self.commit("fix: c")
        self.git("tag", "v1.9.0")
        self.assertEqual("v1.8.0", release_comments.previous_tag("1.9.0", cwd=self.repo))

    def test_no_earlier_tag_fails_with_an_error_line(self) -> None:
        self.commit("chore: seed")
        self.git("tag", "v1.0.0")
        err = io.StringIO()
        with self.assertRaises(SystemExit) as caught, unittest.mock.patch("sys.stdout", err):
            release_comments.previous_tag("1.0.0", cwd=self.repo)
        self.assertNotEqual(0, caught.exception.code)
        self.assertTrue(err.getvalue().startswith("::error::"))


class FakeApi:
    """An in-memory GitHub: serves issues, comments and milestones and records every write."""

    def __init__(self) -> None:
        self.issues: dict[int, dict[str, Any]] = {}
        self.comments: dict[int, list[str]] = {}
        self.pulls: dict[int, str] = {}
        self.milestones: list[dict[str, Any]] = []
        self.release: dict[str, Any] | None = {"html_url": "https://example.invalid/r"}
        self.label_exists = True
        self.fail_comment: set[int] = set()
        self.fail_label: set[int] = set()
        self.calls: list[tuple[str, str, Any]] = []

    def add_issue(
        self,
        number: int,
        *,
        milestone: int | None = None,
        state: str = "closed",
        reason: str | None = "completed",
        labels: tuple[str, ...] = (),
        title: str = "t",
        pull: bool = False,
    ) -> None:
        row: dict[str, Any] = {
            "number": number,
            "state": state,
            "state_reason": reason,
            "milestone": milestone,
            "title": title,
            "labels": list(labels),
        }
        if pull:
            row["pull_request"] = {}
        self.issues[number] = row

    def _row(self, number: int) -> dict[str, Any]:
        row = dict(self.issues[number])
        row["labels"] = [{"name": name} for name in row["labels"]]
        return row

    @property
    def writes(self) -> list[tuple[str, str, Any]]:
        return [call for call in self.calls if call[0] in ("POST", "DELETE")]

    def get(self, path: str, **query: Any) -> Any:
        self.calls.append(("GET", path, query))
        if path.startswith("releases/tags/"):
            if self.release is None:
                raise http_error(404)
            return self.release
        if path.startswith("labels/"):
            if not self.label_exists:
                raise http_error(404)
            return {"name": "status:released"}
        if path.startswith("pulls/"):
            number = int(path.split("/")[1])
            if number not in self.pulls:
                raise http_error(404)
            return {"number": number, "body": self.pulls[number]}
        if path.startswith("issues/"):
            number = int(path.split("/")[1])
            if number not in self.issues:
                raise http_error(404)
            return self._row(number)
        raise AssertionError(path)

    def get_all(self, path: str, **query: Any) -> list[Any]:
        self.calls.append(("GET", path, query))
        if path == "milestones":
            return list(self.milestones) if query.get("state") == "all" else []
        if path == "issues":
            return [
                self._row(n)
                for n, row in sorted(self.issues.items())
                if row["milestone"] == query["milestone"] and row["state"] == query["state"]
            ]
        if path.endswith("/comments"):
            number = int(path.split("/")[1])
            return [{"body": body} for body in self.comments.get(number, [])]
        raise AssertionError(path)

    def post(self, path: str, body: dict[str, Any]) -> Any:
        self.calls.append(("POST", path, body))
        number = int(path.split("/")[1])
        if path.endswith("/comments"):
            if number in self.fail_comment:
                self.fail_comment.discard(number)
                raise urllib.error.URLError("down")
            self.comments.setdefault(number, []).append(body["body"])
        elif path.endswith("/labels"):
            if number in self.fail_label:
                self.fail_label.discard(number)
                raise http_error(502)
            for name in body["labels"]:
                if name not in self.issues[number]["labels"]:
                    self.issues[number]["labels"].append(name)
        else:
            raise AssertionError(path)
        return {}

    def delete(self, path: str) -> bool:
        self.calls.append(("DELETE", path, None))
        number = int(path.split("/")[1])
        name = urllib.parse.unquote(path.split("/labels/")[1])
        labels = self.issues[number]["labels"]
        if name not in labels:
            return False
        labels.remove(name)
        return True


URL = "https://example.invalid/r"


class ApplyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.api = FakeApi()
        self.out = io.StringIO()
        patcher = unittest.mock.patch("sys.stdout", self.out)
        patcher.start()
        self.addCleanup(patcher.stop)

    def apply(self, targets: list[Any], dry_run: bool = False) -> release_comments.Result:
        return release_comments.apply(self.api, "1.9.0", URL, targets, dry_run=dry_run)  # type: ignore[arg-type]

    def comment_posts(self) -> list[int]:
        return [int(c[1].split("/")[1]) for c in self.api.writes if c[1].endswith("/comments")]

    def test_each_delivered_issue_gets_one_comment_and_the_label(self) -> None:
        for n in (1, 2, 3):
            self.api.add_issue(n, labels=("status:implemented",))
        result = self.apply([("issue", n) for n in (1, 2, 3)])
        want = release_comments.comment_body("issue", "1.9.0", URL)
        self.assertEqual([want] * 3, [c[2]["body"] for c in self.api.writes if "comments" in c[1]])
        self.assertEqual([1, 2, 3], result.commented)
        self.assertEqual([1, 2, 3], result.labelled)
        self.assertEqual([], result.errors)
        for n in (1, 2, 3):
            self.assertEqual(["status:released"], self.api.issues[n]["labels"])
        deletes = [c for c in self.api.writes if c[0] == "DELETE"]
        self.assertEqual(3, len(deletes))

    def test_a_pr_gets_the_included_text_and_the_label_but_no_delete(self) -> None:
        self.api.add_issue(101, pull=True, labels=("status:implemented",))
        self.apply([("pr", 101)])
        self.assertIn("This PR is included", self.api.comments[101][0])
        self.assertEqual([], [c for c in self.api.writes if c[0] == "DELETE"])

    def test_rerun_after_partial_failure_posts_no_second_comment(self) -> None:
        for n in (1, 2, 3):
            self.api.add_issue(n, labels=("status:implemented",))
        self.api.fail_comment.add(2)
        targets: list[Any] = [("issue", n) for n in (1, 2, 3)]
        first = self.apply(targets)
        self.assertEqual([2], [n for n, _ in first.errors])
        self.assertEqual([1, 3], first.commented)
        self.api.calls.clear()
        second = self.apply(targets)
        self.assertEqual([2], self.comment_posts())
        self.assertEqual([2], second.commented)
        self.assertEqual([1, 3], second.skipped)
        self.assertEqual([], second.errors)
        label_posts = [c[1] for c in self.api.writes if c[1].endswith("/labels")]
        self.assertEqual(["issues/2/labels"], label_posts)

    def test_issue_released_earlier_is_not_commented_again(self) -> None:
        # Fixed by a single fix on main and announced in 1.9.1; the 1.9.x milestone merge
        # (release 1.9.3) lists it again and must not claim it was resolved in 1.9.3.
        self.api.add_issue(6, labels=("status:released",))
        self.api.comments[6] = [release_comments.comment_body("issue", "1.9.1", URL)]
        result = self.apply([("issue", 6)])
        self.assertEqual([], self.comment_posts())
        self.assertEqual([], self.api.writes)
        self.assertEqual([6], result.released_earlier)
        self.assertEqual(([], [], []), (result.commented, result.skipped, result.labelled))

    def test_dry_run_reports_an_issue_released_earlier_as_skipped(self) -> None:
        self.api.add_issue(6, labels=("status:released",))
        result = self.apply([("issue", 6)], dry_run=True)
        self.assertEqual(
            ([], [], [6]),
            (result.planned_comments, result.planned_labels, result.released_earlier),
        )

    def test_comment_exists_but_label_call_failed_adds_the_label_without_a_comment(self) -> None:
        self.api.add_issue(4, labels=("status:implemented",))
        self.api.fail_label.add(4)
        first = self.apply([("issue", 4)])
        self.assertEqual([4], first.commented)
        self.assertEqual([4], [n for n, _ in first.errors])
        self.api.calls.clear()
        second = self.apply([("issue", 4)])
        self.assertEqual([], self.comment_posts())
        self.assertEqual([4], second.skipped)
        self.assertEqual([4], second.labelled)
        self.assertEqual(["status:released"], self.api.issues[4]["labels"])

    def test_a_present_label_is_not_added_again(self) -> None:
        self.api.add_issue(5, labels=("status:released",))
        self.api.comments[5] = [release_comments.comment_body("issue", "1.9.0", URL)]
        result = self.apply([("issue", 5)])
        self.assertEqual([], self.api.writes)
        self.assertEqual([5], result.skipped)
        self.assertEqual([], result.labelled)

    def test_missing_label_is_skipped_with_a_warning_and_never_created(self) -> None:
        self.api.label_exists = False
        self.api.add_issue(1, labels=("status:implemented",))
        result = self.apply([("issue", 1)])
        self.assertEqual([1], result.commented)
        self.assertEqual([], result.labelled)
        self.assertEqual([], [c for c in self.api.writes if "labels" in c[1]])
        self.assertIn("::warning::", self.out.getvalue())

    def test_dry_run_reads_only(self) -> None:
        for n in (1, 2):
            self.api.add_issue(n, labels=("status:implemented",))
        result = self.apply([("issue", 1), ("issue", 2)], dry_run=True)
        self.assertEqual([], self.api.writes)
        self.assertEqual(([], []), (result.commented, result.labelled))
        self.assertEqual(([1, 2], [1, 2]), (result.planned_comments, result.planned_labels))

    def test_dry_run_reports_an_existing_comment_as_skipped(self) -> None:
        self.api.add_issue(1, labels=("status:released",))
        self.api.comments[1] = [release_comments.comment_body("issue", "1.9.0", URL)]
        result = self.apply([("issue", 1)], dry_run=True)
        self.assertEqual(([], [], [1]), (result.commented, result.planned_comments, result.skipped))

    def test_network_error_on_label_add_is_recorded_and_the_loop_continues(self) -> None:
        for n in (1, 2):
            self.api.add_issue(n)
        original = self.api.post

        def flaky(path: str, body: dict[str, Any]) -> Any:
            if path == "issues/1/labels":
                raise urllib.error.URLError("down")
            return original(path, body)

        self.api.post = flaky  # type: ignore[method-assign]
        result = self.apply([("issue", 1), ("issue", 2)])
        self.assertEqual([(1, "URLError")], result.errors)
        self.assertEqual([2], result.labelled)

    def test_network_error_on_label_delete_is_recorded_and_the_loop_continues(self) -> None:
        for n in (1, 2):
            self.api.add_issue(n, labels=("status:implemented",))
        original = self.api.delete

        def flaky(path: str) -> bool:
            if path.startswith("issues/1/"):
                raise urllib.error.URLError("down")
            return original(path)

        self.api.delete = flaky  # type: ignore[method-assign]
        result = self.apply([("issue", 1), ("issue", 2)])
        self.assertEqual([(1, "URLError")], result.errors)
        self.assertEqual([1, 2], result.commented)
        self.assertEqual(["status:released"], self.api.issues[2]["labels"])

    def test_one_failing_target_does_not_stop_the_loop(self) -> None:
        for n in (1, 2):
            self.api.add_issue(n)
        self.api.fail_comment.add(1)
        result = self.apply([("issue", 1), ("issue", 2)])
        self.assertEqual([2], result.commented)
        self.assertEqual([1], [n for n, _ in result.errors])

    def test_backend_error_on_a_target_is_recorded_not_raised(self) -> None:
        self.api.add_issue(1)

        def boom(path: str, body: dict[str, Any]) -> Any:
            raise http_error(500)

        self.api.post = boom  # type: ignore[method-assign]
        result = self.apply([("issue", 1)])
        self.assertEqual([(1, "HTTP 500")], result.errors)

    def test_output_never_contains_an_issue_title(self) -> None:
        self.api.add_issue(1, title="::error::injected")
        self.api.add_issue(2, title="::error::injected")
        self.api.fail_comment.add(2)
        self.apply([("issue", 1), ("issue", 2)])
        self.assertNotIn("injected", self.out.getvalue())
        for line in self.out.getvalue().splitlines():
            self.assertRegex(line, r"^(release_comments: [a-z-]+ #\d+|::warning::.*)$")


class RepoCase(unittest.TestCase):
    """A fake GitHub plus a throw-away git repository with the history the fake describes."""

    def setUp(self) -> None:
        self.api = FakeApi()
        self.out = io.StringIO()
        patcher = unittest.mock.patch("sys.stdout", self.out)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.commit("chore: seed")
        self.git("tag", "v1.8.0")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, message: str) -> None:
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def milestone_merge(self, version: str = "1.9.0", number: int = 5) -> None:
        self.git("checkout", "-q", "-b", f"milestone/{version}")
        self.commit("feat: inside the milestone branch")
        self.git("checkout", "-q", "main")
        self.git(
            "merge",
            "-q",
            "--no-ff",
            f"milestone/{version}",
            "-m",
            f"Merge pull request #{number} from o/milestone/{version}",
        )

    def tag_release(self, version: str = "1.9.0") -> None:
        self.git("tag", f"v{version}")

    def milestone(self, title: str = "1.9.0", number: int = 3) -> None:
        self.api.milestones = [{"number": number, "title": title}]

    def run_main(self, *extra: str, version: str = "1.9.0") -> int:
        argv = ["--repo", "o/r", "--version", version, *extra]
        return release_comments.main(argv, api=self.api, cwd=self.repo)  # type: ignore[arg-type]

    def posted(self) -> list[int]:
        return [int(c[1].split("/")[1]) for c in self.api.writes if c[1].endswith("/comments")]


class DeliveredMainTest(RepoCase):
    def test_milestone_merge_and_a_direct_fix_in_one_range(self) -> None:
        self.milestone_merge()
        self.commit("fix: x (#101)")
        self.tag_release()
        self.milestone()
        self.api.add_issue(1, milestone=3)
        self.api.add_issue(2, milestone=3)
        self.api.add_issue(9)
        self.api.add_issue(101, pull=True)
        self.api.pulls[101] = "Closes #9"
        self.assertEqual(0, self.run_main())
        self.assertEqual([1, 2, 9], self.posted())

    def test_milestone_lookup_finds_a_closed_milestone(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.milestone()  # FakeApi serves milestones only under state=all
        self.api.add_issue(1, milestone=3)
        self.assertEqual(
            [("issue", 1)],
            release_comments.delivered(self.api, "1.9.0", "v1.8.0..v1.9.0", self.repo),
        )  # type: ignore[arg-type]

    def test_a_milestone_that_cannot_be_found_raises(self) -> None:
        self.milestone_merge()
        self.tag_release()
        with self.assertRaises(SystemExit):
            release_comments.delivered(self.api, "1.9.0", "v1.8.0..v1.9.0", self.repo)  # type: ignore[arg-type]
        self.assertIn("::error::", self.out.getvalue())

    def test_not_planned_issue_of_the_milestone_is_left_alone(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.milestone()
        self.api.add_issue(1, milestone=3, reason="completed")
        self.api.add_issue(2, milestone=3, reason="not_planned")
        self.api.add_issue(3, milestone=3, reason="duplicate")
        self.assertEqual(0, self.run_main())
        self.assertEqual([1], self.posted())

    def test_milestone_pull_request_rows_are_not_commented(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.milestone()
        self.api.add_issue(1, milestone=3)
        self.api.add_issue(60, milestone=3, pull=True)
        self.run_main()
        self.assertEqual([1], self.posted())

    def test_patch_release_without_milestone_merge_comments_prs_and_their_issues(self) -> None:
        self.commit("fix: x (#101)")
        self.git("tag", "v1.8.1")
        self.api.add_issue(90)
        self.api.add_issue(101, pull=True)
        self.api.pulls[101] = "Closes #90"
        self.assertEqual(0, self.run_main(version="1.8.1"))
        self.assertEqual([90, 101], self.posted())
        self.assertIn("has been resolved", self.api.comments[90][0])
        self.assertIn("This PR is included", self.api.comments[101][0])

    def test_a_reference_to_an_open_or_unknown_issue_is_dropped(self) -> None:
        self.commit("fix: x (#101)")
        self.git("tag", "v1.8.1")
        self.api.add_issue(101, pull=True)
        self.api.add_issue(90, state="open", reason=None)
        self.api.pulls[101] = "Closes #90, fixes #91"
        self.assertEqual(
            [("pr", 101)],
            release_comments.delivered(self.api, "1.8.1", "v1.8.0..v1.8.1", self.repo),  # type: ignore[arg-type]
        )

    def test_reverted_fix_is_not_delivered(self) -> None:
        self.commit("fix: a (#101)\n\nCloses #90")
        sha = self.git("rev-parse", "HEAD")
        self.commit(f'Revert "fix: a (#101)"\n\nThis reverts commit {sha}.')
        self.commit("fix: b (#102)")
        self.git("tag", "v1.8.1")
        self.api.add_issue(90)
        self.api.add_issue(101, pull=True)
        self.api.add_issue(102, pull=True)
        self.assertEqual(
            [("pr", 102)],
            release_comments.delivered(self.api, "1.8.1", "v1.8.0..v1.8.1", self.repo),  # type: ignore[arg-type]
        )

    def test_the_release_commit_body_is_not_scanned(self) -> None:
        self.commit("chore(release): 1.8.1 [skip ci]\n\nCloses #77")
        self.git("tag", "v1.8.1")
        self.api.add_issue(77)
        self.assertEqual(
            [],
            release_comments.delivered(self.api, "1.8.1", "v1.8.0..v1.8.1", self.repo),  # type: ignore[arg-type]
        )

    def test_more_than_max_targets_is_refused(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.milestone()
        for n in (1, 2, 3):
            self.api.add_issue(n, milestone=3)
        with unittest.mock.patch.object(release_comments, "MAX_TARGETS", 2):
            with self.assertRaises(SystemExit):
                release_comments.delivered(self.api, "1.9.0", "v1.8.0..v1.9.0", self.repo)  # type: ignore[arg-type]
        self.assertIn("::error::", self.out.getvalue())


class MainTest(RepoCase):
    def test_rerun_exit_codes_after_a_partial_failure(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.milestone()
        for n in (1, 2, 3):
            self.api.add_issue(n, milestone=3, labels=("status:implemented",))
        self.api.fail_comment.add(2)
        self.assertEqual(1, self.run_main())
        self.assertIn("::error::", self.out.getvalue())
        self.assertIn("#2", self.out.getvalue().split("::error::")[1])
        self.api.calls.clear()
        self.assertEqual(0, self.run_main())
        self.assertEqual([2], self.posted())

    def test_draft_release_writes_nothing(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.api.release = None  # the real draft behaviour: 404
        self.assertEqual(0, self.run_main())
        self.assertEqual([], self.api.writes)
        self.assertIn("::notice::", self.out.getvalue())

    def test_release_payload_marked_draft_writes_nothing(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.api.release = {"html_url": URL, "draft": True}
        self.assertEqual(0, self.run_main())
        self.assertEqual([], self.api.writes)
        self.assertIn("::notice::", self.out.getvalue())

    def test_zero_delivered_is_a_notice_not_a_failure(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.milestone()
        self.api.add_issue(1, milestone=3, reason="not_planned")
        self.assertEqual(0, self.run_main())
        self.assertEqual([], self.api.writes)
        self.assertIn("::notice::", self.out.getvalue())

    def test_a_patch_pr_without_a_linked_issue_still_gets_its_own_comment(self) -> None:
        # Task 2's release_targets rule: a range without a milestone merge comments its PRs.
        self.commit("fix: no linked issue (#101)")
        self.git("tag", "v1.8.1")
        self.api.add_issue(101, pull=True)
        self.api.pulls[101] = "No keyword here"
        self.assertEqual(0, self.run_main(version="1.8.1"))
        self.assertEqual([101], self.posted())

    def test_pre_release_version_is_skipped_before_any_call(self) -> None:
        self.assertEqual(0, self.run_main(version="1.9.0-rc.1"))
        self.assertEqual([], self.api.calls)
        self.assertIn("::notice::", self.out.getvalue())

    def test_missing_previous_tag_fails_instead_of_walking_all_history(self) -> None:
        self.git("tag", "v0.1.0")
        self.commit("fix: y (#1)")
        self.git("tag", "v0.1.1")
        self.git("tag", "-d", "v0.1.0")
        self.git("tag", "-d", "v1.8.0")
        with self.assertRaises(SystemExit):
            self.run_main(version="0.1.1")
        self.assertEqual([], self.api.writes)
        self.assertIn("::error::", self.out.getvalue())

    def test_dry_run_reads_only(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.milestone()
        for n in (1, 2, 3):
            self.api.add_issue(n, milestone=3, labels=("status:implemented",))
        self.assertEqual(0, self.run_main("--dry-run"))
        self.assertEqual([], self.api.writes)
        self.assertIn("release_comments: would-comment #1", self.out.getvalue())

    def test_invalid_arguments_are_rejected(self) -> None:
        for argv in (
            ["--repo", "no-slash", "--version", "1.9.0"],
            ["--repo", "o/r;x", "--version", "1.9.0"],
            ["--repo", "o/r\n", "--version", "1.9.0"],
            ["--repo", "o/r", "--version", "v1.9.0"],
            ["--repo", "o/r", "--version", "1.9"],
        ):
            with self.assertRaises(SystemExit) as caught:
                release_comments.main(argv, api=self.api, cwd=self.repo)  # type: ignore[arg-type]
            self.assertNotEqual(0, caught.exception.code, argv)
        self.assertEqual([], self.api.calls)

    def test_the_step_summary_is_written_when_the_variable_is_set(self) -> None:
        self.commit("fix: x (#101)")
        self.git("tag", "v1.8.1")
        self.api.add_issue(90)
        self.api.add_issue(101, pull=True)
        self.api.pulls[101] = "Closes #90"
        summary = self.repo / "summary.md"
        with unittest.mock.patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary)}):
            self.run_main(version="1.8.1")
        text = summary.read_text()
        self.assertIn("#90", text)
        self.assertIn("#101", text)

    def test_dry_run_summary_says_planned_not_done(self) -> None:
        self.commit("fix: x (#101)")
        self.git("tag", "v1.8.1")
        self.api.add_issue(90)
        self.api.add_issue(101, pull=True)
        self.api.pulls[101] = "Closes #90"
        summary = self.repo / "summary.md"
        with unittest.mock.patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary)}):
            self.run_main("--dry-run", version="1.8.1")
        text = summary.read_text()
        self.assertIn("would comment (dry run)", text)
        self.assertNotRegex(text, r"\| commented \|")

    def test_output_never_contains_an_issue_title(self) -> None:
        self.milestone_merge()
        self.tag_release()
        self.milestone()
        self.api.add_issue(1, milestone=3, title="::error::injected")
        self.api.add_issue(2, milestone=3, title="::error::injected")
        self.api.fail_comment.add(2)
        summary = self.repo / "summary.md"
        with unittest.mock.patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary)}):
            self.run_main()
        self.assertNotIn("injected", self.out.getvalue() + summary.read_text())


if __name__ == "__main__":
    unittest.main()
