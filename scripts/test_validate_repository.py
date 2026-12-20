#!/usr/bin/env python3
"""Deterministic repository policy regressions using isolated Git repositories."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

VALIDATOR = Path(__file__).resolve().with_name("validate_repository.py")


class RepositoryPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        parent = Path(self.temp.name)
        self.root = parent / "candidate"
        self.executor = parent / "executor"
        self.root.mkdir()
        self.executor.mkdir()
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run(["git", "init", "--quiet", "--template="], cwd=self.executor, env=self.env, check=True, capture_output=True)
        self.git("init", "--quiet", "--template=")
        self.git("config", "user.name", "Policy regression")
        self.git("config", "user.email", "policy@example.invalid")
        self.write("consulting/fixture.md", "Existing governed content.\n")
        self.write("scripts/validate_repository.py", "# inert protected baseline\n")
        self.git("add", ".")
        self.git("-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "Fixture baseline")

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", *args], cwd=self.root, env=self.env,
            check=True, capture_output=True, text=True,
        )

    def write(self, name: str, content: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def validate(self, expected: str | None = None) -> None:
        result = subprocess.run(
            [sys.executable, str(VALIDATOR), "--worktree", str(self.root)], cwd=self.executor, env=self.env,
            capture_output=True, text=True,
        )
        clean = subprocess.check_output(["git", "status", "--porcelain"], cwd=self.executor, env=self.env)
        self.assertEqual(clean, b"")
        if expected is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(expected, result.stderr)

    def test_generated_consulting_changes_are_accepted(self) -> None:
        self.write("consulting/fixture.md", "Generated governed modification.\n")
        self.validate()
        self.git("add", "consulting/fixture.md")
        self.validate()
        self.write("consulting/generated.md", "Generated governed addition.\n")
        self.validate()
        self.git("add", "consulting/generated.md")
        self.validate()

    def test_unauthorized_top_level_changes_are_rejected(self) -> None:
        self.write("unauthorized/generated.md", "Generated unauthorized content.\n")
        self.validate("changed path is outside the repository allowlist:")
        self.git("add", "unauthorized/generated.md")
        self.validate("changed path is outside the repository allowlist:")

    def test_credential_file_names_are_rejected(self) -> None:
        for name in (".env", ".env.local", "credentials.json", "secret", "secrets.json", "private.pem", "private.key"):
            with self.subTest(name=name):
                relative = f"consulting/{name}"
                self.write(relative, "Synthetic fixture.\n")
                self.validate("a credential-like file name was detected")
                self.git("add", relative)
                self.validate("a credential-like file name was detected")
                self.git("reset", "--quiet", "HEAD", "--", relative)
                (self.root / relative).unlink()

    def test_nested_untracked_files_are_validated_individually(self) -> None:
        self.write("consulting/new-directory/nested/file.md", "sk-" + "x" * 24)
        self.validate("a credential-like value was detected")
        (self.root / "consulting/new-directory/nested/file.md").unlink()
        self.write("consulting/new-directory/nested/.env", "fixture")
        self.validate("a credential-like file name was detected")

    def test_binary_credential_values_and_chunk_boundaries_are_rejected(self) -> None:
        for prefix in (b"\0", b"\0" + b"a" * 65530):
            path = self.root / "consulting/binary.bin"
            path.write_bytes(prefix + b"sk-" + b"x" * 24 + b"\0")
            self.validate("a credential-like value was detected")
            self.git("add", "consulting/binary.bin")
            path.write_bytes(b"Safe working-tree bytes.\0")
            self.validate("a credential-like value was detected")
            self.git("reset", "--quiet", "HEAD", "--", "consulting/binary.bin")
            path.unlink()

    def test_unchanged_baseline_examples_are_not_new_generated_secrets(self) -> None:
        path = self.root / "consulting/baseline-example.bin"
        example = b"sk-" + b"x" * 170
        prefix = b"\0" + b"a" * 65505
        path.write_bytes(prefix + example + b"\0")
        self.git("add", "consulting/baseline-example.bin")
        self.git("commit", "-qm", "baseline synthetic example")
        path.write_bytes(prefix + example + b"\0safe change")
        self.validate()
        path.write_bytes(prefix + example[:140] + b"\0")
        self.validate("a credential-like value was detected")

    def test_non_utf8_file_names_fail_closed(self) -> None:
        path = self.root / "consulting" / os.fsdecode(b"binary-\xff.bin")
        path.write_bytes(b"\0sk-" + b"x" * 24)
        self.validate("candidate path names must be UTF-8")
        self.git("add", "--all")
        self.validate("candidate path names must be UTF-8")

    def test_credential_values_in_names_are_rejected_without_echoing_them(self) -> None:
        name = "consulting/" + "sk-" + "x" * 24 + ".md"
        self.write(name, "ordinary content")
        self.validate("a credential-like value was detected in a candidate path")
        self.git("add", "--all")
        self.validate("a credential-like value was detected in a candidate path")

    def test_binary_baseline_value_duplication_is_rejected_in_final_and_index(self) -> None:
        path = self.root / "consulting/duplication.bin"
        example = b"sk-" + b"x" * 170
        original = b"\0" + example + b"\0"
        path.write_bytes(original)
        self.git("add", "consulting/duplication.bin")
        self.git("commit", "-qm", "synthetic baseline fixture")
        path.write_bytes(original + b"a" * 65400 + example + b"\0")
        self.validate("a credential-like value was detected")
        self.git("add", "consulting/duplication.bin")
        path.write_bytes(original)
        self.validate("a credential-like value was detected")

    def test_generated_credential_values_are_rejected(self) -> None:
        for prefix in ("sk-", "ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"):
            for state in ("unstaged", "staged", "untracked"):
                with self.subTest(prefix=prefix, state=state):
                    relative = "consulting/generated.md" if state == "untracked" else "consulting/fixture.md"
                    self.write(relative, prefix + "x" * 24 + "\n")
                    if state == "staged":
                        self.git("add", relative)
                        # Ensure the cached diff is scanned independently of the working tree.
                        self.write(relative, "Safe working tree content.\n")
                    self.validate("a credential-like value was detected")
                    self.git("reset", "--quiet", "HEAD", "--", relative)
                    if state == "untracked":
                        (self.root / relative).unlink()
                    else:
                        self.git("checkout", "--", relative)


    def test_new_v5_policy_paths_are_rejected_from_clean_executor(self) -> None:
        for name in ["config/slugger-nested-wheelhouse.lock","config/slugger-runtime-cp311-x64.lock","mvp/basic_runner.py","scripts/candidate_test_sandbox.py","scripts/codex_auth_handoff.py","scripts/publication_canary.py","scripts/publication_canary_transport.py","scripts/publication_readiness.py","scripts/task_content_baseline.py","scripts/task_content_checkout.py","scripts/verify_slugger_wheelhouse.py","scripts/test_validate_repository.py", "scripts/test_publication_canary_transport.py"]:
            with self.subTest(name=name):
                self.write(name, "inert generated change\n")
                self.validate("candidate modified protected execution policy:")
                (self.root / name).unlink()

    def test_rename_from_protected_path_is_rejected(self) -> None:
        (self.root / "docs").mkdir()
        self.git("mv", "scripts/validate_repository.py", "docs/moved.py")
        self.validate("candidate modified protected execution policy:")

    def test_symlink_outside_candidate_is_rejected(self) -> None:
        path = self.root / "consulting/fixture.md"
        path.unlink()
        path.symlink_to(self.executor / "not-in-candidate")
        self.validate("candidate links are not supported")

    def test_unknown_arguments_fail_closed(self) -> None:
        r = subprocess.run([sys.executable, str(VALIDATOR), "--invalid-argument"],
            cwd=self.executor, env=self.env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)

if __name__ == "__main__":
    unittest.main()
