# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Guard: every test module that reads files outside ``backend/`` carries the ``repo_guard`` marker.

The ``repo-guards`` CI job runs ``pytest -m repo_guard`` on every pull request, because a change
outside ``backend/`` (a workflow, a licence file, an ADR) can break these tests while the
path-selected ``python`` job is skipped (#510). A module that reads the repository but lacks the
marker would then pass unnoticed.

How a module is recognised, per file, from its source text:

* it mentions ``REPO_ROOT`` or ``git ls-files``; or
* it climbs from ``Path(__file__)`` with ``parents[N]`` or a chain of ``.parent`` and reaches
  above ``backend/``. N is evaluated per file: ``tests/unit/x.py`` has three path parts below
  ``backend/``, so ``parents[3]`` is the repository root; ``tests/integration/api/x.py`` has four,
  so ``parents[3]`` is still ``backend/``; or
* a name bound to a ``parents[N]`` that is exactly ``backend/`` and then used with ``.parent``
  (``BACKEND = Path(__file__).resolve().parents[2]`` then ``REPO = BACKEND.parent``), or
  ``parents[N].parent`` on one line.

What this cannot see, and why no behavioural test is possible (a test would have to run every
module with a spy on ``open`` and know which paths count as "outside"; that is the CI job itself):

* paths built from strings such as ``"../frontend/dist"``;
* ``conftest.py`` and ``tests/helpers/`` (only ``test_*.py`` is scanned);
* a ``REPO_ROOT`` or ``parents[N]`` that appears only in a comment or string (a false positive:
  the module is flagged although it reads nothing outside; mark it or reword the comment);
* this file itself, which quotes the patterns and is skipped.
"""

from __future__ import annotations

import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
TESTS = BACKEND / "tests"

_NAME_PATTERNS = (re.compile(r"\bREPO_ROOT\b"), re.compile(r"git ls-files"))
_PARENTS_INDEX = re.compile(r"\bparents\[(\d+)\]")
_PARENT_CHAIN = re.compile(r"Path\(__file__\)(?:\.resolve\(\))?((?:\.parent)+)")
_PARENTS_ASSIGN = re.compile(
    r"^\s*(\w+)\s*=\s*Path\(__file__\)(?:\.resolve\(\))?\.parents\[(\d+)\]\s*$"
)
_PARENTS_THEN_PARENT = re.compile(r"\bparents\[(\d+)\]\.parent\b")
_MARKED = re.compile(r"^pytestmark\s*=\s*(?:\[[^\]]*)?pytest\.mark\.repo_guard", re.MULTILINE)


def reads_outside_backend(rel: Path, source: str) -> int | None:
    """Return the 1-based line of the first sign that ``source`` reaches above ``backend/``.

    ``rel`` is the module's path relative to ``backend/``. Returns None when it shows none.
    """
    depth = len(rel.parts)  # parents[depth] is the repository root (rel includes the file name)
    backend_names: set[str] = set()  # names bound to parents[N] that is exactly backend/
    for number, line in enumerate(source.splitlines(), start=1):
        assign = _PARENTS_ASSIGN.match(line)
        if assign and int(assign.group(2)) == depth - 1:
            backend_names.add(assign.group(1))
        if any(re.search(rf"\b{re.escape(n)}\.parent\b", line) for n in backend_names):
            return number
        if any(int(m.group(1)) == depth - 1 for m in _PARENTS_THEN_PARENT.finditer(line)):
            return number
        if any(p.search(line) for p in _NAME_PATTERNS):
            return number
        for match in _PARENTS_INDEX.finditer(line):
            if int(match.group(1)) >= depth:
                return number
        for match in _PARENT_CHAIN.finditer(line):
            # n x ".parent" from the file equals parents[n - 1]
            if match.group(1).count(".parent") - 1 >= depth:
                return number
    return None


def is_marked(source: str) -> bool:
    return _MARKED.search(source) is not None


def test_every_module_reading_outside_backend_is_marked() -> None:
    unmarked = []
    for path in sorted(TESTS.rglob("test_*.py")):
        if path == Path(__file__).resolve():
            continue
        source = path.read_text(encoding="utf-8")
        line = reads_outside_backend(path.relative_to(BACKEND), source)
        if line is not None and not is_marked(source):
            unmarked.append(f"{path.relative_to(BACKEND)}:{line}")
    assert not unmarked, (
        "These modules read files outside backend/ but do not set "
        "`pytestmark = pytest.mark.repo_guard` (or a list containing it): " + ", ".join(unmarked)
    )


def test_depth_is_evaluated_per_file() -> None:
    source = "ROOT = Path(__file__).resolve().parents[3]\n"
    # tests/integration/api/x.py: parents[3] is backend/ -> not outside
    assert reads_outside_backend(Path("tests/integration/api/x.py"), source) is None
    # tests/unit/x.py: parents[3] is the repository root -> outside
    assert reads_outside_backend(Path("tests/unit/x.py"), source) == 1
    # tests/unit/scripts/test_licence_report.py: parents[4] is the repository root
    deep = "REPO = Path(__file__).resolve().parents[4]\n"
    assert reads_outside_backend(Path("tests/unit/scripts/test_licence_report.py"), deep) == 1
    assert (
        reads_outside_backend(Path("tests/unit/scripts/x.py"), "p = Path(__file__).parents[3]\n")
        is None
    )


def test_other_signs_are_recognised() -> None:
    assert reads_outside_backend(Path("tests/unit/x.py"), "a = 1\nb = REPO_ROOT / 'x'\n") == 2
    assert (
        reads_outside_backend(Path("tests/unit/x.py"), "run(['git', 'ls-files'])\n") is None
    )  # split form
    assert reads_outside_backend(Path("tests/unit/x.py"), "run('git ls-files')\n") == 1
    chain = "p = Path(__file__).parent.parent.parent.parent / 'x'\n"
    assert reads_outside_backend(Path("tests/unit/x.py"), chain) == 1
    assert (
        reads_outside_backend(Path("tests/unit/x.py"), "p = Path(__file__).parent.parent.parent\n")
        is None
    )


def test_marker_detection() -> None:
    assert is_marked("import pytest\n\npytestmark = pytest.mark.repo_guard\n")
    assert is_marked("pytestmark = [pytest.mark.asyncio, pytest.mark.repo_guard]\n")
    assert not is_marked("pytestmark = pytest.mark.asyncio\n")
    assert not is_marked("# pytestmark = pytest.mark.repo_guard\n")


def test_parent_of_the_backend_directory_is_recognised() -> None:
    rel = Path("tests/unit/x.py")  # parents[2] is backend/
    bound = "BACKEND = Path(__file__).resolve().parents[2]\nREPO = BACKEND.parent\n"
    assert reads_outside_backend(rel, bound) == 2
    assert reads_outside_backend(rel, "r = Path(__file__).resolve().parents[2].parent\n") == 1
    # backend/ itself is fine, and so is another name's .parent
    assert reads_outside_backend(rel, "BACKEND = Path(__file__).resolve().parents[2]\n") is None
    assert reads_outside_backend(rel, "B = Path(__file__).parents[1]\nX = B.parent\n") is None
    # tests/integration/api/x.py: backend/ is parents[3]
    deep = Path("tests/integration/api/x.py")
    assert reads_outside_backend(deep, "B = Path(__file__).parents[3]\nR = B.parent\n") == 2
