# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The QL 62 mm print measurements live in docs/learnings/print-feasibility.md (#258).

They were measured on a real QL-820NWB; the branch that first held them is deleted after the
merge, so the learnings file must carry every number, font name and approved preview image.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.repo_guard

REPO = Path(__file__).resolve().parents[3]
DOC = REPO / "docs" / "learnings" / "print-feasibility.md"
IMG = REPO / "docs" / "learnings" / "img"
STALE = "docs/design/" + "ql-layout-presets"


def test_print_feasibility_records_the_ql62_measurements() -> None:
    text = DOC.read_text(encoding="utf-8")
    for needle in (
        "QL 62 mm across the tape width",
        "Compact",
        "Small QR",
        "Standard",
        "696",
        "18.8 mm",
        "21.9 mm",
        "about 3 mm",
        "42 %",
        "55 %",
        "IBM Plex Mono",
        "Atkinson Hyperlegible Next",
    ):
        assert needle in text, needle
    rows = {
        line.split("|")[1].strip().split(" (")[0]: line
        for line in text.splitlines()
        if line.startswith(("| Compact", "| Small QR", "| Standard"))
    }
    expected = {
        "Compact": ("18.8 mm", "16.8 mm", "2 modules"),
        "Small QR": ("18.8 mm", "19.8 mm"),
        "Standard": ("21.9 mm", "26.0 mm"),
    }
    for preset, values in expected.items():
        for value in values:
            assert value in rows[preset], (preset, value)
    feed = text.split("## Feed between labels", 1)[1]
    assert any(
        "QL-820NWB" in r and "about 3 mm" in r for r in feed.splitlines() if r.startswith("|")
    )
    for name in ("compact", "small-qr", "standard"):
        assert (IMG / f"ql62-across-{name}.png").is_file(), name


def test_no_shipped_file_points_at_the_deleted_preset_directory() -> None:
    this_file = Path(__file__).resolve()
    offenders = []
    for root in ("backend/app", "backend/tests", "frontend/src", "website/openapi"):
        for path in (REPO / root).rglob("*"):
            if not path.is_file() or path.resolve() == this_file:
                continue
            if path.suffix not in {".py", ".ts", ".tsx", ".json", ".md", ".yaml", ".yml"}:
                continue
            if STALE in path.read_text(encoding="utf-8", errors="ignore"):
                offenders.append(str(path.relative_to(REPO)))
    assert not offenders, offenders
