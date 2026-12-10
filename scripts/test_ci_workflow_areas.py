# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for the per-area wiring of .github/workflows/ci.yml (#510).

Pull requests run only the heavy jobs for the areas they touch. The ``changes`` job maps the
changed paths to areas (scripts/ci_changes.py); the heavy jobs read its outputs. These tests pin
the wiring that no behavioural test can reach without a GitHub runner: the exact fail-open
condition, which jobs always run, and that splitting the former ``web`` job lost no step.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"

AREAS = ("backend", "web", "docker", "usb_bridge")

# The fail-open template: a failed or skipped `changes` job runs everything.
CONDITION = "${{ !cancelled() && (needs.changes.result != 'success' || %s) }}"


def _only(area: str) -> str:
    return f"needs.changes.outputs.{area} == 'true'"


# job -> the output expression(s) that select it
HEAVY = {
    "python": [_only("backend")],
    "swatch-text-metrics": [_only("backend")],
    "web": [_only("web")],
    "web-e2e": [_only("backend"), _only("web")],
    "docker-build": [_only("docker")],
    "usb-bridge": [_only("usb_bridge")],
}
ALWAYS = ("scripts", "brand-guard", "privacy-scan", "reuse", "repo-guards")

# Every step name and every action of the former single `web` job (ci.yml before #510).
FORMER_WEB_STEPS = {
    "Install dependencies",
    "Typecheck",
    "Lint",
    "Unit tests (coverage threshold 70)",
    "Unit tests of the build scripts",
    "Install backend (for the OpenAPI export)",
    "API types are up to date",
    "Build",
    "Built output checks (external font URLs, licence gate)",
    "Install the browser",
    "End-to-end tests",
    "Component layout checks",
    "Keep the Playwright report",
}
FORMER_WEB_ACTIONS = {
    "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
    "pnpm/action-setup@73e46992e05b19abd31f2f3c20e0e7370d762115",
    "actions/setup-node@949feb2413d6458794dcd2491c4babbbce0c15c1",
    "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
    "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
}


def _jobs() -> dict:
    return yaml.safe_load(CI_YML.read_text(encoding="utf-8"))["jobs"]


def _step_names(job: dict) -> set[str]:
    return {s["name"] for s in job["steps"] if "name" in s}


def _actions(job: dict) -> set[str]:
    return {s["uses"].split(" ")[0] for s in job["steps"] if "uses" in s}


def _needs(job: dict) -> list[str]:
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


def _step(job: dict, name: str) -> dict:
    return next(s for s in job["steps"] if s.get("name") == name)


class ChangesJobTest(unittest.TestCase):
    def test_changes_job_checks_out_full_history(self) -> None:
        job = _jobs()["changes"]
        checkout = next(s for s in job["steps"] if "checkout" in s.get("uses", ""))
        self.assertEqual(checkout["with"]["fetch-depth"], 0)
        self.assertIs(checkout["with"]["persist-credentials"], False)
        ids = [s["id"] for s in job["steps"] if "id" in s]
        self.assertEqual(len(ids), 1, "exactly one step carries an id: the CLI step")
        for area in AREAS:
            self.assertEqual(job["outputs"][area], f"${{{{ steps.{ids[0]}.outputs.{area} }}}}")

    def test_no_expression_inside_the_changes_script(self) -> None:
        for step in _jobs()["changes"]["steps"]:
            self.assertNotIn("${{", step.get("run", ""), "pass values through env:")


class HeavyJobConditionTest(unittest.TestCase):
    def test_heavy_jobs_have_the_exact_fail_open_condition(self) -> None:
        jobs = _jobs()
        for name, outputs in HEAVY.items():
            job = jobs[name]
            self.assertIn("changes", _needs(job), name)
            want = CONDITION % " || ".join(outputs)
            self.assertEqual(" ".join(str(job["if"]).split()), want, name)

    def test_always_jobs_do_not_depend_on_changes(self) -> None:
        jobs = _jobs()
        for name in ALWAYS:
            self.assertIn(name, jobs)
            self.assertNotIn("changes", _needs(jobs[name]), name)
            self.assertNotIn("if", jobs[name], name)


class WebSplitTest(unittest.TestCase):
    def test_web_split_keeps_every_former_step_and_action(self) -> None:
        web, e2e = _jobs()["web"], _jobs()["web-e2e"]
        self.assertTrue(FORMER_WEB_STEPS <= _step_names(web) | _step_names(e2e))
        self.assertTrue(FORMER_WEB_ACTIONS <= _actions(web) | _actions(e2e))
        for job in (web, e2e):
            self.assertEqual(job["defaults"]["run"]["working-directory"], "frontend")

    def test_each_step_lives_in_the_right_half(self) -> None:
        web, e2e = _jobs()["web"], _jobs()["web-e2e"]
        for name in (
            "API types are up to date",
            "End-to-end tests",
            "Keep the Playwright report",
            "Install the browser",
            "Component layout checks",
        ):
            self.assertIn(name, _step_names(e2e))
            self.assertNotIn(name, _step_names(web))
        self.assertIn("Unit tests (coverage threshold 70)", _step_names(web))
        self.assertNotIn("Unit tests (coverage threshold 70)", _step_names(e2e))
        self.assertIn("actions/setup-python", " ".join(_actions(e2e)))
        self.assertNotIn("actions/setup-python", " ".join(_actions(web)))
        self.assertEqual(
            _step(web, "Built output checks (external font URLs, licence gate)")["env"][
                "REQUIRE_DIST"
            ],
            "1",
        )
        self.assertNotIn("Build", _step_names(e2e))


class RepoGuardsTest(unittest.TestCase):
    def test_repo_guards_runs_the_marked_tests(self) -> None:
        runs = [s.get("run", "") for s in _jobs()["repo-guards"]["steps"]]
        self.assertTrue(any("repo_guard and not slow and not swatch_reference" in r for r in runs))


class CodecovCarryForwardTest(unittest.TestCase):
    def test_backend_coverage_is_carried_forward(self) -> None:
        config = yaml.safe_load((REPO_ROOT / "codecov.yml").read_text(encoding="utf-8"))
        flags = config["flag_management"]["individual_flags"]
        self.assertIn({"name": "backend", "carryforward": True}, flags)
        upload = _step(_jobs()["python"], "Upload coverage to Codecov")
        self.assertEqual(upload["with"]["flags"], "backend")


if __name__ == "__main__":
    unittest.main()
