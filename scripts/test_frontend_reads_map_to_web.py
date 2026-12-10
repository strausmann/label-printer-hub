# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Guard: every file a frontend test or script reads outside ``frontend/`` selects the ``web`` area.

CI runs the web jobs only when ``scripts/ci_changes.py`` maps a changed path to ``web`` (#510). A
frontend test that reads ``website/...mdx`` or ``backend/.../spa.py`` breaks when that file changes,
but a pull request touching only that file would skip the web jobs unless a rule maps it.

How a read is recognised, per file under ``frontend/src``, ``frontend/e2e`` and ``frontend/scripts``
(``.ts``, ``.tsx``, ``.js``, ``.mjs``), from the source text:

* a ``resolve(...)`` or ``join(...)`` call whose first argument is ``__dirname``,
  ``import.meta.dirname``, ``process.cwd()`` (the tests run in ``frontend/``) or a variable that an
  earlier ``const x = resolve(...)`` in the same file evaluated to a path;
* a ``here(...)`` helper call in a file that defines ``const here = ... resolve(__dirname, ...)``;
* a literal ``"../..."`` first argument of ``readFileSync``/``readdirSync``/``existsSync``/
  ``copyFileSync`` (relative to ``frontend/``).

The string-literal arguments are joined and normalised against the file's directory. A target
inside ``frontend/`` is fine. When an argument is not a literal (a loop variable), the literals of
the same file that look like relative file names (``using/calibration.mdx``) are tried as the tail;
without any, the directory prefix itself must map to ``web``. A path without an extension counts as a
directory unless it is listed in ``EXTENSIONLESS_FILES``.

What this cannot see: paths computed in other ways (template strings, concatenation, a base that
comes from a function or another module), reads in comments or in strings that are not path
arguments (false positives are possible: reword the comment), and ``frontend/playwright*.ts`` and
config files at the top of ``frontend/`` (only the three directories above are scanned).

``MANUAL_ONLY`` lists targets that only the manually started screenshot workflow
(``.github/workflows/screenshots.yml``) writes or reads; no CI job on a pull request touches them.
"""

import posixpath
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ci_changes import areas_for  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = ("frontend/src", "frontend/e2e", "frontend/scripts")
SUFFIXES = {".ts", ".tsx", ".js", ".mjs"}
EXTENSIONLESS_FILES = ("LICENSE", "Makefile")
MANUAL_ONLY = ("docs/screenshots", "website/src/assets/screens")

_STR = r"""(?:"([^"\n]*)"|'([^'\n]*)'|`([^`\n$]*)`)"""
_STR_RE = re.compile(r"^\s*" + _STR + r"\s*$")
_CALL_RE = re.compile(r"(?<![\w.])(resolve|join|here)\(((?:[^()]|\([^()]*\))*)\)")
_ASSIGN_RE = re.compile(r"(?:const|let)\s+(\w+)\s*(?::[^=]+)?=\s*$")
_FS_RE = re.compile(r"\b(?:readFileSync|readdirSync|existsSync|copyFileSync)\(\s*" + _STR)
_FILE_LIKE = re.compile(r"^\w[\w.-]*(?:/[\w.-]+)*\.\w+$")
_BASES = ("__dirname", "import.meta.dirname")


def _literal(arg: str) -> str | None:
    match = _STR_RE.match(arg)
    if match is None:
        return None
    return next(g for g in match.groups() if g is not None)


def _split(args: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for ch in args:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    if current.strip():
        parts.append(current)
    return parts


def find_reads(rel: str, source: str) -> list[tuple[int, str, bool]]:
    """Return (line, repo-relative target, dynamic) for each read that leaves ``frontend/``.

    ``dynamic`` is True when the path ends in a non-literal part and the target is a directory.
    """
    file_dir = posixpath.dirname(rel)
    variables: dict[str, str] = {}
    has_here = re.search(r"const here\s*=", source) is not None
    found: list[tuple[int, str, bool]] = []

    def check(line: int, target: str, dynamic: bool) -> None:
        target = posixpath.normpath(target)
        if target.startswith("..") or target == "frontend" or target.startswith("frontend/"):
            return
        found.append((line, target, dynamic))

    for match in _CALL_RE.finditer(source):
        name, args = match.group(1), _split(match.group(2))
        line = source.count("\n", 0, match.start()) + 1
        if name == "here":
            if not has_here or not args or (lit := _literal(args[0])) is None:
                continue
            check(line, posixpath.join(file_dir, lit), False)
            continue
        if not args:
            continue
        first = args[0].strip()
        if first in _BASES:
            base = file_dir
        elif first == "process.cwd()":
            base = "frontend"
        elif first in variables:
            base = variables[first]
        else:
            continue
        dynamic = False
        for arg in args[1:]:
            lit = _literal(arg)
            if lit is None:
                dynamic = True
                break
            base = posixpath.join(base, lit)
        base = posixpath.normpath(base)
        before = source[: match.start()].rsplit("\n", 1)[-1]
        assign = _ASSIGN_RE.search(before)
        if assign and not dynamic:
            variables[assign.group(1)] = base
        check(line, base, dynamic)
    for match in _FS_RE.finditer(source):
        lit = next(g for g in match.groups() if g is not None)
        if lit.startswith("../"):
            line = source.count("\n", 0, match.start()) + 1
            check(line, posixpath.join("frontend", lit), False)
    return found


def _candidates(source: str) -> list[str]:
    literals = (m.group(1) or m.group(2) or m.group(3) or "" for m in re.finditer(_STR, source))
    return [s for s in literals if _FILE_LIKE.match(s)]


def unmapped(rel: str, source: str) -> list[tuple[int, str]]:
    """Return (line, target) for each read of ``source`` whose target does not select ``web``."""
    bad: list[tuple[int, str]] = []
    for line, target, dynamic in find_reads(rel, source):
        if any(target == m or target.startswith(m + "/") for m in MANUAL_ONLY):
            continue
        if dynamic:
            tails = _candidates(source) or ["_"]
            targets = [posixpath.join(target, t) for t in tails]
        elif "." not in posixpath.basename(target) and target not in EXTENSIONLESS_FILES:
            targets = [target + "/_"]  # a directory: any file below it
        else:
            targets = [target]
        for t in targets:
            if "web" not in areas_for([t]):
                bad.append((line, t))
    return bad


class FrontendReadsMapToWebTest(unittest.TestCase):
    def test_every_read_outside_frontend_selects_web(self) -> None:
        problems: list[str] = []
        for scan in SCAN_DIRS:
            for path in sorted((REPO_ROOT / scan).rglob("*")):
                if (
                    path.suffix not in SUFFIXES
                    or "node_modules" in path.parts
                    or not path.is_file()
                ):
                    continue
                rel = path.relative_to(REPO_ROOT).as_posix()
                for line, target in unmapped(rel, path.read_text(encoding="utf-8")):
                    problems.append(
                        f"{rel}:{line} reads {target}, which does not select the web area"
                    )
        self.assertEqual(
            problems,
            [],
            "Map these paths to web in _RULES of scripts/ci_changes.py:\n" + "\n".join(problems),
        )

    def test_detects_dirname_resolve(self) -> None:
        src = 'const f = resolve(__dirname, "../../../website/y.txt");\n'
        self.assertEqual(unmapped("frontend/src/a/b.test.ts", src), [(1, "website/y.txt")])

    def test_detects_import_meta_dirname_and_cwd(self) -> None:
        src = 'a(resolve(import.meta.dirname, "..", "..", "website", "q.yml"));\nb(resolve(process.cwd(), "../examples/s.py"));\n'
        self.assertEqual(
            unmapped("frontend/src/b.test.ts", src), [(1, "website/q.yml"), (2, "examples/s.py")]
        )

    def test_follows_a_variable_base_and_a_here_helper(self) -> None:
        src = (
            "const here = (p: string) => resolve(__dirname, p);\n"
            'const root = resolve(__dirname, "..", "..");\n'
            'x(resolve(root, "..", "website", "k.yml"));\n'
            'y(here("../../../docs/z.json"));\n'
        )
        self.assertEqual(
            unmapped("frontend/src/c/d.test.ts", src), [(3, "website/k.yml"), (4, "docs/z.json")]
        )

    def test_inside_frontend_and_manual_only_are_fine(self) -> None:
        src = 'a(resolve(__dirname, "..", "dist"));\nb(resolve(__dirname, "../../../docs/screenshots"));\n'
        self.assertEqual(unmapped("frontend/src/e.test.ts", src), [])

    def test_dynamic_tail_uses_the_file_like_literals(self) -> None:
        src = 'const d = ["a/b.mdx"];\nread(resolve(__dirname, "../../website/x", file));\n'
        self.assertEqual(unmapped("frontend/src/f.test.ts", src), [(2, "website/x/a/b.mdx")])

    def test_mapped_target_passes(self) -> None:
        src = 'a(resolve(__dirname, "../../docs/licence-test-vectors.json"));\n'
        self.assertEqual(unmapped("frontend/src/g/h.test.ts", src), [])


if __name__ == "__main__":
    unittest.main()
