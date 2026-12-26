"""Deterministic, read-only proposal builder; no GitHub/model/execution interface."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import PurePosixPath
from unicodedata import category
from typing import Any

MAX_INPUT = 256 * 1024
MAX_FILES = 2000
REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
SHA = re.compile(r"[0-9a-f]{40}")
SEGMENT = re.compile(r"[A-Za-z0-9_.-]+")
# This first product slice excludes the live adapter and governance/control paths.
ALLOWED_PREFIXES = ("product/", "docs/product/", "tests/product/")
# Existing co-located modules; classification only, not a scope expansion.
PRODUCT_TESTS = (
    "product/task-package/test_task_package.py",
    "product/task-package/test_verification_review.py",
    "product/task-package/test_delivery_intent_review.py",
)
CONSULTING_REPOSITORY = "Young-Consultations/consulting-playbook"
CONSULTING_README = "consulting/workbench/README.md"
CONSULTING_TEST = "consulting/workbench/test_workbench.py"
CONSULTING_PATHS = (
    "consulting/workbench/workbench.py",
    CONSULTING_TEST,
    CONSULTING_README,
)
EXCLUDED_PREFIXES = (".github/", ".ai-sdlc/", "config/", "contracts/", "scripts/")
PROTECTED_TESTS = (
    "tests/test_conformance.py",
    "tests/test_workflow_contract.py",
    "tests/test_next_mvp_convergence.py",
)
SECURITY = (
    "Owner must review sensitivity and scope. No secrets, customer or employer data. "
    "Proposal only: no approval label, execution, credentials, protected-policy change, "
    "merge, deployment, or model invocation. Preserve V5.1.2 and deny-only rollback."
)


def _text(value: Any, field: str, limit: int = 1000) -> str:
    # Single-line fields prevent issue-form heading injection.
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"invalid {field}")
    if len(value.splitlines()) != 1 or any(category(c).startswith("C") for c in value):
        raise ValueError(f"invalid {field}")
    if value.strip().startswith("#") or any(c in value for c in "<>[]`"):
        raise ValueError(f"invalid {field}")
    return value.strip()


def _list(value: Any, field: str, maximum: int = 20) -> list[str]:
    if not isinstance(value, list) or not 1 <= len(value) <= maximum:
        raise ValueError(f"invalid {field}")
    result = [_text(v, field, 400) for v in value]
    if len(result) != len(set(result)):
        raise ValueError(f"duplicate {field}")
    return result


def _path(value: Any) -> str:
    p = _text(value, "path", 250)
    parts = p.split("/")
    if any(part in ("", ".", "..") or not SEGMENT.fullmatch(part) for part in parts):
        raise ValueError("invalid path")
    if str(PurePosixPath(p)) != p:
        raise ValueError("noncanonical path")
    return p


def _allowed(path: str) -> bool:
    return (
        path.startswith(ALLOWED_PREFIXES)
        and not path.startswith(EXCLUDED_PREFIXES)
        and path not in PROTECTED_TESTS
        and not path.startswith(("docs/architecture/", "docs/requirements/"))
        and path
        not in ("docs/VISION.md", "docs/next-mvp.md", "docs/next-mvp-migration.md")
    )


def _require_keys(value: Any, expected: set[str], field: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != expected:
        raise ValueError(f"unexpected or missing {field} fields")
    return value


def assess_and_propose(payload: Any) -> dict[str, Any]:
    data = _require_keys(payload, {"context", "request"}, "input")
    ctx = _require_keys(
        data["context"], {"repository", "commit", "coverage", "files"}, "context"
    )
    repo = _text(ctx["repository"], "repository", 140)
    if not REPO.fullmatch(repo):
        raise ValueError("unsupported repository")
    if repo not in ("Young-Consultations/slugger", CONSULTING_REPOSITORY):
        raise ValueError("unsupported repository")
    consulting = repo == CONSULTING_REPOSITORY
    commit = _text(ctx["commit"], "commit", 40)
    if not SHA.fullmatch(commit):
        raise ValueError("invalid commit")
    coverage = ctx["coverage"]
    if coverage not in ("partial", "complete"):
        raise ValueError("invalid coverage")
    raw_files = ctx["files"]
    if not isinstance(raw_files, list) or not 1 <= len(raw_files) <= MAX_FILES:
        raise ValueError("invalid inventory size")
    entries: dict[str, str] = {}
    for raw in raw_files:
        entry = _require_keys(raw, {"path", "blob"}, "file")
        path = _path(entry["path"])
        blob = _text(entry["blob"], "blob", 40)
        if path in entries or not SHA.fullmatch(blob):
            raise ValueError("duplicate path or invalid blob")
        entries[path] = blob
    req = _require_keys(
        data["request"],
        {
            "title",
            "kind",
            "objective",
            "problem",
            "required_behavior",
            "acceptance_criteria",
            "testing_requirements",
            "affected_paths",
            "priority",
            "declared_risk",
        },
        "request",
    )
    title = _text(req["title"], "title", 120)
    kind = req["kind"]
    if kind not in ("Feature", "Bug fix") or (consulting and kind != "Feature"):
        raise ValueError("unsupported task kind")
    priority = req["priority"]
    risk = req["declared_risk"]
    if priority not in ("P0", "P1", "P2", "P3") or risk not in (
        "low",
        "medium",
        "high",
    ):
        raise ValueError("invalid priority or declared risk")
    objective = _text(req["objective"], "objective")
    problem = _text(req["problem"], "problem")
    behavior = _text(req["required_behavior"], "required_behavior")
    criteria = _list(req["acceptance_criteria"], "acceptance_criteria")
    tests = _list(req["testing_requirements"], "testing_requirements")
    paths = [_path(p) for p in _list(req["affected_paths"], "affected_paths", 10)]
    if consulting:
        in_scope = all(path in CONSULTING_PATHS for path in paths)
    else:
        in_scope = all(_allowed(path) for path in paths)
    if not in_scope:
        raise ValueError("affected path outside first-increment product scope")

    observed = sorted(path for path in paths if path in entries)
    unobserved = sorted(set(paths) - set(observed))
    risks = [
        "Snapshot identity is supplied, not independently authenticated by this tool.",
        "No source contents or test results were inspected; intent and risk require review.",
    ]
    if unobserved:
        risks.append(
            "Unobserved paths need existence and collision checks before changing them."
        )
    if coverage == "partial":
        risks.append("Partial inventory cannot establish repository-wide absence.")
    if not any(
        path == CONSULTING_TEST
        if consulting
        else path.startswith("tests/product/") or path in PRODUCT_TESTS
        for path in paths
    ):
        risks.append(
            "No affected test path was proposed; reviewer must confirm test coverage."
        )
    # Report the human declaration independently; never infer low risk from inventory.
    proposed_risk = risk if risk != "low" else "medium"
    plan = [
        "Confirm the exact reviewed repository commit and selected paths before implementation.",
        (
            "Reproduce the reported behavior and capture a failing regression first."
            if kind == "Bug fix"
            else "Confirm the feature boundary and demonstrate a representative acceptance case first."
        ),
        "Make the smallest independently reviewable change within the listed paths.",
        "Run the separately authorized focused tests and verify the exact diff.",
        "Review acceptance criteria against evidence; retain human integration authority.",
    ]
    inventory = [{"path": p, "blob": entries[p]} for p in sorted(entries)]
    inventory_sha = hashlib.sha256(
        json.dumps(inventory, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    fields = {
        "Project": "consulting-playbook" if consulting else "slugger",
        "Priority": priority,
        "Executor": "human",
        "Target repository": repo,
        "Execution mode": "implement",
        "Sensitivity declaration": "review-required",
        "Parallel-safe": "no",
        "Dependency issue references": "none",  # Proposed; human must confirm.
        "Risk": proposed_risk,
        "Estimated scope": "small",  # Proposed slice; not an admission guarantee.
        "Objective": objective,
        "Task type": kind,
        "Current behavior or problem": problem,
        "Required behavior": behavior,
        "Functional requirements": "- " + behavior,
        "Acceptance criteria": "\n".join("- " + v for v in criteria),
        "Files or components in scope": "\n".join("- " + v for v in paths),
        "Files or components out of scope": "All other files; live adapter, workflows, policies, contracts and immutable releases.",
        "Testing requirements": "\n".join("- " + v for v in tests),
        "Security and safety constraints": SECURITY,
        "Architectural constraints": "Reuse existing product components and the portfolio intake. No router, approval or publication infrastructure.",
        "Dependencies or prerequisites": "Human review of evidence, scope, sensitivity, dependencies and separate execution authorization.",
        "Additional context": (
            f"Snapshot {repo}@{commit}; declared coverage {coverage}; "
            f"inventory SHA-256 {inventory_sha}.\n\n"
            "Proposed implementation plan:\n"
            + "\n".join("- " + v for v in plan)
            + "\n\nAssessment risks:\n"
            + "\n".join("- " + v for v in risks)
        ),
    }
    body = "\n\n".join(f"### {key}\n{value}" for key, value in fields.items())
    return {
        "status": "proposed",
        "authorization": "none",
        "classification": "review-required",
        "snapshot": {
            "repository": repo,
            "commit": commit,
            "coverage": coverage,
            "inventory_sha256": inventory_sha,
            "observed_file_count": len(entries),
            "observed_documentation_paths": sum(
                p.startswith("docs/") or (consulting and p == CONSULTING_README)
                for p in entries
            ),
            "observed_test_paths": sum(
                p.startswith("tests/")
                or (consulting and p == CONSULTING_TEST)
                or (not consulting and p in PRODUCT_TESTS)
                for p in entries
            ),
            "observed_in_scope": [{"path": p, "blob": entries[p]} for p in observed],
            "unobserved_in_scope": unobserved,
        },
        "declared_risk": risk,
        "proposed_risk": proposed_risk,
        "risks": risks,
        "implementation_plan": plan,
        "portfolio_issue": {
            "title": "[ChatGPT Task]: " + title,
            "body": body,
            "suggested_labels": ["chatgpt-task"],
        },
    }


def main() -> int:
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError("input exceeds limit")

        def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for key, value in pairs:
                if key in out:
                    raise ValueError("duplicate JSON key")
                out[key] = value
            return out

        payload = json.loads(raw, object_pairs_hook=reject_duplicates)
        result = assess_and_propose(payload)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        # Do not echo potentially sensitive input/errors into terminal logs.
        print("Invalid or out-of-scope proposal input.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
