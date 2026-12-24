"""Separate compatibility fixture, with pinned Portfolio source on PYTHONPATH."""

import json
import unittest
from pathlib import Path

from portfolio_tasks.issue_parser import IssueFormParser, TargetRepositoryParser

from task_package import assess_and_propose


class PortfolioCompatibilityTests(unittest.TestCase):
    def test_actual_parser_round_trip(self):
        sample = json.loads(
            Path(__file__).with_name("example.json").read_text(encoding="utf-8")
        )
        issue = assess_and_propose(sample)["portfolio_issue"]
        parser = IssueFormParser(issue["body"])
        expected = {
            "Project": "slugger",
            "Priority": "P2",
            "Executor": "human",
            "Target repository": "Young-Consultations/slugger",
            "Execution mode": "implement",
            "Sensitivity declaration": "review-required",
            "Parallel-safe": "no",
            "Dependency issue references": "none",
            "Risk": "medium",
            "Estimated scope": "small",
            "Task type": "Feature",
        }
        for label, value in expected.items():
            self.assertEqual(value, parser.value(label), label)
        for label in (
            "Objective",
            "Required behavior",
            "Acceptance criteria",
            "Testing requirements",
            "Security and safety constraints",
            "Files or components in scope",
            "Files or components out of scope",
            "Architectural constraints",
            "Dependencies or prerequisites",
            "Additional context",
        ):
            self.assertTrue(parser.value(label), label)
        self.assertEqual(
            "Young-Consultations/slugger",
            TargetRepositoryParser.parse(parser.value("Target repository")),
        )
        self.assertEqual(["chatgpt-task"], issue["suggested_labels"])


if __name__ == "__main__":
    unittest.main()
