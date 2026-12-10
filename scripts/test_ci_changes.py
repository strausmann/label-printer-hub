# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for scripts/ci_changes.py."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ci_changes import AREAS, areas_for, changed_paths, run_all  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "ci_changes.py"


class AreasFor(unittest.TestCase):
    def test_docs_only_touches_no_area(self):
        paths = ["docs/x.md", "README.md", "website/src/a.mdx", "release-notes/1.9.0.md"]
        self.assertEqual(areas_for(paths), frozenset())

    def test_backend_runs_backend_and_docker_not_web(self):
        self.assertEqual(areas_for(["backend/app/main.py"]), {"backend", "docker"})

    def test_frontend_runs_web_and_docker_not_backend(self):
        self.assertEqual(areas_for(["frontend/src/App.tsx"]), {"web", "docker"})

    def test_unknown_path_runs_everything(self):
        self.assertEqual(areas_for(["some-new-top-level.toml"]), frozenset(AREAS))

    def test_unknown_github_file_runs_everything(self):
        self.assertEqual(areas_for([".github/new-thing.yml"]), frozenset(AREAS))

    def test_manifests_lockfiles_and_workflows_run_everything(self):
        for p in (
            ".github/workflows/ci.yml",
            ".github/actions/setup/action.yml",
            "backend/pyproject.toml",
            "frontend/package.json",
            "frontend/pnpm-lock.yaml",
            "frontend/.nvmrc",
            "package.json",
            "Makefile",
            "codecov.yml",
            "licence-policy.yml",
            "scripts/ci_changes.py",
        ):
            self.assertEqual(areas_for([p]), frozenset(AREAS), p)

    def test_licence_files_run_docker(self):
        for p in (
            "licences/snapshot.json",
            "LICENSE",
            "THIRD_PARTY_NOTICES.md",
            "scripts/licence_snapshot.py",
            ".dockerignore",
        ):
            self.assertIn("docker", areas_for([p]), p)

    def test_brand_and_licence_vectors_run_web(self):
        for p in ("docs/brand/labelyard/logo.svg", "docs/licence-test-vectors.json"):
            self.assertEqual(areas_for([p]), {"web", "docker"}, p)

    def test_files_read_by_frontend_tests_run_web(self):
        for p in (
            "website/src/content/docs/using/calibration.mdx",
            "website/src/content/docs/de/using/calibration.mdx",
            "website/src/assets/guide/crossing.svg",
            ".github/ISSUE_TEMPLATE/sheet-type-feedback.yml",
            "backend/app/web/spa.py",
            "backend/app/calibration/scale.py",
            "LICENSE",
        ):
            self.assertIn("web", areas_for([p]), p)

    def test_other_website_and_template_files_still_touch_nothing(self):
        for p in (
            "website/src/content/docs/using/other.mdx",
            "website/src/assets/screens/x.webp",
            ".github/ISSUE_TEMPLATE/bug.yml",
        ):
            self.assertEqual(areas_for([p]), set(), p)

    def test_usb_bridge(self):
        self.assertEqual(areas_for(["examples/usb-bridge/bridge.py"]), {"usb_bridge"})

    def test_other_examples_and_meta_files_touch_nothing(self):
        for p in (
            "examples/other/a.py",
            "scripts/test_ci_changes.py",
            "dev/x.sh",
            "LICENSES/AGPL-3.0-or-later.txt",
            ".github/ISSUE_TEMPLATE/bug.yml",
            ".github/CODEOWNERS",
            ".github/dockerhub/README.md",
            ".vale/styles/a.yml",
            ".well-known/security.txt",
            "CLAUDE.md",
        ):
            self.assertEqual(areas_for([p]), frozenset(), p)

    def test_rules_add_up_across_paths(self):
        self.assertEqual(
            areas_for(["backend/a.py", "examples/usb-bridge/b.py", "docs/x.md"]),
            {"backend", "docker", "usb_bridge"},
        )

    def test_empty_change_set_touches_nothing(self):
        self.assertEqual(areas_for([]), frozenset())

    def test_path_with_space_and_umlaut(self):
        self.assertEqual(
            areas_for(["backend/tests/fixtures/Grüne Datei.json"]), {"backend", "docker"}
        )


class RunAll(unittest.TestCase):
    def test_push_runs_all(self):
        self.assertTrue(run_all("push", "", ""))

    def test_milestone_pr_into_main_runs_all(self):
        self.assertTrue(run_all("pull_request", "main", "milestone/1.9.0"))

    def test_feature_pr_into_milestone_is_selective(self):
        self.assertFalse(run_all("pull_request", "milestone/1.9.0", "fix/x"))

    def test_fix_pr_into_main_is_selective(self):
        self.assertFalse(run_all("pull_request", "main", "fix/x"))


class GitRepoCase(unittest.TestCase):
    """A throw-away git repository."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True
        ).stdout.strip()

    def write(self, rel: str, text: str = "x\n") -> None:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit_all(self, message: str) -> str:
        self.git("add", "--all")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


class ChangedPaths(GitRepoCase):
    def test_rename_out_of_backend_reports_the_old_path(self):
        self.write("backend/a.py", "print('hello world, long enough to be a rename')\n" * 5)
        base = self.commit_all("seed")
        (self.repo / "docs").mkdir()
        self.git("mv", "backend/a.py", "docs/a.py")
        head = self.commit_all("move")
        paths = changed_paths(base, head, cwd=self.repo)
        self.assertIn("backend/a.py", paths)

    def test_nul_separated_paths_keep_spaces_and_umlauts(self):
        self.write("seed.txt")
        base = self.commit_all("seed")
        self.write("docs/a b.md")
        self.write("docs/grün.md")
        head = self.commit_all("add")
        self.assertEqual(
            sorted(changed_paths(base, head, cwd=self.repo)), ["docs/a b.md", "docs/grün.md"]
        )


class Cli(GitRepoCase):
    def run_cli(self, *args: str, cwd: Path, output: Path | None = None):
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_OUTPUT"}
        if output is not None:
            env["GITHUB_OUTPUT"] = str(output)
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
        )

    def test_docs_only_diff_writes_false_for_every_area(self):
        self.write("seed.txt")
        base = self.commit_all("seed")
        self.write("docs/x.md")
        head = self.commit_all("docs")
        out = self.repo.parent / (self.repo.name + "-out.txt")
        self.addCleanup(lambda: out.unlink(missing_ok=True))
        result = self.run_cli(
            *("--event", "pull_request", "--base-ref", "main", "--head-ref", "fix/x"),
            *("--base", base, "--head", head),
            cwd=self.repo,
            output=out,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            out.read_text(encoding="utf-8").splitlines(), [f"{a}=false" for a in AREAS]
        )

    def test_push_writes_true_without_calling_git(self):
        with tempfile.TemporaryDirectory() as outside:
            result = self.run_cli(
                *("--event", "push", "--base-ref", "", "--head-ref", "main", "--base", ""),
                cwd=Path(outside),
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [f"{a}=true" for a in AREAS])

    def test_pull_request_without_shas_writes_true_for_every_area(self):
        result = self.run_cli(
            *("--event", "pull_request", "--base-ref", "main", "--head-ref", "fix/x"),
            cwd=self.repo,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [f"{a}=true" for a in AREAS])

    def test_unknown_event_writes_true_for_every_area(self):
        self.write("seed.txt")
        sha = self.commit_all("seed")
        result = self.run_cli(
            *("--event", "workflow_dispatch", "--base-ref", "", "--head-ref", "main"),
            *("--base", sha, "--head", sha),
            cwd=self.repo,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [f"{a}=true" for a in AREAS])

    def test_bad_base_sha_exits_non_zero_and_writes_nothing(self):
        self.write("seed.txt")
        head = self.commit_all("seed")
        out = self.repo.parent / (self.repo.name + "-out.txt")
        self.addCleanup(lambda: out.unlink(missing_ok=True))
        result = self.run_cli(
            *("--event", "pull_request", "--base-ref", "main", "--head-ref", "fix/x"),
            *("--base", "0" * 40, "--head", head),
            cwd=self.repo,
            output=out,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(out.exists() and out.read_text(encoding="utf-8"))
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
