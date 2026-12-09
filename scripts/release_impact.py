#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Release impact of pull requests and the release guard.

The project releases from ``main`` only (semantic-release, ``.releaserc.json``).
Minor and major versions come from a milestone integration branch
``milestone/x.y.z`` that is merged into ``main`` as one pull request; ``main``
itself only takes patch-level or non-releasing changes. See CONTRIBUTING.md,
section "Milestones, branches and releases", and ADR 0057.

Two modes:

``check``
    Runs on every pull request to ``main`` (``release-impact.yml``). Classifies
    the PR title and every commit of the PR exactly like semantic-release's
    commit analyzer does with the rules in ``.releaserc.json``, then

    * for a head branch that is not ``milestone/*``: fails on any minor or
      major change;
    * for ``milestone/x.y.z``: fails unless the last release on ``main`` bumped
      by the highest impact is ``x.y.z`` and a GitHub milestone titled
      ``x.y.z`` is open (a patch milestone ``x.y.x`` takes any ``x.y.Z`` with
      ``Z >= 1`` and fails on a minor or major change).

``guard``
    Runs inside semantic-release as the ``verifyRelease`` step
    (``@semantic-release/exec`` ``verifyReleaseCmd``), before anything is
    written or published. The computed version must be the next patch of the
    last release or covered by the title of an open GitHub milestone. If the
    release contains the merge of a milestone, that milestone may have no open
    issue except those labelled ``release:waived-by-maintainer``. Otherwise the
    release is aborted and an issue "release blocked: computed <v>" is opened.

Only the Python standard library is used. Text that comes from commits or PR
titles is untrusted: it never reaches a shell, and every line printed starts
with a fixed prefix so it cannot be read as a workflow command.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

REPO_ROOT = Path(__file__).resolve().parent.parent
RELEASERC = REPO_ROOT / ".releaserc.json"

# Order matters: lower index = higher release (semantic-release RELEASE_TYPES).
RELEASE_TYPES = ["major", "premajor", "minor", "preminor", "patch", "prepatch", "prerelease"]

# @semantic-release/commit-analyzer 13 lib/default-release-rules.js. They are
# applied to a commit only when none of the custom rules matched it.
DEFAULT_RELEASE_RULES: list[dict[str, Any]] = [
    {"breaking": True, "release": "major"},
    {"revert": True, "release": "patch"},
    {"type": "feat", "release": "minor"},
    {"type": "fix", "release": "patch"},
    {"type": "perf", "release": "patch"},
    {"emoji": ":racehorse:", "release": "patch"},
    {"emoji": ":bug:", "release": "patch"},
    {"emoji": ":penguin:", "release": "patch"},
    {"emoji": ":apple:", "release": "patch"},
    {"emoji": ":checkered_flag:", "release": "patch"},
    {"tag": "BUGFIX", "release": "patch"},
    {"tag": "FEATURE", "release": "minor"},
    {"tag": "SECURITY", "release": "patch"},
    {"tag": "Breaking", "release": "major"},
    {"tag": "Fix", "release": "patch"},
    {"tag": "Update", "release": "minor"},
    {"tag": "New", "release": "minor"},
    {"component": "perf", "release": "patch"},
    {"component": "deps", "release": "patch"},
    {"type": "FEAT", "release": "minor"},
    {"type": "FIX", "release": "patch"},
]

# Parser options of the conventionalcommits preset (conventional-changelog-
# conventionalcommits parserOpts.js) and conventional-commits-parser's default
# notes pattern. JavaScript's \w is ASCII-only, hence re.ASCII.
HEADER_RE = re.compile(r"^(\w*)(?:\((.*)\))?!?: (.*)$", re.ASCII)
BREAKING_HEADER_RE = re.compile(r"^(\w*)(?:\((.*)\))?!: (.*)$", re.ASCII)
NOTES_RE = re.compile(r"^[\s|*]*(BREAKING CHANGE|BREAKING-CHANGE)[:\s]+(.*)", re.IGNORECASE)
REVERT_RE = re.compile(
    r'^(?:Revert|revert:)\s"?([\s\S]+?)"?\s*This reverts commit (\w*)\.', re.IGNORECASE
)

VERSION_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
TAG_RE = re.compile(r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
# A milestone is titled X.Y.Z (minor/major, or a single patch) or X.Y.x (every patch of a minor).
MILESTONE_BRANCH_RE = re.compile(r"^milestone/((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*|x))$")
PATCH_MILESTONE_RE = re.compile(r"^((?:0|[1-9]\d*)\.(?:0|[1-9]\d*))\.x$")
WAIVER_LABEL = "release:waived-by-maintainer"


# --------------------------------------------------------------------------- parsing


@dataclass
class Commit:
    """A commit message parsed the way conventional-commits-parser does it."""

    message: str
    hash: str = ""
    header: str = ""
    type: str | None = None
    scope: str | None = None
    subject: str | None = None
    notes: list[str] = field(default_factory=list)
    revert: dict[str, str] | None = None

    def as_match_object(self) -> dict[str, Any]:
        return {"type": self.type, "scope": self.scope, "subject": self.subject}


def parse_commit(message: str, sha: str = "") -> Commit:
    text = message.replace("\r\n", "\n").strip("\n")
    lines = text.split("\n")
    header = lines[0] if lines else ""
    commit = Commit(message=message, hash=sha, header=header)
    match = HEADER_RE.match(header)
    if match:
        commit.type, commit.scope, commit.subject = match.group(1), match.group(2), match.group(3)
    for line in lines[1:]:
        note = NOTES_RE.match(line)
        if note:
            commit.notes.append(note.group(2))
    if not commit.notes and BREAKING_HEADER_RE.match(header):
        commit.notes.append(BREAKING_HEADER_RE.match(header).group(3))  # type: ignore[union-attr]
    revert = REVERT_RE.match(text)
    if revert:
        commit.revert = {"header": revert.group(1), "hash": revert.group(2)}
    return commit


def filter_reverted(commits: list[Commit]) -> list[Commit]:
    """Drop revert commits together with the commit they revert (conventional-commits-filter)."""
    dropped: set[int] = set()
    for i, rev in enumerate(commits):
        if rev.revert is None or i in dropped:
            continue
        for j, target in enumerate(commits):
            if j == i or j in dropped:
                continue
            if (
                target.header == rev.revert["header"]
                and rev.revert["hash"]
                and target.hash
                and target.hash.startswith(rev.revert["hash"])
            ):
                dropped.update({i, j})
                break
    return [c for k, c in enumerate(commits) if k not in dropped]


# --------------------------------------------------------------------------- analysis


def load_release_rules(path: Path = RELEASERC) -> list[dict[str, Any]]:
    config = json.loads(path.read_text(encoding="utf-8"))
    for plugin in config.get("plugins", []):
        if isinstance(plugin, list) and plugin[0] == "@semantic-release/commit-analyzer":
            rules = plugin[1].get("releaseRules") if len(plugin) > 1 else None
            return list(rules or [])
    return []


def _higher(current: Any, candidate: Any) -> bool:
    """compare-release-types.js: !current || index(candidate) < index(current)."""
    if not current:
        return True

    def index(value: Any) -> int:
        return RELEASE_TYPES.index(value) if value in RELEASE_TYPES else -1

    return index(candidate) < index(current)


def _rule_matches(rule: dict[str, Any], commit: Commit) -> bool:
    if rule.get("breaking") and not commit.notes:
        return False
    if rule.get("revert") and not commit.revert:
        return False
    obj = commit.as_match_object()
    for key, expected in rule.items():
        if key in ("breaking", "revert", "release"):
            continue
        actual = obj.get(key)
        if isinstance(expected, str) and isinstance(actual, str):
            if not fnmatch.fnmatchcase(actual, expected):
                return False
        elif actual != expected:
            return False
    return True


def _analyze(rules: Iterable[dict[str, Any]], commit: Commit) -> Any:
    """analyze-commit.js. Returns None (no rule matched), False or a release type."""
    release: Any = None
    for rule in rules:
        if not _rule_matches(rule, commit):
            continue
        if _higher(release, rule.get("release")):
            release = rule.get("release")
            if release == RELEASE_TYPES[0]:
                break
    return release


def commit_impact(commit: Commit, rules: list[dict[str, Any]]) -> str | None:
    """Release type of one commit, or None when it does not release."""
    if not commit.message.strip():
        return None
    release = _analyze(rules, commit) if rules else None
    if release is None:
        release = _analyze(DEFAULT_RELEASE_RULES, commit)
    return release or None


def max_impact(impacts: Iterable[str | None]) -> str | None:
    best: str | None = None
    for impact in impacts:
        if impact and _higher(best, impact):
            best = impact
    return best


# --------------------------------------------------------------------------- versions


def parse_version(value: str) -> tuple[int, int, int]:
    match = VERSION_RE.match(value)
    if not match:
        raise ValueError(f"not a release version: {value!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def milestone_matches(title: str, version: str) -> bool:
    """Whether a milestone titled ``title`` covers release ``version``.

    ``X.Y.x`` covers ``X.Y.Z`` for every ``Z >= 1``; ``X.Y.Z`` covers only itself.
    """
    if not VERSION_RE.match(version):
        return False
    wildcard = PATCH_MILESTONE_RE.match(title)
    if wildcard:
        major, minor, patch = parse_version(version)
        return f"{major}.{minor}" == wildcard.group(1) and patch >= 1
    return VERSION_RE.match(title) is not None and title == version


def bump(last: str | None, impact: str | None) -> str | None:
    """Next version as semantic-release computes it; the first release is 1.0.0."""
    if impact is None:
        return None
    if not last:
        return "1.0.0"
    major, minor, patch = parse_version(last)
    if impact == "major":
        return f"{major + 1}.0.0"
    if impact == "minor":
        return f"{major}.{minor + 1}.0"
    if impact == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise ValueError(f"unsupported release type {impact!r}")


def last_release_from_tags(tags: Iterable[str]) -> str | None:
    versions = []
    for tag in tags:
        match = TAG_RE.match(tag.strip())
        if match:
            versions.append(tuple(int(g) for g in match.groups()))
    if not versions:
        return None
    return "{}.{}.{}".format(*max(versions))


# --------------------------------------------------------------------------- release highlights (#408)

# The rules of release-notes/TEMPLATE.md (spec 9.8). A test runs the validator over the template
# itself (template mode), so the two cannot drift apart.
HIGHLIGHTS_MIN: Final = 4
HIGHLIGHTS_MAX: Final = 7
SECTION_HIGHLIGHTS: Final = "### Highlights"
OPTIONAL_SECTIONS: Final = ("### Upgrade notes", "### Hardware and compatibility", "### Thanks")
LICENCE_MARKER: Final = "<!-- labelyard:licence-changes -->"
ISSUE_REF: Final = re.compile(r"#\d+|https://github\.com/strausmann/labelyard/issues/\d+")
RELEASE_NOTES_DIR: Final = "release-notes"
VERSION_NOTES_RE: Final = re.compile(r"^release-notes/\d+\.\d+\.\d+\.md$")
TEMPLATE_NOTES: Final = "release-notes/TEMPLATE.md"

# A comment that fills its own lines goes with its line breaks; any other comment goes alone.
_COMMENT_RE = re.compile(r"^[ \t]*<!--.*?-->[ \t]*(?:\n|\Z)|<!--.*?-->", re.DOTALL | re.MULTILINE)
_LICENCE_HEADING_RE = re.compile(r"^## Licence changes[ \t]*$", re.MULTILINE)
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
# CommonMark fences: an opening fence may carry an info string (no backtick in it for a
# backtick fence); a closing fence uses the same character, is at least as long and has no
# info string.
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}(?=[^`]*$)|~{3,})")
_FENCE_CLOSE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_SETEXT_RE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_LIST_LINE_RE = re.compile(r"^ {0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")
_ITEM_RE = re.compile(r"^[-*] ")


def _comment_passes(text: str) -> list[str]:
    """``text`` and every stage of removing its comments until none is left.

    One pass is not enough: removing a comment can join its neighbours into a new one
    (``<!-<!-- x -->- y -->``), so the passes repeat until the text stops changing (audit run 31,
    R31-4). Each pass makes the text shorter, so the loop ends.
    """
    stages = [text]
    while True:
        stripped = _COMMENT_RE.sub("", stages[-1])
        if stripped == stages[-1]:
            return stages
        stages.append(stripped)


def strip_comments(text: str) -> str:
    """The text without its HTML comments, with no run of more than one blank line left behind."""
    body = _comment_passes(text)[-1]
    return re.sub(r"\n{3,}", "\n\n", body)


def _fenced(lines: list[str]) -> list[bool]:
    """Per line: True for fence delimiters and the lines inside a fenced code block."""
    return _fence_scan(lines)[0]


def _fence_scan(lines: list[str]) -> tuple[list[bool], str | None, int]:
    """``_fenced``'s mask, the opening fence still open after the last line (or None) and the
    index of the line that opened it (-1 when none is open)."""
    mask: list[bool] = []
    fence: str | None = None
    opened = -1
    for index, line in enumerate(lines):
        if fence is not None:
            mask.append(True)
            closer = _FENCE_CLOSE_RE.match(line)
            if closer and closer.group(1)[0] == fence[0] and len(closer.group(1)) >= len(fence):
                fence = None
            continue
        opener = _FENCE_OPEN_RE.match(line)
        if opener:
            fence = opener.group(1)
            opened = index
        mask.append(opener is not None)
    return mask, fence, opened if fence is not None else -1


# Appended to every raw_html reason: how to show a tag instead.
_ENTITY_HINT: Final = ", write &lt; for a literal <"

# The start of an HTML start or end tag: "<" or "</" and a tag name, then whitespace, "/", ">"
# or the line end. CommonMark starts an HTML block there without waiting for the closing ">"
# (``<pre`` alone runs to the end of the notes), so only the start is matched. An autolink
# (<https://…>) has ":" after the name, and "a < b" or "<3" has no name, so neither matches.
_TAG_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)(?=[\s/>]|$)", re.MULTILINE)

# A fence after indentation, quote markers or a list marker (but not at column 0).
_NESTED_FENCE_RE = re.compile(
    r"^(?=[ \t>]|(?:[-*+]|\d{1,9}[.)])[ \t])(?:[ \t]|>|(?:[-*+]|\d{1,9}[.)])[ \t])+(?:`{3,}|~{3,})"
)


def _strip_mapped(text: str) -> tuple[str, list[int]]:
    """The text ``validate_highlights`` checks (comments and blank-line runs removed, as
    ``strip_comments`` does) and, per character of it, the index of that character in ``text``."""
    body, origin = text, list(range(len(text)))
    while True:
        kept: list[int] = []
        parts: list[str] = []
        last = 0
        for match in _COMMENT_RE.finditer(body):
            parts.append(body[last : match.start()])
            kept += origin[last : match.start()]
            last = match.end()
        parts.append(body[last:])
        kept += origin[last:]
        stripped = "".join(parts)
        if stripped == body:
            break
        body, origin = stripped, kept
    parts, kept, last = [], [], 0
    for match in re.finditer(r"\n{3,}", body):
        parts.append(body[last : match.start() + 2])
        kept += origin[last : match.start() + 2]
        last = match.end()
    parts.append(body[last:])
    kept += origin[last:]
    return "".join(parts), kept


def _unclosed(
    lines: list[str],
    open_fence: str | None,
    open_line: int = -1,
    file_line: Callable[[int], int] = lambda offset: offset + 1,
) -> list[str]:
    """Constructs that could swallow everything printed after the highlights.

    The generated lists and the licence section follow the file in the same document, so an
    open fence turns them into code and an open comment hides them (review of #471).

    Raw HTML is refused outright (``raw_html (<name>, line N, …)``), wherever it stands, fences
    and code spans included. Whether an element stays open depends on HTML blocks (which do not
    read fences), code spans, the slash rules of HTML and foreign content; four review rounds of
    #474 found a way past every hand-written reading of them. The highlights are Markdown and
    need no HTML, so there is nothing left to read wrongly; ``&lt;details&gt;`` shows a tag.
    Without raw HTML no HTML block can hide a fence either, so the fence scan stays exact.

    ``file_line`` maps a character offset in the joined ``lines`` to its 1-based line in the
    release-note file; every reason names that line. A tag is named at its first occurrence.
    """
    text = "\n".join(lines)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)

    def at(line_index: int) -> int:
        return file_line(starts[line_index])

    reasons: list[str] = []
    if open_fence is not None:
        reasons.append(f"unclosed_fence (line {at(open_line)})")
    # A fence inside a list item or a quote ends with its container, which a line scan cannot
    # see; it would pair a later top-level fence with it (review of #474). Only a fence at the
    # very start of a line is allowed, so every fence the scan pairs is a top-level one.
    nested = next((i for i, line in enumerate(lines) if _NESTED_FENCE_RE.match(line)), None)
    if nested is not None:
        reasons.append(f"fence_not_at_line_start (line {at(nested)})")
    if "<!--" in text:
        reasons.append(f"unclosed_comment (line {file_line(text.index('<!--'))})")
    # A processing instruction, CDATA section or declaration is an HTML block that runs to its
    # own end marker, or to the end of the notes when it has none.
    if "<?" in text:
        reasons.append(f"raw_html (<?, line {file_line(text.index('<?'))}{_ENTITY_HINT})")
    declaration = re.search(r"<!(?!--)", text)
    if declaration:
        reasons.append(f"raw_html (<!, line {file_line(declaration.start())}{_ENTITY_HINT})")
    named: set[str] = set()
    for match in _TAG_RE.finditer(text):
        tag = f"<{match.group(1)}{match.group(2).lower()}>"
        if tag not in named:
            named.add(tag)
            reasons.append(f"raw_html ({tag}, line {file_line(match.start())}{_ENTITY_HINT})")
    return reasons


def _is_paragraph_line(line: str) -> bool:
    """Whether a line can be the text of a setext heading (a paragraph line)."""
    return bool(
        line.strip()
        and not _HEADING_RE.match(line)
        and not _LIST_LINE_RE.match(line)
        and not _SETEXT_RE.match(line)
        and not line.startswith(("    ", "\t"))
        and not line.lstrip().startswith(">")
    )


def _headings(lines: list[str], fenced: list[bool]) -> list[tuple[int, str]]:
    """(line index, normalised heading) of every heading outside fenced code blocks.

    ATX headings keep their level; a setext heading (a paragraph line underlined with ``=``
    or ``-``) is reported in ATX form (``# text`` or ``## text``) at the line of its text. A
    ``---`` after a blank line, a list item or a heading is a thematic break, not a heading.
    """
    found: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        if fenced[index]:
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            found.append((index, f"{heading.group(1)} {heading.group(2) or ''}".rstrip()))
            continue
        underline = _SETEXT_RE.match(line)
        if (
            underline
            and index > 0
            and not fenced[index - 1]
            and _is_paragraph_line(lines[index - 1])
        ):
            # A paragraph of several lines is one heading; report it at its first line.
            first = index - 1
            while first > 0 and not fenced[first - 1] and _is_paragraph_line(lines[first - 1]):
                first -= 1
            # Text that continues a list item (indented, or a lazy line right after the item)
            # belongs to the item, so the underline is a thematic break there.
            if lines[first][:1] in (" ", "\t") or (
                first > 0 and _LIST_LINE_RE.match(lines[first - 1])
            ):
                continue
            text = " ".join(part.strip() for part in lines[first:index])
            level = "#" if underline.group(1)[0] == "=" else "##"
            found.append((first, f"{level} {text}"))
    return sorted(found)


def _items(lines: list[str], fenced: list[bool]) -> list[str]:
    """Top-level list items (``- `` or ``* `` at column 0) with their indented continuation lines.

    An item ends at the next item or at the first non-blank line that is not indented, so an
    image line after the list is not part of the last item. Lines of a fenced code block are
    never items.
    """
    items: list[list[str]] = []
    open_item = False
    for line, in_fence in zip(lines, fenced, strict=True):
        if not in_fence and _ITEM_RE.match(line):
            items.append([line])
            open_item = True
        elif not line.strip():
            continue
        elif open_item and line[:1] in (" ", "\t"):
            items[-1].append(line)
        else:
            open_item = False
    return ["\n".join(item) for item in items]


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def validate_highlights(text: str, *, template: bool = False) -> list[str]:
    """Every rule of release-notes/TEMPLATE.md that ``text`` violates, in rule order.

    The licence-marker check reads the raw text and every stage of the comment removal (the
    marker is itself a comment); every other rule runs on the text without its HTML comments.
    ``template=True`` is only for release-notes/TEMPLATE.md: it relaxes the item count to "at
    least one" and nothing else.
    The file content is only read, never executed.
    """
    if not text.strip():
        return ["empty"]
    # The marker counts in the raw text and in every stage of the comment removal, so a marker
    # that only appears once a comment inside it is gone is refused too (R31-4).
    stages = _comment_passes(text)
    licence = any(
        LICENCE_MARKER in stage or _LICENCE_HEADING_RE.search(stage) is not None for stage in stages
    )
    body, origin = _strip_mapped(text)
    if not body.strip():
        return ["empty"]
    lines = body.split("\n")
    fenced, open_fence, open_line = _fence_scan(lines)
    headings = _headings(lines, fenced)
    reasons: list[str] = []

    # 1. summary paragraph before the first heading
    first_line = headings[0][0] if headings else len(lines)
    if not "".join(lines[:first_line]).strip():
        reasons.append("no_summary")

    # 2. "### Highlights" present and first
    names = [name for _, name in headings]
    if SECTION_HIGHLIGHTS not in names:
        reasons.append("highlights_missing")
    else:
        if names[0] != SECTION_HIGHLIGHTS:
            reasons.append("highlights_not_first")
        # 3. and 4. the items of the (first) highlights section
        start = next(i for i, name in headings if name == SECTION_HIGHLIGHTS)
        end = next((i for i, _ in headings if i > start), len(lines))
        items = _items(lines[start + 1 : end], fenced[start + 1 : end])
        low = 1 if template else HIGHLIGHTS_MIN
        if not low <= len(items) <= HIGHLIGHTS_MAX:
            expected = f"at least {low}" if template else f"{HIGHLIGHTS_MIN}–{HIGHLIGHTS_MAX}"
            reasons.append(f"highlights_count ({len(items)}, expected {expected})")
        for position, entry in enumerate(items, start=1):
            if not ISSUE_REF.search(entry):
                reasons.append(f"highlight_without_issue (item {position})")

    # 5. and 6. only the template's sections, each once, in its order; no other heading
    order: list[str] = []
    seen: set[str] = set()
    last = -1
    not_allowed: list[str] = []
    for name in names:
        if name == SECTION_HIGHLIGHTS:
            if name in seen:
                order.append(f"section_repeated ({name})")
            seen.add(name)
        elif name in OPTIONAL_SECTIONS:
            position = OPTIONAL_SECTIONS.index(name)
            if name in seen:
                order.append(f"section_repeated ({name})")
            elif position < last:
                order.append(f"section_order ({name})")
            seen.add(name)
            last = max(last, position)
        else:
            not_allowed.append(f"heading_not_allowed ({name})")
    reasons += order + not_allowed

    # 7. no licence marker (release.yml appends the licence changes behind it)
    if licence:
        reasons.append("licence_marker")

    # 8. no raw HTML and nothing left open that would swallow the notes printed after the file
    def file_line(offset: int) -> int:
        return text.count("\n", 0, origin[min(offset, len(origin) - 1)]) + 1

    reasons += _unclosed(lines, open_fence, open_line, file_line)
    return _dedupe(reasons)


def highlights_path(version: str, root: Path) -> Path:
    """release-notes/<version>.md under ``root``; ``version`` must be a plain x.y.z."""
    parse_version(version)
    return root / RELEASE_NOTES_DIR / f"{version}.md"


def run_highlights(args: argparse.Namespace) -> int:
    """Print release-notes/<next>.md without its comments for the notes plugin.

    Missing file: nothing, exit 0. A file that breaks a rule: the reasons on stderr, exit 1,
    so the release stops before any notes exist.
    """
    try:
        path = highlights_path(args.next, REPO_ROOT)
    except ValueError as exc:
        print(f"highlights: {exc}", file=sys.stderr)
        return 2
    if not path.is_file():
        return 0
    text = path.read_text(encoding="utf-8")
    reasons = validate_highlights(text)
    if reasons:
        for reason in reasons:
            print(f"{RELEASE_NOTES_DIR}/{args.next}.md: {reason}", file=sys.stderr)
        return 1
    sys.stdout.write(strip_comments(text).strip() + "\n\n")
    return 0


# --------------------------------------------------------------------------- git + API


def git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd or REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout


def git_last_release(ref: str) -> str | None:
    return last_release_from_tags(git("tag", "--merged", ref, "--list", "v*").splitlines())


def git_commits(rev_range: str) -> list[Commit]:
    """The commits of ``rev_range``, one record each, in ``git log`` order.

    Records are separated by NUL (``-z``), which a commit message cannot hold: ``git commit``
    refuses it, and for an object written by hand ``git log`` ends the message at the NUL. The
    record separators of an earlier reader (``0x1e`` and ``0x1f``) are ordinary bytes a body may
    contain, so a body could add a forged record, such as a revert of a real ``feat`` commit, and
    hide that commit from the release check (audit 1.8.0 run 1, R1-5). Only the first ``0x1f``
    of a record counts: the sha before it is hexadecimal.
    """
    out = git("log", "-z", "--format=%H%x1f%B", rev_range)
    commits = []
    for record in out.split("\0"):
        if not record:
            continue
        sha, _, body = record.partition("\x1f")
        commits.append(parse_commit(body.rstrip("\n"), sha))
    return commits


HttpGet = Callable[[str], Any]


def _request(method: str, url: str, body: dict[str, Any] | None = None) -> Any:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read() or b"null")


def api_url(path: str, **query: str | int) -> str:
    base = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    return f"{base}{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")


def open_milestones(repo: str, get: HttpGet | None = None) -> set[str]:
    get = get or (lambda url: _request("GET", url))  # looked up at call time
    titles: set[str] = set()
    page = 1
    while True:
        batch = get(api_url(f"/repos/{repo}/milestones", state="open", per_page=100, page=page))
        if not batch:
            return titles
        titles.update(str(m.get("title", "")).strip() for m in batch)
        if len(batch) < 100:
            return titles
        page += 1


@dataclass(frozen=True)
class MilestoneIssues:
    """Open issues of a milestone: ``open`` blocks a release, ``waived`` carries WAIVER_LABEL."""

    open: list[int]
    waived: list[int]


def _all_pages(get: HttpGet, path: str, **query: str | int) -> list[Any]:
    rows: list[Any] = []
    page = 1
    while True:
        batch = get(api_url(path, **query, per_page=100, page=page))
        if not batch:
            return rows
        rows.extend(batch)
        if len(batch) < 100:
            return rows
        page += 1


def milestone_issues(repo: str, title: str, get: HttpGet | None = None) -> MilestoneIssues | None:
    """Open issues of the milestone titled ``title`` (any state), or None if there is no such milestone.

    Pull requests are not issues for this purpose and are dropped.
    """
    get = get or (lambda url: _request("GET", url))
    number = next(
        (
            m.get("number")
            for m in _all_pages(get, f"/repos/{repo}/milestones", state="all")
            if str(m.get("title", "")).strip() == title.strip()
        ),
        None,
    )
    if number is None:
        return None
    blocking: list[int] = []
    waived: list[int] = []
    for row in _all_pages(get, f"/repos/{repo}/issues", milestone=number, state="open"):
        if "pull_request" in row:
            continue
        labels = {str(label.get("name", "")) for label in row.get("labels") or []}
        (waived if WAIVER_LABEL in labels else blocking).append(int(row["number"]))
    return MilestoneIssues(sorted(blocking), sorted(waived))


# --------------------------------------------------------------------------- output


def _clean(text: str) -> str:
    return " ".join(text.split())


def annotation(kind: str, message: str) -> str:
    """A workflow command whose payload is escaped (actions/toolkit escapeData)."""
    data = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::{kind}::{data}"


def md_cell(text: str) -> str:
    return _clean(text).replace("\\", "\\\\").replace("|", "\\|").replace("`", "'")


@dataclass
class Entry:
    label: str
    subject: str
    impact: str | None


def summary_table(entries: list[Entry]) -> str:
    rows = ["| Commit | Message | Impact |", "|---|---|---|"]
    for e in entries:
        rows.append(f"| {md_cell(e.label)} | {md_cell(e.subject)} | {e.impact or 'none'} |")
    return "\n".join(rows) + "\n"


# --------------------------------------------------------------------------- check


@dataclass
class CheckResult:
    ok: bool
    errors: list[str]
    entries: list[Entry]
    last_release: str | None
    computed: str | None = None
    milestone: str | None = None


def evaluate_pr(
    *,
    title: str,
    commits: list[Commit],
    head_ref: str,
    same_repo: bool,
    last_release: str | None,
    base_impact: str | None,
    milestones: Callable[[], set[str]],
    rules: list[dict[str, Any]],
) -> CheckResult:
    """Decide whether a pull request to main respects the milestone model."""
    branch = MILESTONE_BRANCH_RE.match(head_ref) if same_repo else None
    entries: list[Entry] = []
    # A milestone PR is merged with a merge commit, never squashed: its title does
    # not reach main. Every other PR is squash-merged, so its title becomes a commit.
    if branch is None:
        entries.append(Entry("PR title", title, commit_impact(parse_commit(title), rules)))
    for c in filter_reverted(commits):
        entries.append(Entry(c.hash[:7] or "commit", c.header, commit_impact(c, rules)))
    pr_impact = max_impact(e.impact for e in entries)
    errors: list[str] = []

    if branch is None:
        for e in entries:
            if e.impact in ("minor", "major"):
                target = bump(last_release, e.impact)
                errors.append(
                    f"{e.label} '{_clean(e.subject)}' is a {e.impact} change. Only patch or "
                    f"non-releasing changes may go to main directly; target the milestone "
                    f"branch milestone/{target} instead."
                )
        return CheckResult(not errors, errors, entries, last_release)

    expected = branch.group(1)
    total = max_impact([pr_impact, base_impact])
    computed = bump(last_release, total)
    result = CheckResult(False, errors, entries, last_release, computed, expected)
    if computed is None:
        errors.append(
            f"milestone/{expected} contains no releasable change (feat, fix, perf or breaking); "
            f"merging it would not release {expected}."
        )
    elif not milestone_matches(expected, computed):
        if PATCH_MILESTONE_RE.match(expected) and total in ("minor", "major"):
            errors.append(
                f"milestone/{expected} is a patch milestone, but the commits contain a {total} change "
                f"(version {computed}, last release {last_release or 'none'}). Move it to a "
                f"milestone/{computed} branch or change the commits."
            )
        else:
            errors.append(
                f"the commits compute version {computed} (last release "
                f"{last_release or 'none'} + {total}), but the branch is milestone/{expected}. "
                f"Rename the branch and milestone to {computed} or change the commits."
            )
    if expected not in milestones():
        errors.append(f"no open GitHub milestone titled '{expected}' exists.")
    result.ok = not errors
    return result


def release_notes_errors(
    *,
    changed: Iterable[str],
    read: Callable[[str], str | None],
    milestone_version: str | None,
    above_patch: bool,
) -> list[str]:
    """Release-notes problems of a pull request (#408), with the validator's reasons.

    ``milestone_version`` is the version a milestone PR into main computes: its
    release-notes/<v>.md must exist when the version is above the next patch and is validated
    whenever it exists. Every changed version file (release-notes/x.y.z.md) is validated, and
    release-notes/TEMPLATE.md in template mode; anything else under release-notes/ (README.md)
    is not release notes and is ignored. ``read`` returns a file of the PR head, or None.
    """
    errors: list[str] = []
    checked: set[str] = set()
    if milestone_version:
        path = f"{RELEASE_NOTES_DIR}/{milestone_version}.md"
        checked.add(path)
        text = read(path)
        if text is None:
            if above_patch:
                errors.append(f"{path} is missing")
        else:
            errors += [f"{path}: {reason}" for reason in validate_highlights(text)]
    for path in sorted(set(changed)):
        if path in checked:
            continue
        if path == TEMPLATE_NOTES:
            template = True
        elif VERSION_NOTES_RE.match(path):
            template = False
        else:
            continue
        text = read(path)
        if text is not None:
            errors += [
                f"{path}: {reason}" for reason in validate_highlights(text, template=template)
            ]
    return errors


def _file_at(sha: str, path: str) -> str | None:
    try:
        return git("show", f"{sha}:{path}")
    except subprocess.CalledProcessError:
        return None


def _pr_release_notes_errors(
    args: argparse.Namespace, last: str | None, computed: str | None
) -> list[str]:
    changed = git(
        "diff",
        "--name-only",
        "--no-renames",
        "--diff-filter=d",
        f"{args.base_sha}...{args.head_sha}",
    ).splitlines()
    above_patch = computed is not None and (not last or computed != bump(last, "patch"))
    return release_notes_errors(
        changed=changed,
        read=lambda path: _file_at(args.head_sha, path),
        milestone_version=computed,
        above_patch=above_patch,
    )


def _milestone_pr_into_main(args: argparse.Namespace) -> bool:
    return (
        args.base_ref == "main"
        and args.head_repo == args.base_repo
        and MILESTONE_BRANCH_RE.match(args.head_ref) is not None
    )


def _write_summary(text: str) -> None:
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)


def run_check(args: argparse.Namespace) -> int:
    rules = load_release_rules()
    last = git_last_release(args.base_sha)
    commits = git_commits(f"{args.base_sha}..{args.head_sha}")
    base_impact = None
    if MILESTONE_BRANCH_RE.match(args.head_ref):
        base_range = f"v{last}..{args.base_sha}" if last else args.base_sha
        base_impact = max_impact(
            commit_impact(c, rules) for c in filter_reverted(git_commits(base_range))
        )
    if args.highlights_only:
        computed = None
        if _milestone_pr_into_main(args):
            pr_impact = max_impact(commit_impact(c, rules) for c in filter_reverted(commits))
            computed = bump(last, max_impact([pr_impact, base_impact]))
        errors = _pr_release_notes_errors(args, last, computed)
        lines = ["## Release notes", ""]
        lines += [f"- {md_cell(e)}" for e in errors] if errors else ["**Passed.**"]
        _write_summary("\n".join(lines) + "\n")
        for err in errors:
            print(annotation("error", err))
        print(f"  release notes: {'fail' if errors else 'pass'}")
        return 1 if errors else 0
    result = evaluate_pr(
        title=args.title,
        commits=commits,
        head_ref=args.head_ref,
        same_repo=args.head_repo == args.base_repo,
        last_release=last,
        base_impact=base_impact,
        milestones=lambda: open_milestones(args.repo),
        rules=rules,
    )
    lines = [
        "## Release impact",
        "",
        f"Last release on main: `{result.last_release or 'none'}`",
    ]
    if result.milestone:
        lines.append(
            f"Milestone branch: `{result.milestone}`, computed version: `{result.computed or 'none'}`"
        )
    lines += ["", summary_table(result.entries)]
    if result.errors:
        lines += ["**Failed:**", ""] + [f"- {md_cell(e)}" for e in result.errors]
    else:
        lines.append("**Passed.**")
    _write_summary("\n".join(lines) + "\n")
    for row in result.entries:
        print(f"  - {row.label}: {row.impact or 'none'}: {_clean(row.subject)}")
    for err in result.errors:
        print(annotation("error", err))
    print(f"  result: {'pass' if result.ok else 'fail'}")
    return 0 if result.ok else 1


# --------------------------------------------------------------------------- guard


def guard_allows(next_version: str, last: str | None, milestones: Callable[[], set[str]]) -> bool:
    parse_version(next_version)
    if last and next_version == bump(last, "patch"):
        return True
    return any(milestone_matches(title, next_version) for title in milestones())


_MILESTONE_TITLE = r"(\d+\.\d+\.(?:\d+|x))"
MILESTONE_MERGE_RE = re.compile(
    rf"^Merge pull request #\d+ from ([^/\s]+)/milestone/{_MILESTONE_TITLE}$"
)
MILESTONE_LOCAL_MERGE_RE = re.compile(rf"^Merge branch 'milestone/{_MILESTONE_TITLE}'$")


def milestone_merges(rev_range: str, cwd: Path | None = None) -> list[str]:
    """Milestone titles merged on the first-parent line of ``rev_range``.

    Only GitHub's merge-commit subject and git's own ``Merge branch 'milestone/<title>'``
    count; anything else (``Merge remote-tracking branch ...``, a squash) does not.
    Merges inside the milestone branch are not on the first-parent line of main.
    """
    titles: list[str] = []
    for subject in git(
        "log", "--first-parent", "--merges", "--format=%s", rev_range, cwd=cwd
    ).splitlines():
        found = MILESTONE_MERGE_RE.match(subject)
        if found:
            titles.append(found.group(2))
            continue
        local = MILESTONE_LOCAL_MERGE_RE.match(subject)
        if local:
            titles.append(local.group(1))
    return titles


def guard_decision(
    next_version: str,
    last: str | None,
    merged_titles: Iterable[str],
    milestones: set[str],
    issues: Mapping[str, MilestoneIssues | None],
    highlights: str | None = None,
) -> tuple[bool, list[str], list[str]]:
    """Version, milestone-empty and highlights rules: (allowed, errors, warnings).

    The next patch is always allowed; a minor or major needs an open milestone titled for it.
    Only a release that contains a milestone merge looks at a milestone: the merged title
    must cover ``next_version`` and the milestone may hold no open issue except waived ones.
    ``highlights`` is the text of release-notes/<next_version>.md, or None when there is no
    such file: a minor or major needs a valid one, a patch passes without one, and a file
    that exists is validated in either case (#408).
    """
    if not guard_allows(next_version, last, lambda: milestones):
        return (
            False,
            [
                f"release blocked: computed {next_version} (last {last or 'none'}) is neither the next "
                "patch nor an open milestone"
            ],
            [],
        )
    errors: list[str] = []
    warnings: list[str] = []
    for title in sorted(set(merged_titles)):
        if not milestone_matches(title, next_version):
            errors.append(
                f"release blocked: merged milestone {title} does not match the computed version {next_version}"
            )
            continue
        found = issues.get(title)
        if found is None:
            errors.append(f"release blocked: milestone {title} not found, could not decide")
            continue
        if found.open:
            errors.append(
                f"release blocked: milestone {title} has open issues: {_numbers(found.open)}"
            )
        elif found.waived:
            warnings.append(f"release proceeds with waived issues: {_numbers(found.waived)}")
    notes = f"{RELEASE_NOTES_DIR}/{next_version}.md"
    is_patch = bool(last) and next_version == bump(last, "patch")
    if highlights is None:
        if not is_patch:
            errors.append(f"release blocked: {notes} is missing")
    else:
        errors += [f"release blocked: {notes}: {r}" for r in validate_highlights(highlights)]
    return not errors, errors, warnings


def _numbers(values: Iterable[int]) -> str:
    return ", ".join(f"#{n}" for n in sorted(values))


ABOVE_PATCH = ("major", "premajor", "minor", "preminor")


def _is_ancestor(cwd: Path, commit: str, descendant: str) -> bool:
    result = subprocess.run(
        ["git", "merge-base", "--is-ancestor", commit, descendant], cwd=cwd, check=False
    )
    return result.returncode == 0


def provenance_violation(
    next_version: str,
    last: str | None,
    rules: list[dict[str, Any]] | None = None,
    cwd: Path = REPO_ROOT,
    owner: str | None = None,
) -> str | None:
    """Why a non-patch release does not come from its milestone merge, or None.

    A minor or major release must contain, on the first-parent line of HEAD, the
    merge ``Merge pull request #<n> from <owner>/milestone/<next>``. Every commit
    with an impact above patch must come in through that merge: an ancestor of its
    second parent and not an ancestor of its first parent. The second condition
    closes the bypass where a ``feat`` is pushed to main and then synced into the
    milestone: it is an ancestor of the second parent too, but it was already on
    main before the merge.
    """
    if last and next_version == bump(last, "patch"):
        return None
    rules = rules if rules is not None else load_release_rules()

    def run(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
        ).stdout

    rev_range = f"v{last}..HEAD" if last else "HEAD"
    merges: list[str] = []
    for line in run("log", "--first-parent", "--merges", "--format=%H %s", rev_range).splitlines():
        sha, _, subject = line.partition(" ")
        found = MILESTONE_MERGE_RE.match(subject)
        # The merge must come from this repository's own milestone branch, not a fork's.
        if (
            found
            and milestone_matches(found.group(2), next_version)
            and (owner is None or found.group(1) == owner)
        ):
            merges.append(sha)
    out = run("log", "--format=%H%x1f%B%x1e", rev_range)
    commits = []
    for record in out.split("\x1e"):
        record = record.strip("\n")
        if record:
            sha, _, body = record.partition("\x1f")
            commits.append(parse_commit(body, sha))
    above = [c for c in filter_reverted(commits) if commit_impact(c, rules) in ABOVE_PATCH]
    if not merges:
        shas = ", ".join(c.hash[:7] for c in above)
        return (
            f"no merge of milestone/{next_version} on the first-parent line since v{last or 'start'}"
            + (f"; minor/major commits outside the milestone merge: {shas}" if shas else "")
        )
    outside = [
        c.hash[:7]
        for c in above
        if not any(
            _is_ancestor(cwd, c.hash, f"{m}^2") and not _is_ancestor(cwd, c.hash, f"{m}^1")
            for m in merges
        )
    ]
    if outside:
        return f"minor/major commits outside the milestone merge: {', '.join(outside)}"
    return None


def open_block_issue(
    repo: str,
    version: str,
    last: str | None,
    request: Callable[..., Any] | None = None,
    provenance: str | None = None,
    milestone_errors: list[str] | None = None,
) -> None:
    request = request or _request
    title = f"release blocked: computed {version}"
    for issue in request("GET", api_url(f"/repos/{repo}/issues", state="open", per_page=100)) or []:
        if issue.get("title") == title and "pull_request" not in issue:
            print(f"  issue already open: #{issue.get('number')}")
            return
    if milestone_errors:
        body = (
            f"The release run computed version `{version}` (last release `{last or 'none'}`), but the "
            "milestone or the release notes are not ready, so the release guard stopped "
            "semantic-release before anything was tagged or published.\n\n"
            + "\n".join(f"- {_clean(e)}" for e in milestone_errors)
            + "\n\nClose or move the open issues, or have a maintainer label an issue "
            f"`{WAIVER_LABEL}` to accept that it stays open in this release. A minor or major release "
            f"also needs `{RELEASE_NOTES_DIR}/{version}.md` following `{TEMPLATE_NOTES}`. Then re-run "
            "the release.\n\n"
            'See CONTRIBUTING.md, sections "Milestones, branches and releases" and "Releases".'
        )
        created = request("POST", api_url(f"/repos/{repo}/issues"), {"title": title, "body": body})
        print(f"  opened issue #{(created or {}).get('number')}")
        return
    if provenance:
        body = (
            f"The release run computed version `{version}` (last release `{last or 'none'}`), and an open "
            "milestone has that title, but the release does not come from the milestone merge, so the "
            "release guard stopped semantic-release before anything was tagged or published.\n\n"
            f"Reason: {_clean(provenance)}\n\n"
            f"A minor or major release needs the merge commit `Merge pull request #<n> from <owner>/milestone/{version}` "
            "on the first-parent line of `main`, and every `feat`, `!` or `BREAKING CHANGE` commit must have come in "
            "through it. Revert the listed commits on `main` and bring them in through the milestone branch.\n\n"
            'See CONTRIBUTING.md, section "Milestones, branches and releases".'
        )
        created = request("POST", api_url(f"/repos/{repo}/issues"), {"title": title, "body": body})
        print(f"  opened issue #{(created or {}).get('number')}")
        return
    body = (
        f"The release run computed version `{version}` (last release `{last or 'none'}`). "
        "That is neither the next patch release nor the title of an open milestone, so the "
        "release guard stopped semantic-release before anything was tagged or published.\n\n"
        "Minor and major versions must come from a `milestone/x.y.0` branch merged with a merge "
        "commit while the GitHub milestone `x.y.0` is open. Find the commit on `main` that "
        "raised the version (a `feat`, `!` or `BREAKING CHANGE` commit pushed or squashed "
        "outside a milestone), then either revert it or open the milestone that matches.\n\n"
        'See CONTRIBUTING.md, section "Milestones, branches and releases".'
    )
    created = request("POST", api_url(f"/repos/{repo}/issues"), {"title": title, "body": body})
    print(f"  opened issue #{(created or {}).get('number')}")


def run_guard(args: argparse.Namespace) -> int:
    last = args.last or None
    try:
        titles = open_milestones(args.repo)
        allowed = guard_allows(args.next, last, lambda: titles)
    except (ValueError, urllib.error.URLError) as exc:
        print(annotation("error", f"release guard could not decide, refusing to release: {exc}"))
        return 1
    dry_run = os.environ.get("DRY_RUN") == "true"
    if allowed:
        try:
            violation = provenance_violation(args.next, last, owner=args.repo.split("/")[0])
        except (subprocess.CalledProcessError, OSError, ValueError) as exc:
            print(
                annotation(
                    "error", f"release guard could not read the history, refusing to release: {exc}"
                )
            )
            return 1
        if violation:
            print(
                annotation(
                    "error",
                    f"release blocked: {args.next} does not come from its milestone: {violation}",
                )
            )
            if dry_run:
                print("  dry run: no issue opened")
            else:
                try:
                    open_block_issue(args.repo, args.next, last, provenance=violation)
                except urllib.error.URLError as exc:
                    print(annotation("warning", f"could not open the blocking issue: {exc}"))
            return 1
        try:
            merged = milestone_merges(f"v{last}..HEAD" if last else "HEAD")
            found = {
                t: milestone_issues(args.repo, t)
                for t in set(merged)
                if milestone_matches(t, args.next)
            }
        except (subprocess.CalledProcessError, OSError, ValueError, urllib.error.URLError) as exc:
            print(
                annotation(
                    "error",
                    f"release guard could not read the milestone, refusing to release: {exc}",
                )
            )
            return 1
        try:
            path = highlights_path(args.next, REPO_ROOT)
            highlights = path.read_text(encoding="utf-8") if path.is_file() else None
        except (OSError, ValueError) as exc:
            print(
                annotation(
                    "error",
                    f"release guard could not read the release notes, refusing to release: {exc}",
                )
            )
            return 1
        ok, errors, warnings = guard_decision(args.next, last, merged, titles, found, highlights)
        for warning in warnings:
            print(annotation("warning", warning))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if warnings and summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write("## Release guard\n\n" + "".join(f"- {md_cell(w)}\n" for w in warnings))
        if not ok:
            for error in errors:
                print(annotation("error", error))
            if dry_run:
                print("  dry run: no issue opened")
            else:
                try:
                    open_block_issue(args.repo, args.next, last, milestone_errors=errors)
                except urllib.error.URLError as exc:
                    print(annotation("warning", f"could not open the blocking issue: {exc}"))
            return 1
        print(f"  release guard: {args.next} allowed (last release {last or 'none'})")
        return 0
    print(
        annotation(
            "error",
            f"release blocked: computed {args.next} (last {last or 'none'}) is neither the next "
            "patch nor an open milestone",
        )
    )
    if dry_run:
        print("  dry run: no issue opened")
    else:
        try:
            open_block_issue(args.repo, args.next, last)
        except urllib.error.URLError as exc:
            print(annotation("warning", f"could not open the blocking issue: {exc}"))
    return 1


# --------------------------------------------------------------------------- classify


def run_classify(args: argparse.Namespace) -> int:
    """Print the impact of every commit in a git range (for local checks)."""
    rules = load_release_rules()
    commits = filter_reverted(git_commits(args.range))
    for c in commits:
        print(f"  {c.hash[:7]} {commit_impact(c, rules) or 'none':5} {_clean(c.header)}")
    print(f"  total: {max_impact(commit_impact(c, rules) for c in commits) or 'none'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="mode", required=True)

    check = sub.add_parser("check", help="check a pull request to main")
    check.add_argument("--repo", required=True)
    check.add_argument("--title", required=True)
    check.add_argument("--head-ref", required=True)
    check.add_argument("--head-repo", required=True)
    check.add_argument("--base-repo", required=True)
    check.add_argument("--base-sha", required=True)
    check.add_argument("--head-sha", required=True)
    check.add_argument("--base-ref", default="main", help="the PR's base branch")
    check.add_argument(
        "--highlights-only",
        action="store_true",
        help="only check the release-notes files of the PR (#408)",
    )
    check.set_defaults(func=run_check)

    guard = sub.add_parser("guard", help="verify the version semantic-release computed")
    guard.add_argument("--repo", required=True)
    guard.add_argument("--next", required=True)
    guard.add_argument("--last", default="")
    guard.set_defaults(func=run_guard)

    highlights = sub.add_parser(
        "highlights", help="print release-notes/<next>.md for the release notes (#408)"
    )
    highlights.add_argument("--next", required=True)
    highlights.set_defaults(func=run_highlights)

    classify = sub.add_parser("classify", help="print the impact of each commit in a git range")
    classify.add_argument("range")
    classify.set_defaults(func=run_classify)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
