from __future__ import annotations

import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

from verification_review import review_trace

BASELINE = "a" * 40
CANDIDATE = "b" * 40
COMMAND = "python3 -B -S example.py --summary example.json"
CONTRACT = "python3 -B -S scripts/test_codex_execute_contract.py"


def packet():
    # Synthetic counterpart of adapter-green / unproven product behavior.
    return {
        "repository": "Young-Consultations/example",
        "baseline": BASELINE,
        "candidate": CANDIDATE,
        "requirements": [
            {
                "id": "R-001",
                "criterion": "Summary mode returns expected product output.",
                "required_kind": "entrypoint",
                "entrypoint": COMMAND,
            },
            {
                "id": "R-002",
                "criterion": "README and focused tests are in the candidate diff.",
                "required_kind": "source-review",
                "entrypoint": "none",
            },
        ],
        "observations": [
            {
                "requirement_id": "R-001",
                "repository": "Young-Consultations/example",
                "candidate": CANDIDATE,
                "kind": "contract-only",
                "entrypoint": CONTRACT,
                "outcome": "pass",
                "reference": "synthetic contract check",
            }
        ],
    }


class VerificationReviewTests(unittest.TestCase):
    def test_contract_green_is_not_feature_evidence(self):
        report = review_trace(packet())
        self.assertEqual(report["status"], "ADVISORY_REVIEW_REQUIRED")
        self.assertEqual(report["authority"], "none")
        self.assertEqual(report["acceptance"], "NOT_ESTABLISHED")
        self.assertEqual(report["reported_matches_pending_review"], 0)
        self.assertEqual(report["unresolved_before_human_review"], 2)
        self.assertEqual(
            [row["disposition"] for row in report["trace"]],
            ["WRONG_EVIDENCE_KIND", "MISSING_EVIDENCE"],
        )

    def test_matching_test_and_source_review_still_do_not_accept(self):
        data = packet()
        data["observations"][0].update(kind="entrypoint", entrypoint=COMMAND)
        data["observations"].append(
            {
                "requirement_id": "R-002",
                "repository": "Young-Consultations/example",
                "candidate": CANDIDATE,
                "kind": "source-review",
                "entrypoint": "none",
                "outcome": "pass",
                "reference": "synthetic diff review",
            }
        )
        report = review_trace(data)
        self.assertEqual(report["reported_matches_pending_review"], 2)
        self.assertEqual(report["unresolved_before_human_review"], 0)
        self.assertEqual(report["acceptance"], "NOT_ESTABLISHED")
        self.assertEqual(report["authority"], "none")
        self.assertTrue(
            all(
                row["disposition"] == "REPORTED_MATCH_REVIEW_REQUIRED"
                for row in report["trace"]
            )
        )
        reversed_data = copy.deepcopy(data)
        reversed_data["requirements"].reverse()
        reversed_data["observations"].reverse()
        self.assertEqual(report, review_trace(reversed_data))

    def test_wrong_candidate_command_or_outcome_is_held(self):
        for change, expected in (
            ({"repository": "Young-Consultations/another"}, "WRONG_REPOSITORY"),
            ({"candidate": BASELINE}, "WRONG_CANDIDATE"),
            (
                {"entrypoint": "python3 -B -S example.py example.json"},
                "WRONG_ENTRYPOINT",
            ),
            ({"outcome": "fail"}, "REPORTED_FAILURE"),
            ({"outcome": "not-run"}, "NOT_RUN_REPORTED"),
            ({"outcome": "unknown"}, "UNKNOWN_REPORTED"),
        ):
            with self.subTest(change=change):
                data = packet()
                data["observations"][0].update(kind="entrypoint", entrypoint=COMMAND)
                data["observations"][0].update(change)
                report = review_trace(data)
                self.assertEqual(report["trace"][0]["disposition"], expected)
                self.assertEqual(report["reported_matches_pending_review"], 0)
                self.assertEqual(report["acceptance"], "NOT_ESTABLISHED")

    def test_malformed_or_unreviewable_trace_rejected(self):
        for edit in (
            lambda d: d["requirements"].append(copy.deepcopy(d["requirements"][0])),
            lambda d: d["observations"].append(copy.deepcopy(d["observations"][0])),
            lambda d: d["observations"][0].update(requirement_id="R-003"),
            lambda d: d["requirements"][0].update(required_kind="contract-only"),
            lambda d: d["requirements"][1].update(entrypoint=COMMAND),
            lambda d: d["observations"][0].update(reference="redacted\nline"),
            lambda d: d["observations"][0].update(reference="none"),
            lambda d: d.update(candidate="main"),
            lambda d: d.update(authorization="approved"),
        ):
            with self.subTest(edit=edit):
                data = packet()
                edit(data)
                with self.assertRaises(ValueError):
                    review_trace(data)

    def test_cli_deterministic_and_fail_closed(self):
        path = Path(__file__).with_name("verification_review.py")
        cmd = [sys.executable, "-B", "-S", str(path)]
        raw = json.dumps(packet()).encode()
        first = subprocess.run(cmd, input=raw, capture_output=True, timeout=10)
        second = subprocess.run(cmd, input=raw, capture_output=True, timeout=10)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(json.loads(first.stdout), review_trace(packet()))
        for bad in (
            b"not JSON",
            b" " * 65537,
            b'{"repository":"one","repository":"two"}',
        ):
            with self.subTest(length=len(bad)):
                actual = subprocess.run(cmd, input=bad, capture_output=True, timeout=10)
                self.assertEqual(actual.returncode, 2)
                self.assertEqual(actual.stdout, b"")
                self.assertEqual(
                    actual.stderr,
                    b"HOLD: invalid review packet; human review required\n",
                )


if __name__ == "__main__":
    unittest.main()
