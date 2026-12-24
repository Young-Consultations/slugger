"""Focused fixtures; not executed during source-only preparation."""

import copy
import json
import unittest
from pathlib import Path

from task_package import assess_and_propose


class TaskPackageTests(unittest.TestCase):
    def setUp(self):
        self.sample = json.loads(
            Path(__file__).with_name("example.json").read_text(encoding="utf-8")
        )

    def test_deterministic_proposed_feature(self):
        actual = assess_and_propose(self.sample)
        reordered = copy.deepcopy(self.sample)
        reordered["context"]["files"].reverse()
        self.assertEqual(actual, assess_and_propose(reordered))
        self.assertEqual("proposed", actual["status"])
        self.assertEqual("none", actual["authorization"])
        self.assertEqual(
            ["chatgpt-task"], actual["portfolio_issue"]["suggested_labels"]
        )
        self.assertIn("### Executor\nhuman", actual["portfolio_issue"]["body"])
        self.assertIn(
            "### Sensitivity declaration\nreview-required",
            actual["portfolio_issue"]["body"],
        )
        self.assertIn("### Parallel-safe\nno", actual["portfolio_issue"]["body"])
        self.assertFalse(actual["snapshot"]["observed_in_scope"])
        self.assertEqual(
            sorted(self.sample["request"]["affected_paths"]),
            actual["snapshot"]["unobserved_in_scope"],
        )
        self.assertTrue(any("Partial inventory" in v for v in actual["risks"]))

    def test_defect_reproduces_failure(self):
        self.sample["request"]["kind"] = "Bug fix"
        result = assess_and_propose(self.sample)
        self.assertTrue(
            any("failing regression" in s for s in result["implementation_plan"])
        )
        self.assertIn("### Task type\nBug fix", result["portfolio_issue"]["body"])

    def test_exact_observed_path_and_blob(self):
        path = self.sample["request"]["affected_paths"][0]
        record = {"path": path, "blob": "a" * 40}
        self.sample["context"]["files"].append(record)
        result = assess_and_propose(self.sample)
        self.assertEqual([record], result["snapshot"]["observed_in_scope"])
        self.assertTrue(
            all(p != path for p in result["snapshot"]["unobserved_in_scope"])
        )

    def test_invalid_and_protected_scope(self):
        for path in (
            "../secret",
            "product/../x",
            "product//x",
            "product/./x",
            ".github/workflows/ci.yml",
            "scripts/codex_target_adapter.py",
            "tests/test_conformance.py",
            "docs/VISION.md",
            "/product/x",
            "product/x\\y",
        ):
            with self.subTest(path=path):
                bad = copy.deepcopy(self.sample)
                bad["request"]["affected_paths"] = [path]
                with self.assertRaises(ValueError):
                    assess_and_propose(bad)

    def test_reject_missing_scope_and_bad_commit(self):
        for key in ("acceptance_criteria", "testing_requirements", "affected_paths"):
            with self.subTest(key=key):
                bad = copy.deepcopy(self.sample)
                bad["request"][key] = []
                with self.assertRaises(ValueError):
                    assess_and_propose(bad)
        bad = copy.deepcopy(self.sample)
        bad["context"]["commit"] = "main"
        with self.assertRaises(ValueError):
            assess_and_propose(bad)

    def test_no_heading_injection(self):
        for objective in (
            "example\n### Executor\ncodex",
            "example\u2028### Executor",
            "### Project",
            "bad\u200bvalue",
        ):
            with self.subTest(objective=objective):
                bad = copy.deepcopy(self.sample)
                bad["request"]["objective"] = objective
                with self.assertRaises(ValueError):
                    assess_and_propose(bad)

    def test_unknown_fields_and_duplicate_paths_denied(self):
        bad = copy.deepcopy(self.sample)
        bad["request"]["status"] = "approved"
        with self.assertRaises(ValueError):
            assess_and_propose(bad)
        bad = copy.deepcopy(self.sample)
        bad["context"]["files"].append(bad["context"]["files"][0])
        with self.assertRaises(ValueError):
            assess_and_propose(bad)

    def test_never_claim_low_risk(self):
        self.sample["request"]["declared_risk"] = "low"
        result = assess_and_propose(self.sample)
        self.assertEqual("low", result["declared_risk"])
        self.assertEqual("medium", result["proposed_risk"])

    def test_other_repositories_rejected(self):
        self.sample["context"]["repository"] = "Young-Consultations/.github"
        with self.assertRaises(ValueError):
            assess_and_propose(self.sample)


if __name__ == "__main__":
    unittest.main()
