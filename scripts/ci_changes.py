#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Map the paths a pull request changes to the CI areas that have to run.

Areas: backend, web, docker, usb_bridge. Every changed path is matched against the rules below;
the areas of all matching rules are added up. A path that matches no rule adds every area
(fail-safe: an unknown file may be read by anything). A rule with no areas marks a path that no
CI job reads on a selective run.

Pushes and pull requests that merge a ``milestone/*`` branch into ``main`` run everything.

Usage: python3 scripts/ci_changes.py --event E --base-ref B --head-ref H [--base SHA --head SHA]

Writes one ``<area>=true|false`` line per area to the file named by $GITHUB_OUTPUT (stdout when
unset). Exits non-zero, without writing anything, when git fails.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

AREAS: tuple[str, ...] = ("backend", "web", "docker", "usb_bridge")

_ALL = frozenset(AREAS)
_NONE: frozenset[str] = frozenset()

# (patterns, areas). A pattern ending in "/" is a directory prefix, anything else an exact path.
# Rules add up: a path may match several (for example docs/ and one docs/ file with an area).
_RULES: tuple[tuple[tuple[str, ...], frozenset[str]], ...] = (
    (
        (
            ".github/workflows/",
            ".github/actions/",
            "scripts/ci_changes.py",
            "codecov.yml",
            "backend/pyproject.toml",
            "frontend/package.json",
            "frontend/pnpm-lock.yaml",
            "frontend/.nvmrc",
            "package.json",
            "Makefile",
            "licence-policy.yml",
        ),
        _ALL,
    ),
    (("backend/",), frozenset({"backend", "docker"})),
    (
        (
            "frontend/",
            # Byte-compared by frontend/src/pwa.test.ts.
            "docs/brand/labelyard/",
            # Read by frontend/src/licences/build.test.ts.
            "docs/licence-test-vectors.json",
            # Files outside frontend/ that frontend tests read; scripts/test_frontend_reads_map_to_web.py
            # fails when a test reads one that is not listed here.
            # StillOff.test.tsx: link anchors against the headings of the docs page.
            "website/src/content/docs/using/calibration.mdx",
            "website/src/content/docs/de/using/calibration.mdx",
            # export.test.tsx: the generated figures.
            "website/src/assets/guide/",
            # feedbackLink.test.ts: the form fields of the template.
            ".github/ISSUE_TEMPLATE/sheet-type-feedback.yml",
            # build.test.ts (Content-Security-Policy) and CalibrationSchematic.scale.test.tsx (scale).
            "backend/app/web/spa.py",
            "backend/app/calibration/scale.py",
            # e2e/about.spec.ts copies it into the built licences.
            "LICENSE",
        ),
        frozenset({"web", "docker"}),
    ),
    (
        (
            ".dockerignore",
            "licences/",
            "LICENSE",
            "THIRD_PARTY_NOTICES.md",
            "scripts/licence_snapshot.py",
        ),
        frozenset({"docker"}),
    ),
    (("examples/usb-bridge/",), frozenset({"usb_bridge"})),
    # Read only by jobs that always run, or by none.
    (
        (
            "docs/",
            "website/",
            "examples/",
            "release-notes/",
            "dev/",
            "scripts/",
            "LICENSES/",
            "README.md",
            "CONTRIBUTING.md",
            "CHANGELOG.md",
            "CLA.md",
            "CODE_OF_CONDUCT.md",
            "SECURITY.md",
            "CLAUDE.md",
            "REUSE.toml",
            ".releaserc.json",
            "commitlint.config.cjs",
            ".vale.ini",
            ".vale/",
            ".github/ISSUE_TEMPLATE/",
            ".github/PULL_REQUEST_TEMPLATE.md",
            ".github/copilot-instructions.md",
            ".github/labels.yml",
            ".github/CODEOWNERS",
            ".github/dependabot.yml",
            ".github/dockerhub/",
            ".github/release-tools/",
            ".gemini/",
            ".well-known/",
        ),
        _NONE,
    ),
)


def _matches(path: str, pattern: str) -> bool:
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return path == pattern


def areas_for(paths: Iterable[str]) -> frozenset[str]:
    """Return the areas that have to run for the given changed paths."""
    areas: set[str] = set()
    for path in paths:
        matched = False
        for patterns, rule_areas in _RULES:
            if any(_matches(path, p) for p in patterns):
                matched = True
                areas |= rule_areas
        if not matched:
            areas |= _ALL
    return frozenset(areas)


def run_all(event: str, base_ref: str, head_ref: str) -> bool:
    """Return True when the event runs every area regardless of the changed paths."""
    if event == "push":
        return True
    return event == "pull_request" and head_ref.startswith("milestone/") and base_ref == "main"


def changed_paths(base: str, head: str, cwd: Path | None = None) -> list[str]:
    """Return the paths changed between ``base`` and ``head`` (merge-base diff).

    Renames are reported as a delete plus an add, so a file moved out of an area still
    selects that area. Output is NUL-separated: no quoting of spaces or non-ASCII names.
    """
    result = subprocess.run(
        ["git", "diff", "--no-renames", "--name-only", "-z", f"{base}...{head}"],
        cwd=cwd,
        check=True,
        capture_output=True,
    )
    return [p.decode("utf-8") for p in result.stdout.split(b"\0") if p]


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--event", required=True)
    parser.add_argument("--base-ref", default="")
    parser.add_argument("--head-ref", default="")
    parser.add_argument("--base", default="")
    parser.add_argument("--head", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    # Fail-safe: only an explicit pull_request with both SHAs may select areas. Any other event
    # or an empty SHA would make git diff compare HEAD with itself and select nothing.
    selective = args.event == "pull_request" and bool(args.base) and bool(args.head)
    if not selective or run_all(args.event, args.base_ref, args.head_ref):
        selected = _ALL
    else:
        try:
            selected = areas_for(changed_paths(args.base, args.head))
        except (subprocess.CalledProcessError, OSError, UnicodeDecodeError) as exc:
            detail = getattr(exc, "stderr", b"") or b""
            print(
                f"ci_changes: cannot list changed paths: {exc}\n{detail.decode(errors='replace')}",
                file=sys.stderr,
            )
            return 1
    lines = "".join(f"{area}={'true' if area in selected else 'false'}\n" for area in AREAS)
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(lines)
    else:
        sys.stdout.write(lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
