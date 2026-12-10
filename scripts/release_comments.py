#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Decide which issues and pull requests a release delivered, and what to tell them.

Pure logic only: no network, no git. The comment text matches what
``@semantic-release/github`` 12.0.10 posts (``lib/get-success-comment.js``), so a comment
posted by hand for an earlier release (1.8.0) and one posted by the release job look alike
and the job can recognise either.

A release range delivers the issues named by closing keywords in its non-milestone commits
(and the pull requests it merged, when it holds no milestone merge). A range that holds a
milestone merge additionally delivers the milestone's closed issues, but no pull requests.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

sys.path.insert(0, str(Path(__file__).resolve().parent))

from release_impact import (  # noqa: E402,F401  (re-exported for the API layer)
    MILESTONE_LOCAL_MERGE_RE,
    MILESTONE_MERGE_RE,
    VERSION_RE,
    _all_pages,
    _request,
    annotation,
    api_url,
    git,
    git_commits,
    milestone_matches,
    milestone_merges,
)

Kind = Literal["issue", "pr"]

RELEASED_LABEL = "status:released"
IMPLEMENTED_LABEL = "status:implemented"
NOT_DELIVERED_LABELS = frozenset({"status:wontfix", "status:duplicate"})
MAX_TARGETS = 200

_NOT_DELIVERED_REASONS = frozenset({"not_planned", "duplicate"})
_BOT_LINE = (
    "Your **[semantic-release](https://github.com/semantic-release/semantic-release)**"
    " bot :package::rocket:"
)
# Left word boundary so "disclose" does not read as "close"; "#N" only, never "owner/repo#N".
_CLOSING_RE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)\b", re.I)
_PULL_RE = re.compile(r"\(#(\d+)\)\s*$|^Merge pull request #(\d+) from ")
_RELEASE_COMMIT_RE = re.compile(r"^chore\(release\): \d+\.\d+\.\d+")


def first_line(kind: Kind, version: str) -> str:
    """The first comment line, which also serves as the marker of "already commented"."""
    if kind == "issue":
        return f":tada: This issue has been resolved in version {version} :tada:"
    return f":tada: This PR is included in version {version} :tada:"


def comment_body(kind: Kind, version: str, release_url: str) -> str:
    return "\n\n".join(
        [
            first_line(kind, version),
            f"The release is available on [GitHub release]({release_url})",
            _BOT_LINE,
        ]
    )


def already_commented(comments: list[dict[str, Any]], kind: Kind, version: str) -> bool:
    """True when any comment, by anyone, opens with this release's first line."""
    wanted = first_line(kind, version)
    for comment in comments:
        body = comment.get("body") or ""
        if body.split("\n", 1)[0].strip() == wanted:
            return True
    return False


def is_delivered(issue: dict[str, Any]) -> bool:
    if "pull_request" in issue:
        return False
    if issue.get("state_reason") in _NOT_DELIVERED_REASONS:
        return False
    names = {label.get("name") for label in issue.get("labels") or []}
    return not (names & NOT_DELIVERED_LABELS)


def closing_references(text: str) -> set[int]:
    return {int(number) for number in _CLOSING_RE.findall(text or "")}


def pull_numbers(subjects: list[str]) -> list[int]:
    found: set[int] = set()
    for subject in subjects:
        match = _PULL_RE.search(subject.strip())
        if match:
            found.add(int(match.group(1) or match.group(2)))
    return sorted(found)


def direct_closures(messages: list[str]) -> set[int]:
    """Issues closed by the non-milestone commits among ``messages`` (full commit messages).

    The generated ``chore(release): X.Y.Z`` commit carries the release notes as its body and
    a milestone merge carries the milestone PR body; neither is scanned.
    """
    closed: set[int] = set()
    for message in messages:
        subject = message.split("\n", 1)[0].strip()
        if (
            _RELEASE_COMMIT_RE.match(subject)
            or MILESTONE_MERGE_RE.match(subject)
            or MILESTONE_LOCAL_MERGE_RE.match(subject)
        ):
            continue
        closed |= closing_references(message)
    return closed


def release_targets(
    milestone_issues: set[int],
    closed_by_direct: set[int],
    pulls: list[int],
    has_milestone_merge: bool,
) -> list[tuple[Kind, int]]:
    """Issues first (sorted), then pull requests, which only a range without a milestone merge has."""
    targets: list[tuple[Kind, int]] = [
        ("issue", number) for number in sorted(milestone_issues | closed_by_direct)
    ]
    if not has_milestone_merge:
        targets.extend(("pr", number) for number in sorted(set(pulls)))
    return targets


def release_subjects_excluded(subject: str) -> bool:
    """Subjects whose bodies and pull numbers say nothing about what a release delivered."""
    subject = subject.strip()
    return bool(
        _RELEASE_COMMIT_RE.match(subject)
        or MILESTONE_MERGE_RE.match(subject)
        or MILESTONE_LOCAL_MERGE_RE.match(subject)
    )


def label_path(name: str) -> str:
    return urllib.parse.quote(name, safe="")


# --------------------------------------------------------------------------- GitHub API

WRITE_GAP_SECONDS = 1.0
MAX_RETRIES = 3
MAX_RETRY_WAIT_SECONDS = 60.0

Request = Callable[[str, str, dict[str, Any] | None], Any]


def _retry_wait(error: urllib.error.HTTPError) -> float | None:
    """Seconds to wait before retrying, or None when the error is not a rate limit."""
    headers = error.headers
    header = headers.get("Retry-After") if headers is not None else None
    if error.code == 429 or (error.code == 403 and header is not None):
        try:
            return min(max(float(header), 0.0), MAX_RETRY_WAIT_SECONDS)
        except (TypeError, ValueError):
            return MAX_RETRY_WAIT_SECONDS
    return None


class Api:
    """The GitHub calls of one repository, with write spacing and bounded rate-limit retry.

    ``release_impact._request`` is a bare single request; it neither spaces writes nor retries
    a secondary rate limit, which a release that comments on dozens of issues runs into.
    """

    def __init__(
        self,
        repo: str,
        request: Request | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.repo = repo
        self._request = request or _request
        self._sleep = sleep
        self._writes = 0

    def _url(self, path: str, **query: str | int) -> str:
        return api_url(f"/repos/{self.repo}/{path}", **query)

    def _send(self, method: str, url: str, body: dict[str, Any] | None = None) -> Any:
        attempt = 0
        while True:
            try:
                return self._request(method, url, body)
            except urllib.error.HTTPError as error:
                wait = _retry_wait(error)
                if wait is None or attempt >= MAX_RETRIES:
                    raise
                attempt += 1
                self._sleep(wait)

    def _write(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        if self._writes:
            self._sleep(WRITE_GAP_SECONDS)
        self._writes += 1
        return self._send(method, self._url(path), body)

    def get(self, path: str, **query: str | int) -> Any:
        return self._send("GET", self._url(path, **query))

    def get_all(self, path: str, **query: str | int) -> list[Any]:
        return _all_pages(lambda url: self._send("GET", url), f"/repos/{self.repo}/{path}", **query)

    def post(self, path: str, body: dict[str, Any]) -> Any:
        return self._write("POST", path, body)

    def delete(self, path: str) -> bool:
        """True when deleted, False when there was nothing to delete (404)."""
        try:
            self._write("DELETE", path)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return False
            raise
        return True


def release_url(api: Api, version: str) -> str | None:
    """``html_url`` of the published release ``v<version>``, or None while it is a draft.

    ``releases/tags/<tag>`` lists published releases only: a draft answers 404. The ``draft``
    flag is a second guard.
    """
    try:
        release = api.get(f"releases/tags/v{version}")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    if not release or release.get("draft"):
        return None
    return str(release["html_url"])


def previous_tag(version: str, cwd: Path | None = None) -> str:
    """The tag before ``v<version>``; without one the caller would walk the whole history."""
    try:
        out = git("describe", "--tags", "--abbrev=0", f"v{version}^", cwd=cwd)
    except subprocess.CalledProcessError:
        print(
            annotation("error", f"no release tag before v{version}; refusing to scan all history")
        )
        raise SystemExit(1) from None
    return out.strip()
