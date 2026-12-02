# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Guard: the public decision register and the D<n> labels used in code stay in sync."""

from __future__ import annotations

import re
from pathlib import Path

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


def test_register_status_equals_adr_header_status() -> None:
    # Guard limits: reads the header line text; it cannot tell a status that is
    # true from one that is merely consistent in both places — see the next test.
    mismatches = []
    for label, rest in _rows():
        for target in LINK_RE.findall(rest):
            adr_status = _header_status(DECISIONS / target)
            if _row_status(rest) != adr_status:
                mismatches.append(f"{label}: register {_row_status(rest)} vs {target} {adr_status}")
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
# record decisions"). The ADRs below still carry "Amendment" sections or `Amended`, `Amends` or
# `Amended by` header lines (a partial change is the same pattern: only `Supersedes` and
# `Related` remain);
# the 1.8.0 decisions pull request replaces them with superseding ADRs.
#
# Guard limits: a text scan of headings and header lines; it does not read prose, so an amendment
# written as an ordinary paragraph passes — review catches that. It also cannot tell an old file
# from a new one except through this fixed list.
AMENDMENT_RE = re.compile(
    r"^(#+\s*Amendment\b|- \*\*(?:Amended|Amends|Amended by):\*\*)", re.MULTILINE
)

# superseded in the 1.8.0 decisions PR; remove from this list then
LEGACY_AMENDED_ADRS = frozenset(
    {
        "0002-python-fastapi-backend.md",
        "0004-plugin-architecture-for-printer-models.md",
        "0005-print-queue-is-mandatory.md",
        "0006-status-sources-by-phase.md",
        "0007-docker-image-tag-scheme.md",
        "0008-conventional-commits-and-semantic-release.md",
        "0011-openapi-as-api-contract.md",
        "0012-label-layout-management.md",
        "0013-browse-cart-bulk-print-ui-pattern.md",
        "0015-single-process-deployment.md",
        "0016-react-typescript-web-ui.md",
        "0017-settings-in-database-env-locks-encrypted-secrets.md",
        "0020-backend-kinds-ipp-page-printers.md",
        "0021-api-versioning.md",
        "0022-design-system-and-app-layout.md",
        "0023-sheet-archive.md",
        "0024-runtime-printer-wiring-and-hardware-identity.md",
        "0025-milestone-branches-for-minor-and-major-releases.md",
        "0026-rename-to-labelyard.md",
        "0027-url-token-for-the-grocy-label-webhook.md",
        "0028-sheet-type-catalog.md",
        "0029-calibration-runs-and-history.md",
        "0030-confirmed-tape-prints.md",
    }
)


def amendment_violations(
    decisions: Path, allowed: frozenset[str] = LEGACY_AMENDED_ADRS
) -> list[str]:
    """ADR files outside ``allowed`` that carry an amendment heading or `Amended` header line."""
    found = []
    for adr in sorted(decisions.glob("[0-9][0-9][0-9][0-9]-*.md")):
        if adr.name in allowed:
            continue
        m = AMENDMENT_RE.search(adr.read_text(encoding="utf-8"))
        if m:
            found.append(f"{adr.name}: {m.group(0).strip()!r}")
    return found


def test_no_new_adr_is_amended() -> None:
    assert amendment_violations(DECISIONS) == [], (
        "ADRs are superseded, not amended: write a new ADR (docs/decisions/README.md)"
    )


def test_legacy_amendment_list_has_no_stale_entries() -> None:
    # An entry whose ADR no longer carries an amendment must leave the list, or the guard
    # would silently allow the next amendment in that file.
    stale = [
        name
        for name in sorted(LEGACY_AMENDED_ADRS)
        if not (DECISIONS / name).is_file()
        or not AMENDMENT_RE.search((DECISIONS / name).read_text(encoding="utf-8"))
    ]
    assert stale == [], f"remove from LEGACY_AMENDED_ADRS: {stale}"


def test_an_amendment_in_an_adr_is_reported(tmp_path: Path) -> None:
    # Counter-test of the guard itself: a clean ADR passes; both amendment forms are reported.
    clean = "# 0099 — New\n\n- **Status:** Accepted\n\n## Context\n"
    (tmp_path / "0099-new.md").write_text(clean, encoding="utf-8")
    assert amendment_violations(tmp_path, frozenset()) == []

    (tmp_path / "0099-new.md").write_text(clean + "\n## Amendment — 2026-12-02\n", encoding="utf-8")
    assert len(amendment_violations(tmp_path, frozenset())) == 1
    assert amendment_violations(tmp_path, frozenset({"0099-new.md"})) == []

    (tmp_path / "0099-new.md").write_text(
        clean.replace("\n## Context", "- **Amended:** 2026-12-02 — x\n\n## Context"),
        encoding="utf-8",
    )
    assert len(amendment_violations(tmp_path, frozenset())) == 1

    for relation in ("Amends", "Amended by"):
        (tmp_path / "0099-new.md").write_text(
            clean.replace("\n## Context", f"- **{relation}:** [0001](0001-old.md)\n\n## Context"),
            encoding="utf-8",
        )
        assert len(amendment_violations(tmp_path, frozenset())) == 1, relation
