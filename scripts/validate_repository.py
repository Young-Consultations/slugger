#!/usr/bin/env python3
"""Repository-specific path and secret validation for generated changes."""
from __future__ import annotations

import argparse
from collections import Counter
import re
import subprocess
from pathlib import Path


ALLOWED_ROOTS = {
    ".ai-sdlc",
    ".github",
    ".gitignore",
    "AI_CONTEXT.md",
    "CHANGELOG.md",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "README.md",
    "SECURITY.md",
    "agents",
    "artifacts",
    "benchmarks",
    "cli",
    "config",
    "constraints-ci.txt",
    "conformance",
    "consulting",
    "contracts",
    "core",
    "docker",
    "docs",
    "examples",
    "knowledge",
    "logs",
    "materializer",
    "memory",
    "metrics",
    "models",
    "mvp",
    "observability",
    "orchestrator",
    "plugins",
    "poetry.lock",
    "prompts",
    "providers",
    "pyproject.toml",
    "scripts",
    "services",
    "slugger-generated-demos-README.md",
    "state_machine",
    "templates",
    "tests",
    "validators",
    "workflow",
}
PROTECTED_PATHS = {
    ".ai-sdlc/conformance",
    ".github",
    "AI_CONTEXT.md",
    "SECURITY.md",
    "config/mvp-conformance-pin.json",
    "contracts",
    "scripts/codex_target_adapter.py",
    "scripts/run_tc_mvp_ci_001.py",
    "scripts/test_codex_execute_contract.py",
    "scripts/validate_repository.py",
    "tests/fixtures/mvp-v2",
    "tests/test_conformance.py",
    "tests/test_workflow_contract.py",
    "config/slugger-nested-wheelhouse.lock",
    "config/slugger-runtime-cp311-x64.lock",
    "mvp/basic_runner.py",
    "scripts/candidate_test_sandbox.py",
    "scripts/codex_auth_handoff.py",
    "scripts/publication_canary.py",
    "scripts/publication_canary_transport.py",
    "scripts/publication_readiness.py",
    "scripts/task_content_baseline.py",
    "scripts/task_content_checkout.py",
    "scripts/verify_slugger_wheelhouse.py",
    "scripts/test_validate_repository.py",
    "scripts/test_publication_canary_transport.py",
}
FORBIDDEN_NAMES = re.compile(r"(^|/)(\.env($|\.)|credentials|secrets?($|\.)|.*\.(pem|key)$)", re.I)
SECRET_VALUE = re.compile(r"(sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})")


def run(*args: str, worktree: Path | None = None, encoding: str = "utf-8") -> str:
    return subprocess.run(args, cwd=worktree, check=True, encoding=encoding, errors="strict", capture_output=True).stdout


def main() -> None:
    parser = argparse.ArgumentParser(description="Trusted validator of untrusted task content")
    parser.add_argument("--worktree", type=Path, default=Path.cwd())
    args = parser.parse_args()
    worktree = args.worktree.resolve(strict=True)
    if not (worktree / ".git").exists():
        raise SystemExit("candidate validation requires a Git checkout")
    def git(*parts: str) -> str:
        # Paths must decode exactly. Blob/diff bytes use a reversible mapping
        # so every ASCII credential marker survives arbitrary binary content.
        binary = parts[0] == "cat-file" or (parts[0] == "diff" and "--name-only" not in parts)
        return run("git", *parts, worktree=worktree, encoding="latin-1" if binary else "utf-8")
    try:
        entries = iter(git("status", "--porcelain=v1", "-z", "--untracked-files=all").split("\0"))
    except UnicodeDecodeError:
        raise SystemExit("candidate path names must be UTF-8")
    files: list[str] = []
    for entry in entries:
        if not entry:
            continue
        if len(entry) < 4 or entry[2] != " ":
            raise SystemExit("git returned malformed candidate status")
        name = entry[3:]
        files.append(name)
        if "R" in entry[:2] or "C" in entry[:2]:
            original = next(entries, "")
            if not original:
                raise SystemExit("git returned malformed rename status")
            files.append(original)
    for name in files:
        if SECRET_VALUE.search(name):
            raise SystemExit("a credential-like value was detected in a candidate path")
        path = Path(name)
        if not path.parts or path.is_absolute() or ".." in path.parts:
            raise SystemExit("a changed path escapes the repository")
        root = path.parts[0]
        if root not in ALLOWED_ROOTS:
            raise SystemExit(f"changed path is outside the repository allowlist: {name}")
        if any(name == protected or name.startswith(protected + "/") for protected in PROTECTED_PATHS):
            raise SystemExit(f"candidate modified protected execution policy: {name}")
        if FORBIDDEN_NAMES.search(name):
            raise SystemExit("a credential-like file name was detected")
    # Scan both working-tree and index changes. Codex may stage a tracked file,
    # in which case the default diff no longer contains its generated content.
    def added_content(diff: str) -> str:
        return "\n".join(
            line[1:] for line in diff.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )

    content = added_content(git("diff", "--no-ext-diff", "--no-textconv"))
    content += "\n" + added_content(git("diff", "--cached", "--no-ext-diff", "--no-textconv"))
    if SECRET_VALUE.search(content):
        raise SystemExit("a credential-like value was detected in generated content")
    baseline_values: dict[str, Counter[str]] = {}
    def new_occurrence(values: Counter[str], name: str) -> bool:
        if not values:
            return False
        if name not in baseline_values:
            try:
                baseline_values[name] = Counter(SECRET_VALUE.findall(git("cat-file", "blob", "HEAD:" + name)))
            except subprocess.CalledProcessError:
                baseline_values[name] = Counter()
        return any(count > baseline_values[name][value] for value, count in values.items())

    for name in git("diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z").split("\0"):
        if name and new_occurrence(Counter(SECRET_VALUE.findall(git("cat-file", "blob", ":0:" + name))), name):
            raise SystemExit("a credential-like value was detected in generated content")
    for name in files:
        path = worktree / name
        if path.is_symlink():
            raise SystemExit("candidate links are not supported")
        if path.is_file():
            if not path.resolve().is_relative_to(worktree):
                raise SystemExit("candidate path escapes the worktree")
            # Inspect final file bytes as well as staged/unstaged diffs. Git
            # emits no added lines for binary files. Count complete tokens
            # once; retain an unfinished token or short prefix between chunks.
            pending = ""
            values: Counter[str] = Counter()
            with path.open("rb") as stream:
                while block := stream.read(65536):
                    text = pending + block.decode("latin-1")
                    matches = list(SECRET_VALUE.finditer(text))
                    unfinished = matches[-1] if matches and matches[-1].end() == len(text) else None
                    complete = matches[:-1] if unfinished else matches
                    values.update(match.group() for match in complete)
                    if new_occurrence(values, name):
                        raise SystemExit("a credential-like value was detected in generated content")
                    start = unfinished.start() if unfinished else max(
                        complete[-1].end() if complete else 0, len(text) - 32, 0)
                    pending = text[start:]
            values.update(SECRET_VALUE.findall(pending))
            if new_occurrence(values, name):
                raise SystemExit("a credential-like value was detected in generated content")


if __name__ == "__main__":
    main()
