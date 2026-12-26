"""Focused fixtures; not executed during source-only preparation."""

import copy
import json
import subprocess
import sys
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

    def consulting_sample(self):
        case = copy.deepcopy(self.sample)
        case["context"] = {
            "repository": "Young-Consultations/consulting-playbook",
            "commit": "47a47a821d80b7081ae66d7030e926b52cd91187",
            "coverage": "partial",
            "files": [
                {
                    "path": "consulting/workbench/workbench.py",
                    "blob": "c185fcbad8e48b932c8b8aa3bb971974517c5326",
                },
                {
                    "path": "consulting/workbench/test_workbench.py",
                    "blob": "648161fdcb68b923b248e240281167d794ee5ed7",
                },
                {
                    "path": "consulting/workbench/README.md",
                    "blob": "6881b0b57b707ae5cee435eb340a2391a2753634",
                },
            ],
        }
        case["request"].update(
            title="Add a concise Workbench intake report",
            objective="Make intake decisions easier to review.",
            problem="Operators must inspect the full assessment output.",
            required_behavior="Print a deterministic sanitized decision summary.",
            acceptance_criteria=["Summary is deterministic and contains no secrets."],
            testing_requirements=["Exercise the actual CLI with a sanitized fixture."],
            affected_paths=[item["path"] for item in case["context"]["files"]],
        )
        return case

    def cli(self, case):
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                str(Path(__file__).with_name("task_package.py")),
            ],
            input=json.dumps(case).encode(),
            capture_output=True,
            timeout=5,
            check=False,
        )

    def test_colocated_test_paths(self):
        case = copy.deepcopy(self.sample)
        source = "product/task-package/task_package.py"
        tests = [
            "product/task-package/test_task_package.py",
            "product/task-package/test_verification_review.py",
            "product/task-package/test_delivery_intent_review.py",
        ]
        case["context"]["files"] = [
            {"path": path, "blob": "a" * 40}
            for path in [source, *tests, "product/task-package/README.md"]
        ]
        case["request"]["affected_paths"] = [source, tests[0]]
        response = self.cli(case)
        self.assertEqual(0, response.returncode)
        self.assertEqual(b"", response.stderr)
        result = json.loads(response.stdout)
        self.assertEqual(3, result["snapshot"]["observed_test_paths"])
        self.assertEqual(2, len(result["snapshot"]["observed_in_scope"]))
        self.assertEqual([], result["snapshot"]["unobserved_in_scope"])
        self.assertTrue(any("Partial inventory" in risk for risk in result["risks"]))
        self.assertTrue(
            any("not independently authenticated" in r for r in result["risks"])
        )
        self.assertFalse(any("No affected test path" in r for r in result["risks"]))
        self.assertEqual("none", result["authorization"])
        self.assertEqual("proposed", result["status"])
        self.assertEqual("review-required", result["classification"])
        self.assertIn("### Executor\nhuman", result["portfolio_issue"]["body"])
        self.assertEqual(
            ["chatgpt-task"], result["portfolio_issue"]["suggested_labels"]
        )

        case["request"]["affected_paths"] = [source]
        response = self.cli(case)
        self.assertEqual(0, response.returncode)
        no_test = json.loads(response.stdout)
        self.assertEqual(3, no_test["snapshot"]["observed_test_paths"])
        self.assertTrue(any("No affected test path" in r for r in no_test["risks"]))

    def test_legacy_test_path_classification(self):
        case = copy.deepcopy(self.sample)
        result = assess_and_propose(case)
        self.assertEqual(1, result["snapshot"]["observed_test_paths"])
        self.assertFalse(any("No affected test path" in r for r in result["risks"]))
        case["request"]["affected_paths"] = ["product/task_package.py"]
        result = assess_and_propose(case)
        self.assertEqual(1, result["snapshot"]["observed_test_paths"])
        self.assertTrue(any("No affected test path" in r for r in result["risks"]))

    def test_consulting_cli_proposal_and_determinism(self):
        case = self.consulting_sample()
        first = self.cli(case)
        self.assertEqual(0, first.returncode)
        self.assertEqual(b"", first.stderr)
        second = self.cli(case)
        self.assertEqual(0, second.returncode)
        self.assertEqual(b"", second.stderr)
        self.assertEqual(first.stdout, second.stdout)
        result = json.loads(first.stdout)
        self.assertEqual("proposed", result["status"])
        self.assertEqual("none", result["authorization"])
        self.assertEqual("review-required", result["classification"])
        issue = result["portfolio_issue"]
        for heading in (
            "### Project\nconsulting-playbook",
            "### Target repository\nYoung-Consultations/consulting-playbook",
            "### Executor\nhuman",
            "### Execution mode\nimplement",
            "### Sensitivity declaration\nreview-required",
        ):
            self.assertIn(heading, issue["body"])
        self.assertEqual(["chatgpt-task"], issue["suggested_labels"])

    def test_consulting_cli_scope_and_partial_coverage(self):
        case = self.consulting_sample()
        response = self.cli(case)
        self.assertEqual(0, response.returncode)
        result = json.loads(response.stdout)
        snapshot = result["snapshot"]
        self.assertEqual(1, snapshot["observed_documentation_paths"])
        self.assertEqual(1, snapshot["observed_test_paths"])
        self.assertEqual(
            sorted(case["context"]["files"], key=lambda item: item["path"]),
            snapshot["observed_in_scope"],
        )
        self.assertEqual([], snapshot["unobserved_in_scope"])
        self.assertTrue(any("Partial inventory" in risk for risk in result["risks"]))
        self.assertFalse(
            any("No affected test path" in risk for risk in result["risks"])
        )
        case["context"]["files"].pop()
        response = self.cli(case)
        self.assertEqual(0, response.returncode)
        result = json.loads(response.stdout)
        self.assertEqual(
            ["consulting/workbench/README.md"],
            result["snapshot"]["unobserved_in_scope"],
        )
        self.assertTrue(any("Unobserved paths" in risk for risk in result["risks"]))

    def test_consulting_cli_denies_outside_scope(self):
        cases = []
        for kind in ("Bug fix", "Automation", "Documentation", "Testing", "Other"):
            case = self.consulting_sample()
            case["request"]["kind"] = kind
            cases.append(case)
        for path in (
            "consulting/workbench/other.py",
            "consulting/README.md",
            "product/task-package/task_package.py",
            "config/slugger-runtime-cp311-x64.lock",
            "scripts/validate_repository.py",
            ".github/workflows/ci.yml",
            "consulting/workbench/../README.md",
        ):
            case = self.consulting_sample()
            case["request"]["affected_paths"] = [path]
            cases.append(case)
        case = self.consulting_sample()
        case["context"]["repository"] = "Young-Consultations/.github"
        cases.append(case)
        for case in cases:
            with self.subTest(
                request=case["request"], repo=case["context"]["repository"]
            ):
                response = self.cli(case)
                self.assertEqual(2, response.returncode)
                self.assertEqual(b"", response.stdout)
                self.assertEqual(
                    b"Invalid or out-of-scope proposal input.\n", response.stderr
                )


if __name__ == "__main__":
    unittest.main()
