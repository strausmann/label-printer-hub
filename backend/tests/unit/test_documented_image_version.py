# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Every copyable install example pins the same, current image version.

A newcomer copies the start page, the install compose or ``examples/`` literally. In 1.8.0-rc.1
all of them still pinned 1.6.0, which installs a hub without the features the docs describe. This
guard keeps the pins in one value and ties that value to the release history:

* all pins are one plain ``x.y.z`` version (an ``-rc.N`` example is skipped on purpose),
* its minor is not older than the newest release in ``CHANGELOG.md``,
* its minor is not older than the newest ``release-notes/<x.y.z>.md``, which is written on the
  milestone branch before the merge, so the bump happens in the milestone that ships the version.

Patch releases do not fail it: a pin on ``x.y.0`` still installs a hub of the current minor.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.repo_guard

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "website" / "src" / "content" / "docs"

# Pages a newcomer copies from, in both languages. Upgrade guides keep their historical versions.
COPYABLE = [
    ROOT / "examples" / ".env.example",
    *sorted((ROOT / "examples").glob("compose.*.yml")),
    DOCS / "index.mdx",
    DOCS / "de" / "index.mdx",
    DOCS / "install" / "index.md",
    DOCS / "de" / "install" / "index.md",
    DOCS / "integrations" / "index.md",
    DOCS / "de" / "integrations" / "index.md",
]

# ``labelyard:1.8.0``, ``labelyard:${HUB_VERSION:-1.8.0}`` and ``HUB_VERSION=1.8.0``.
PIN = re.compile(
    r"strausmann/labelyard:(?:\$\{HUB_VERSION:-)?(?P<a>[^}\s`'\"]+)|^HUB_VERSION=(?P<b>\S+)",
    re.MULTILINE,
)
PRE_RELEASE = re.compile(r"-rc\.\d+$")
PLAIN = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
CHANGELOG_VERSION = re.compile(r"^## \[(\d+)\.(\d+)\.(\d+)\]", re.MULTILINE)


def _pins() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in COPYABLE:
        for match in PIN.finditer(path.read_text(encoding="utf-8")):
            value = match.group("a") or match.group("b")
            if PRE_RELEASE.search(value):
                continue  # "Testing a release candidate" shows an rc tag on purpose
            found.setdefault(value, set()).add(str(path.relative_to(ROOT)))
    return found


def _minor(version: str) -> tuple[int, int]:
    match = PLAIN.match(version)
    assert match, version
    return int(match.group(1)), int(match.group(2))


def _newest_minor() -> tuple[int, int]:
    changelog = (ROOT / "CHANGELOG.md").read_text()
    releases = [(int(a), int(b)) for a, b, _ in CHANGELOG_VERSION.findall(changelog)]
    notes = [_minor(p.stem) for p in (ROOT / "release-notes").glob("*.md") if PLAIN.match(p.stem)]
    return max(releases + notes)


def test_every_copyable_page_pins_an_image() -> None:
    files = {f for files in _pins().values() for f in files}
    missing = [str(p.relative_to(ROOT)) for p in COPYABLE if str(p.relative_to(ROOT)) not in files]
    # compose.backend-only.yml builds the local ``labelyard:dev`` image, it pins nothing.
    assert missing == ["examples/compose.backend-only.yml"], missing


def test_all_pins_are_one_plain_version() -> None:
    pins = _pins()
    assert len(pins) == 1, f"different pins: {pins}"
    (version,) = pins
    assert PLAIN.match(version), f"not a plain release version: {version}"


def test_pin_is_not_older_than_the_newest_minor() -> None:
    (version,) = _pins()
    assert _minor(version) >= _newest_minor(), (
        f"examples pin {version}, but {_newest_minor()} is released or has release notes; "
        "bump the pin in every file of COPYABLE"
    )
