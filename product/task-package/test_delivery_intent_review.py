"""Public-safe, fictional delivery review cases; no historical evidence embedded."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

from delivery_intent_review import review_delivery
from test_verification_review import BASELINE, CANDIDATE, COMMAND, packet

REPO = "Young-Consultations/example"
PROGRAM = "product/example.py"
TEST = "product/test_example.py"


def original():
    trace = packet()
    trace["requirements"][1]["criterion"] = (
        "Required program and test files appear in candidate diff."
    )
    return {
        "source_issue": 1,
        "candidate_role": "managed-original",
        "trace": trace,
        "technical": {
            "repository": REPO,
            "candidate": CANDIDATE,
            "status": "PASS",
            "reference": "fictional green contract",
        },
        "executor": {
            "repository": REPO,
            "candidate": CANDIDATE,
            "signal": "EXPLICIT_INCOMPLETE",
            "basis": "DIRECT_REVIEW_RECORD",
            "reference": "fictional reviewer reports incomplete",
        },
        "required_changed_paths": [PROGRAM, TEST],
        "diff": {
            "repository": REPO,
            "candidate": CANDIDATE,
            "paths": [PROGRAM],
            "reference": "fictional diff",
        },
        "coverage": {
            "source_reference": "fictional task criteria",
            "expected_count": 2,
            "criteria": [
                {"id": "C-001", "label": "behavior", "trace_ids": ["R-001"]},
                {"id": "C-002", "label": "source changes", "trace_ids": ["R-002"]},
            ],
        },
        "correction_binding": None,
    }


def correction():
    data = original()
    head = "c" * 40
    data["candidate_role"] = "independent-correction"
    data["trace"]["candidate"] = head
    data["trace"]["observations"][0].update(
        candidate=head,
        kind="entrypoint",
        entrypoint=COMMAND,
        reference="fictional entrypoint test",
    )
    data["trace"]["observations"].append(
        {
            "requirement_id": "R-002",
            "repository": REPO,
            "candidate": head,
            "kind": "source-review",
            "entrypoint": "none",
            "outcome": "pass",
            "reference": "fictional source review",
        }
    )
    data["technical"].update(candidate=head, reference="fictional technical pass")
    data["executor"].update(
        candidate=head, signal="NOT_APPLICABLE", basis="NONE", reference="none"
    )
    data["diff"].update(
        candidate=head,
        paths=[PROGRAM, TEST],
        reference="fictional corrected diff",
    )
    data["correction_binding"] = {
        "repository": REPO,
        "head": head,
        "head_tree": "d" * 40,
        "merged_commit": "e" * 40,
        "merged_tree": "d" * 40,
        "reference": "fictional equal tree observation",
    }
    return data


class SyntheticDeliveryReviewTests(unittest.TestCase):
    def test_incomplete_green_original_holds(self):
        result = review_delivery(original())
        self.assertEqual(result["intent_disposition"], "HOLD")
        self.assertTrue(result["technical_executor_disagreement"])
        self.assertEqual(result["missing_required_changed_paths"], [TEST])
        self.assertEqual(result["criteria_unresolved"], 2)
        self.assertEqual(result["authority"], "none")
        self.assertEqual(result["acceptance"], "NOT_ESTABLISHED")
        self.assertIn("EXPLICIT_EXECUTOR_INCOMPLETE", result["hold_reasons"])
        self.assertIn("REQUIRED_CHANGED_PATHS_MISSING", result["hold_reasons"])

    def test_separate_correction_remains_advisory(self):
        result = review_delivery(correction())
        self.assertEqual(result["baseline"], BASELINE)
        self.assertEqual(result["intent_disposition"], "REVIEW_REQUIRED")
        self.assertEqual(result["criteria_unresolved"], 0)
        self.assertTrue(result["correction_tree_binding_matches"])
        self.assertEqual(result["authority"], "none")
        self.assertEqual(result["acceptance"], "NOT_ESTABLISHED")
        self.assertEqual(review_delivery(original())["intent_disposition"], "HOLD")

    def test_missing_or_unbound_proof_holds(self):
        for edit in (
            lambda data: data["coverage"]["criteria"].pop(),
            lambda data: data["trace"]["observations"][0].update(candidate=CANDIDATE),
            lambda data: data["correction_binding"].update(merged_tree="f" * 40),
            lambda data: data["diff"].update(paths=[PROGRAM]),
        ):
            with self.subTest(edit=edit):
                data = copy.deepcopy(correction())
                edit(data)
                self.assertEqual(review_delivery(data)["intent_disposition"], "HOLD")

        data = correction()
        data["coverage"]["source_reference"] = "none"
        with self.assertRaises(ValueError):
            review_delivery(data)

    def test_actual_cli_deterministic_and_rejects_bad_input(self):
        command = [
            sys.executable,
            "-B",
            "-S",
            str(Path(__file__).with_name("delivery_intent_review.py")),
        ]
        content = json.dumps(original()).encode()
        first = subprocess.run(command, input=content, capture_output=True, timeout=10)
        second = subprocess.run(command, input=content, capture_output=True, timeout=10)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(json.loads(first.stdout), review_delivery(original()))
        bad = subprocess.run(command, input=b"{", capture_output=True, timeout=10)
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(bad.stdout, b"")


if __name__ == "__main__":
    unittest.main()
