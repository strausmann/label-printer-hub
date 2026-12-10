# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Guard: the public decision register and the D<n> labels used in code stay in sync."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.repo_guard

REPO = Path(__file__).resolve().parents[3]
DECISIONS = REPO / "docs" / "decisions"
REGISTER = DECISIONS / "register.md"
# Not after a hyphen: "PT-D600" is a printer model, not decision D600.
LABEL_RE = re.compile(r"(?<![\w-])D\d+\b")
ROW_RE = re.compile(r"^\|\s*(D\d+)\s*\|(.*)\|\s*$")
LINK_RE = re.compile(r"\]\(([^)]+\.md)\)")


def _rows() -> list[tuple[str, str]]:
    assert REGISTER.is_file(), f"missing {REGISTER}"
    rows = []
    for line in REGISTER.read_text(encoding="utf-8").splitlines():
        m = ROW_RE.match(line)
        if m:
            rows.append((m.group(1), m.group(2)))
    return rows


def _code_labels() -> dict[str, list[str]]:
    # Guard limits: a source-text scan sees comments, strings and identifiers alike;
    # it cannot tell a decision label from an unrelated token such as a hex colour
    # "#D1..." (excluded by the word boundary) — no behaviour test can express
    # "every comment names a registered decision", hence the text scan.
    found: dict[str, list[str]] = {}
    roots = [
        (REPO / "backend" / "app", "*.py"),
        (REPO / "frontend" / "src", "*.ts"),
        (REPO / "frontend" / "src", "*.tsx"),
    ]
    for root, pattern in roots:
        if not root.is_dir():
            continue
        for path in root.rglob(pattern):
            for n, line in enumerate(
                path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1
            ):
                for label in LABEL_RE.findall(line):
                    found.setdefault(label, []).append(f"{path.relative_to(REPO)}:{n}")
    return found


def test_register_labels_unique_and_linked() -> None:
    rows = _rows()
    labels = [label for label, _ in rows]
    assert labels, "register has no rows"
    assert len(labels) == len(set(labels)), f"duplicate labels: {labels}"
    for label, rest in rows:
        for target in LINK_RE.findall(rest):
            assert (DECISIONS / target).is_file(), f"{label}: ADR link {target} does not resolve"


def _header_status(adr: Path) -> str:
    """Leading status word of an ADR header, e.g. ``Accepted (amended …)`` -> ``Accepted``."""
    for line in adr.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^- \*\*Status:\*\*\s*(\w+)", line)
        if m:
            return m.group(1)
    raise AssertionError(f"{adr.name}: no '- **Status:**' header line")


def _row_status(rest: str) -> str:
    # `rest` is everything after the label cell: title | date | status | adr
    cells = [c.strip() for c in rest.strip().strip("|").split("|")]
    m = re.match(r"\w+", cells[2])
    assert m, f"unreadable status cell: {cells}"
    return m.group(0)


def _status_text(adr: Path) -> str:
    for line in adr.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^- \*\*Status:\*\*\s*(.*)$", line)
        if m:
            return m.group(1)
    raise AssertionError(f"{adr.name}: no '- **Status:**' header line")


def _holding_statuses(decisions: Path, adr: Path, seen: frozenset[str] = frozenset()) -> set[str]:
    """The status of the ADR that holds the decision now.

    A superseded ADR keeps its text as history; its status line names the ADRs that replaced it
    ("Superseded by 0053, 0054, 0055"), so the decision lives there and the answer follows that
    chain to the ADRs that are not superseded.
    """
    text = _status_text(adr)
    if not text.startswith("Superseded"):
        return {_header_status(adr)}
    assert adr.name not in seen, f"{adr.name}: the supersede chain loops"
    statuses: set[str] = set()
    successors = re.findall(r"\b0\d{3}\b", text)
    assert successors, f"{adr.name}: 'Superseded' names no successor ADR"
    for number in successors:
        files = sorted(decisions.glob(f"{number}-*.md"))
        assert files, f"{adr.name}: successor {number} has no ADR file"
        statuses |= _holding_statuses(decisions, files[0], seen | {adr.name})
    return statuses


def test_register_status_equals_adr_header_status() -> None:
    # Guard limits: reads the header line text; it cannot tell a status that is
    # true from one that is merely consistent in both places — see the next test.
    # A row whose ADR was superseded keeps its link (rows are never rewritten); its status
    # is compared with the ADR that holds the decision now (the successors of the old one).
    mismatches = []
    for label, rest in _rows():
        for target in LINK_RE.findall(rest):
            held = _holding_statuses(DECISIONS, DECISIONS / target)
            if _row_status(rest) not in held:
                mismatches.append(
                    f"{label}: register {_row_status(rest)} vs {target} {sorted(held)}"
                )
    assert not mismatches, f"register and ADR header disagree: {mismatches}"


def test_decision_used_in_code_is_not_proposed() -> None:
    # A label that code already follows has shipped; an ADR still `Proposed` then
    # is stale (ADR upkeep rule in CLAUDE.md: Accepted in the same PR that ships).
    in_code = _code_labels()
    stale = []
    for label, rest in _rows():
        if label in in_code and _row_status(rest) == "Proposed":
            stale.append(f"{label} is used in {in_code[label][0]} but registered as Proposed")
    assert not stale, f"shipped decisions still Proposed: {stale}"


def test_adr_index_status_equals_header_status() -> None:
    index = (DECISIONS / "README.md").read_text(encoding="utf-8")
    mismatches = []
    for m in re.finditer(r"^\| \[(\d{4})\]\(([^)]+\.md)\) \|.*\| (\w+)[^|]*\|\s*$", index, re.M):
        number, target, shown = m.groups()
        header = _header_status(DECISIONS / target)
        if header != shown:
            mismatches.append(f"{number}: index {shown} vs header {header}")
    assert not mismatches, f"README index and ADR header disagree: {mismatches}"


def test_a_printer_model_is_no_decision_label() -> None:
    # A range written with an en dash, as in the ADR index, still counts both ends.
    line = 'model_id = "PT-D600"  # D6, see D13\u2013D19; colour #D1A2B3'
    assert LABEL_RE.findall(line) == ["D6", "D13", "D19"]


def test_every_code_label_is_registered() -> None:
    registered = {label for label, _ in _rows()}
    unknown = {k: v[:3] for k, v in _code_labels().items() if k not in registered}
    assert not unknown, f"labels used in code but missing from the register: {unknown}"


# --- ADRs are superseded, never amended ---------------------------------------------------------
#
# Maintainer ruling 2026-12-02: a merged ADR is changed only in its status header; a changed
# decision is a new, complete ADR that supersedes the old one (docs/decisions/README.md, "How we
# record decisions"). Superseded ADRs (status `Superseded by NNNN`) keep their old text as history
# and are exempt; every other ADR must carry no "Amendment" section and no `Amended`, `Amends` or
# `Amended by` header line (a partial change is the same pattern: only `Supersedes` and `Related`
# remain), and the ADRs written from the template on (0035 onwards) must follow the template.
#
# Guard limits: a text scan of headings and header lines; it does not read prose, so an amendment
# written as an ordinary paragraph passes — review catches that. The template check reads the
# header fields and the section headings, not what is written under them. ADRs 0018, 0019 and
# 0031 to 0034 were written before the template had these fields and sections and are not
# superseded, so the template check starts at TEMPLATE_FROM; the amendment check covers them.
AMENDMENT_RE = re.compile(
    r"^(#+\s*Amendment\b|- \*\*(?:Amended|Amends|Amended by):\*\*)", re.MULTILINE
)
TEMPLATE_FROM = 35
HEADER_FIELDS = ("Status", "Date", "Deciders", "Decision labels", "Applies to")
SECTIONS = (
    "Decision",
    "Context",
    "Rejected alternatives",
    "Consequences",
    "Enforced by",
    "Revisit when",
    "References",
)
STATUS_RE = re.compile(r"^(Proposed|Accepted|Deprecated|Superseded by 0\d{3}(, 0\d{3})*)$")


def _current_adrs(decisions: Path) -> list[Path]:
    """The ADR files that are not superseded."""
    return [
        adr
        for adr in sorted(decisions.glob("[0-9][0-9][0-9][0-9]-*.md"))
        if not _status_text(adr).startswith("Superseded")
    ]


def amendment_violations(decisions: Path) -> list[str]:
    """Non-superseded ADRs that carry an amendment heading or `Amended` header line."""
    found = []
    for adr in _current_adrs(decisions):
        m = AMENDMENT_RE.search(adr.read_text(encoding="utf-8"))
        if m:
            found.append(f"{adr.name}: {m.group(0).strip()!r}")
    return found


def template_violations(decisions: Path, first: int = TEMPLATE_FROM) -> list[str]:
    """ADRs from number ``first`` on that are not superseded and deviate from the template."""
    found = []
    for adr in _current_adrs(decisions):
        if int(adr.name[:4]) < first:
            continue
        text = adr.read_text(encoding="utf-8")
        title = re.search(r"^# (\d{4}) — \S", text, re.MULTILINE)
        if not title or title.group(1) != adr.name[:4]:
            found.append(f"{adr.name}: the title is not '# {adr.name[:4]} — <decision>'")
        for field in HEADER_FIELDS:
            if not re.search(rf"^- \*\*{field}:\*\*[ \t]*\S", text, re.MULTILINE):
                found.append(f"{adr.name}: header field '{field}' missing or empty")
        if not STATUS_RE.match(_status_text(adr)):
            found.append(f"{adr.name}: status '{_status_text(adr)}' is not one the template allows")
        headings = re.findall(r"^## (.+?)\s*$", text, re.MULTILINE)
        if [h for h in headings if h in SECTIONS] != list(SECTIONS):
            found.append(f"{adr.name}: sections {headings} are not {list(SECTIONS)} in order")
    return found


def test_no_adr_is_amended() -> None:
    assert amendment_violations(DECISIONS) == [], (
        "ADRs are superseded, not amended: write a new ADR (docs/decisions/README.md)"
    )


def test_every_current_adr_follows_the_template() -> None:
    assert template_violations(DECISIONS) == [], "docs/decisions/_template.md is the shape"


def test_superseded_adrs_are_exempt_and_name_their_successor() -> None:
    # A superseded ADR keeps its history, so it may carry amendment lines; it must still say
    # who replaced it, and the successor must exist (the chain check in _holding_statuses).
    for adr in sorted(DECISIONS.glob("[0-9][0-9][0-9][0-9]-*.md")):
        if _status_text(adr).startswith("Superseded"):
            assert _holding_statuses(DECISIONS, adr), adr.name


_CLEAN = """# 0099 — New

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `backend/app/`

## Decision

1. A rule.

## Context

x

## Rejected alternatives

- y

## Consequences

- z

## Enforced by

- not enforced

## Revisit when

never

## References

- #1
"""


def test_an_amendment_in_an_adr_is_reported(tmp_path: Path) -> None:
    # Counter-test of the guard itself: a clean ADR passes; both amendment forms are reported;
    # the same text in a superseded ADR is history and passes.
    clean = _CLEAN
    (tmp_path / "0099-new.md").write_text(clean, encoding="utf-8")
    assert amendment_violations(tmp_path) == []

    (tmp_path / "0099-new.md").write_text(clean + "\n## Amendment — 2026-12-02\n", encoding="utf-8")
    assert len(amendment_violations(tmp_path)) == 1
    superseded = (clean + "\n## Amendment — 2026-12-02\n").replace(
        "- **Status:** Accepted", "- **Status:** Superseded by 0100"
    )
    (tmp_path / "0099-new.md").write_text(superseded, encoding="utf-8")
    assert amendment_violations(tmp_path) == []

    (tmp_path / "0099-new.md").write_text(
        clean.replace("\n## Decision", "- **Amended:** 2026-12-02 — x\n\n## Decision"),
        encoding="utf-8",
    )
    assert len(amendment_violations(tmp_path)) == 1

    for relation in ("Amends", "Amended by"):
        (tmp_path / "0099-new.md").write_text(
            clean.replace("\n## Decision", f"- **{relation}:** [0001](0001-old.md)\n\n## Decision"),
            encoding="utf-8",
        )
        assert len(amendment_violations(tmp_path)) == 1, relation


def test_a_deviation_from_the_template_is_reported(tmp_path: Path) -> None:
    # Counter-test: the template shape passes; each kind of deviation is reported; an ADR before
    # `first` and a superseded ADR are not checked.
    path = tmp_path / "0099-new.md"
    path.write_text(_CLEAN, encoding="utf-8")
    assert template_violations(tmp_path) == []

    deviations = {
        "missing field": _CLEAN.replace("- **Applies to:** `backend/app/`\n", ""),
        "empty field": _CLEAN.replace("- **Deciders:** maintainer", "- **Deciders:**"),
        "missing section": _CLEAN.replace("## Revisit when\n\nnever\n\n", ""),
        "sections out of order": _CLEAN.replace("## Context", "## Tmp")
        .replace("## Rejected alternatives", "## Context")
        .replace("## Tmp", "## Rejected alternatives"),
        "free-text status": _CLEAN.replace("Accepted", "Accepted (amended by 0100)", 1),
        "title number": _CLEAN.replace("# 0099", "# 0098"),
    }
    for name, text in deviations.items():
        path.write_text(text, encoding="utf-8")
        assert len(template_violations(tmp_path)) >= 1, name
    path.write_text(deviations["missing section"], encoding="utf-8")
    assert template_violations(tmp_path, first=100) == []
    path.write_text(
        deviations["missing section"].replace("Accepted", "Superseded by 0100", 1), encoding="utf-8"
    )
    assert template_violations(tmp_path) == []
