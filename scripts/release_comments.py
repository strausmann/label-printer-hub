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
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Literal

sys.path.insert(0, str(Path(__file__).resolve().parent))

from release_impact import (  # noqa: E402,F401  (re-exported for the API layer)
    MILESTONE_LOCAL_MERGE_RE,
    MILESTONE_MERGE_RE,
    VERSION_RE,
    _all_pages,
    api_url,
    git,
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


def label_path(name: str) -> str:
    return urllib.parse.quote(name, safe="")
