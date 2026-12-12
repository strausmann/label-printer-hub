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

import argparse
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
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
    filter_reverted,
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
_CLOSING_RE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)[ \t]*:?[ \t]+#(\d+)\b", re.I)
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
        body = (comment.get("body") or "").lstrip()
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
    """The stable tag before ``v<version>`` (release candidates are skipped); without one the caller would walk the whole history."""
    try:
        out = git(
            "describe",
            "--tags",
            "--abbrev=0",
            "--match",
            "v[0-9]*.[0-9]*.[0-9]*",
            "--exclude",
            "*-*",
            f"v{version}^",
            cwd=cwd,
        )
    except subprocess.CalledProcessError:
        print(
            annotation("error", f"no release tag before v{version}; refusing to scan all history")
        )
        raise SystemExit(1) from None
    return out.strip()


# --------------------------------------------------------------------------- delivery


def _fail(message: str) -> SystemExit:
    print(annotation("error", message))
    return SystemExit(1)


def _row_or_none(api: Api, path: str) -> dict[str, Any] | None:
    try:
        return api.get(path)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def delivered(
    api: Api, version: str, rev_range: str, cwd: Path | None = None
) -> list[tuple[Kind, int]]:
    """The issues and pull requests release ``version`` (the commits of ``rev_range``) delivered."""
    commits = filter_reverted(git_commits(rev_range, cwd=cwd))
    subjects = [c.message.split("\n", 1)[0] for c in commits]
    merged = [t for t in milestone_merges(rev_range, cwd=cwd) if milestone_matches(t, version)]
    milestone_issue_numbers: set[int] = set()
    if merged:
        number = next(
            (
                m["number"]
                for m in api.get_all("milestones", state="all")
                if str(m.get("title", "")).strip() in merged
            ),
            None,
        )
        if number is None:
            raise _fail(f"milestone {merged[0]} of release {version} not found")
        rows = api.get_all("issues", milestone=number, state="closed")
        milestone_issue_numbers = {int(r["number"]) for r in rows if is_delivered(r)}

    direct = [
        c.message for c in commits if not release_subjects_excluded(c.message.split("\n", 1)[0])
    ]
    pulls = pull_numbers([s for s in subjects if not release_subjects_excluded(s)])
    referenced = direct_closures(direct)
    for pull in pulls:
        body = _row_or_none(api, f"pulls/{pull}")
        if body:
            referenced |= closing_references(body.get("body") or "")

    closed_by_direct: set[int] = set()
    for number in sorted(referenced):
        row = _row_or_none(api, f"issues/{number}")
        if row and row.get("state") == "closed" and is_delivered(row):
            closed_by_direct.add(number)

    targets = release_targets(milestone_issue_numbers, closed_by_direct, pulls, bool(merged))
    if len(targets) > MAX_TARGETS:
        raise _fail(
            f"{len(targets)} targets exceed the limit of {MAX_TARGETS}; refusing to comment"
        )
    return targets


@dataclass
class Result:
    commented: list[int] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)
    released_earlier: list[int] = field(default_factory=list)  # released by an earlier version
    labelled: list[int] = field(default_factory=list)
    planned_comments: list[int] = field(default_factory=list)  # dry run only
    planned_labels: list[int] = field(default_factory=list)  # dry run only
    errors: list[tuple[int, str]] = field(default_factory=list)


def _say(verb: str, number: int) -> None:
    print(f"release_comments: {verb} #{number}")


def _reason(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTP {error.code}"
    return type(error).__name__


def _label_available(api: Api) -> bool:
    """Whether ``status:released`` exists; it is never created here (labels-sync owns the set)."""
    if _row_or_none(api, f"labels/{label_path(RELEASED_LABEL)}") is not None:
        return True
    print(annotation("warning", f"label {RELEASED_LABEL} does not exist; skipping label changes"))
    return False


def apply(
    api: Api,
    version: str,
    url: str,
    targets: list[tuple[Kind, int]],
    *,
    dry_run: bool,
) -> Result:
    """Comment on each target once and mark it released; safe to run again after a failure."""
    result = Result()
    labels_ok = _label_available(api)
    for kind, number in targets:
        try:
            comments = api.get_all(f"issues/{number}/comments")
            names: set[str] = set()
            if labels_ok:
                names = {
                    str(label.get("name"))
                    for label in (api.get(f"issues/{number}")["labels"] or [])
                }
            if already_commented(comments, kind, version):
                result.skipped.append(number)
                _say("already-commented", number)
            elif RELEASED_LABEL in names:
                # Labelled only after a comment, so an earlier version already announced it
                # (a single fix on main before the patch milestone merge): no false second claim.
                result.released_earlier.append(number)
                _say("already-released-earlier", number)
                continue
            elif dry_run:
                result.planned_comments.append(number)
                _say("would-comment", number)
            else:
                api.post(f"issues/{number}/comments", {"body": comment_body(kind, version, url)})
                result.commented.append(number)
                _say("commented", number)
            if not labels_ok:
                continue
            if RELEASED_LABEL not in names:
                if dry_run:
                    result.planned_labels.append(number)
                    _say("would-label", number)
                else:
                    api.post(f"issues/{number}/labels", {"labels": [RELEASED_LABEL]})
                    result.labelled.append(number)
                    _say("labelled", number)
            if kind == "issue" and IMPLEMENTED_LABEL in names and not dry_run:
                api.delete(f"issues/{number}/labels/{label_path(IMPLEMENTED_LABEL)}")
        except (OSError, ValueError, KeyError) as error:
            result.errors.append((number, _reason(error)))
            _say("failed", number)
    return result


# --------------------------------------------------------------------------- CLI

_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")


def _write_summary(version: str, targets: list[tuple[Kind, int]], result: Result) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    failed = {number for number, _ in result.errors}
    lines = [
        f"### Release comments for {version}",
        "",
        "| Target | Kind | Outcome |",
        "| --- | --- | --- |",
    ]
    for kind, number in targets:
        outcome = (
            "failed"
            if number in failed
            else "would comment (dry run)"
            if number in result.planned_comments
            else "commented"
            if number in result.commented
            else "already released earlier, skipped"
            if number in result.released_earlier
            else "already commented"
        )
        lines.append(f"| #{number} | {kind} | {outcome} |")
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main(argv: list[str] | None = None, api: Api | None = None, cwd: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if "-" in args.version:
        print(annotation("notice", f"{args.version} is a pre-release; no comments"))
        return 0
    if not VERSION_RE.match(args.version):
        parser.error("--version must be X.Y.Z")
    if not _REPO_RE.fullmatch(args.repo):
        parser.error("--repo must be OWNER/NAME")
    api = api or Api(args.repo)
    url = release_url(api, args.version)
    if url is None:
        print(annotation("notice", f"release v{args.version} is not published; no comments"))
        return 0
    tag = previous_tag(args.version, cwd=cwd)
    targets = delivered(api, args.version, f"{tag}..v{args.version}", cwd=cwd)
    if not targets:
        print(annotation("notice", f"release {args.version} delivered no issue or pull request"))
        return 0
    result = apply(api, args.version, url, targets, dry_run=args.dry_run)
    _write_summary(args.version, targets, result)
    if result.errors:
        numbers = ", ".join(f"#{number}" for number, _ in result.errors)
        print(annotation("error", f"release comments failed for {numbers}"))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
