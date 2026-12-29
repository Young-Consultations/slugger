"""Candidate-owned unit tests; independent proof remains outside this directory."""

import hashlib
import json
import unittest

from web_generation import (
    MAX_FILE_BYTES,
    PASS_CLASSIFICATION,
    generate_mock_web_candidate,
)


BASE = {
    "index.html": b"<html></html>",
    "app.js": b"// sample",
    "styles.css": b"body{}",
    "README.md": b"fixture",
}


class TestWebGeneration(unittest.TestCase):
    def call(self, files, project="rover-demo", idea="An original game"):
        calls = []

        def fake(prompt):
            calls.append(prompt)
            return files

        return generate_mock_web_candidate(project, idea, fake), calls

    def test_c001_valid_inventory_and_instruction(self):
        files = dict(BASE, **{"assets/Map.txt": b"map"})
        result, calls = self.call(files)
        self.assertEqual(result.classification, PASS_CLASSIFICATION)
        self.assertEqual(result.provider_calls, 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(json.loads(calls[0])["idea"], "An original game")
        self.assertEqual(
            [(i.path, i.size_bytes, i.sha256) for i in result.inventory],
            [
                (p, len(files[p]), hashlib.sha256(files[p]).hexdigest())
                for p in sorted(files)
            ],
        )

    def test_c002_invalid_request_has_zero_calls(self):
        for project, idea in (
            ("Rover", "idea"),
            ("a/b", "idea"),
            ("a", ""),
            ("a", " "),
            ("a", "é" * 1001),
            ("a", "\ud800"),
            ("a" * 81, "idea"),
        ):
            with self.subTest(project=project, idea_length=len(idea)):
                result, calls = self.call(BASE, project, idea)
                self.assertEqual(result.classification, "INVALID_REQUEST")
                self.assertEqual(
                    (calls, result.provider_calls, result.inventory), ([], 0, ())
                )

    def test_c003_case_collision_fixture(self):
        result, _ = self.call(
            dict(BASE, **{"assets/A.txt": b"a", "assets/a.txt": b"b"})
        )
        self.assertIn("duplicate_or_case_collision", result.diagnostics)
        self.assertEqual(result.inventory, ())

    def test_c003_bad_paths_and_missing_files(self):
        for path in (
            "A.txt",
            "/assets/a.txt",
            "assets/../x.txt",
            "assets//x.txt",
            "assets/.hidden.txt",
            "assets\\x.txt",
            "assets/token.txt",
            "assets/x.png",
            "assets/a.txt/",
        ):
            result, _ = self.call(dict(BASE, **{path: b"x"}))
            self.assertEqual(result.classification, "INVALID_CANDIDATE", path)
            self.assertEqual(result.inventory, ())
        incomplete = dict(BASE)
        del incomplete["app.js"]
        result, _ = self.call(incomplete)
        self.assertIn("missing_required_files", result.diagnostics)

    def test_c003_file_limits_and_invalid_text(self):
        for data in (b"", b"\xff", bytearray(b"x"), b"x" * (MAX_FILE_BYTES + 1)):
            result, _ = self.call(dict(BASE, **{"assets/a.txt": data}))
            self.assertEqual(result.classification, "INVALID_CANDIDATE")
        self.assertEqual(
            self.call(dict(BASE, **{f"assets/a{i}.txt": b"x" for i in range(29)}))[
                0
            ].classification,
            "INVALID_CANDIDATE",
        )
        full = {path: b"x" * MAX_FILE_BYTES for path in BASE}
        self.assertEqual(self.call(full)[0].classification, PASS_CLASSIFICATION)
        full["assets/extra.txt"] = b"x"
        self.assertIn("aggregate_size", self.call(full)[0].diagnostics)

    def test_c004_provider_failure_and_malformed_output(self):
        calls = []

        def broken(prompt):
            calls.append(prompt)
            raise RuntimeError("private diagnostic")

        result = generate_mock_web_candidate("demo", "idea", broken)
        self.assertEqual(
            (result.classification, result.provider_calls), ("PROVIDER_ERROR", 1)
        )
        self.assertEqual(result.diagnostics, ("provider_exception",))
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.call(None)[0].classification, "INVALID_CANDIDATE")

    def test_c005_order_and_changed_bytes(self):
        a, calls_a = self.call(BASE)
        b, calls_b = self.call(dict(reversed(list(BASE.items()))))
        self.assertEqual(a, b)
        self.assertEqual(calls_a, calls_b)
        self.assertNotEqual(
            a.inventory, self.call(dict(BASE, **{"app.js": b"x"}))[0].inventory
        )

    def test_c006_mock_classification(self):
        result, calls = self.call(BASE)
        self.assertEqual(
            result.classification, "MOCK_CANDIDATE_VALIDATED_NOT_GAME_ACCEPTANCE"
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(result.diagnostics, ())


if __name__ == "__main__":
    unittest.main()
