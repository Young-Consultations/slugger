"""Advisory verification trace review; no test execution, authority, or integration decision."""

from __future__ import annotations

import json
import re
import sys
from typing import Any

from task_package import REPO, SHA, _require_keys, _text

MAX_INPUT = 65536
MAX_REQUIREMENTS = 20
IDENTITY = re.compile(r"R-[0-9]{3}")
PRODUCT_PROOF = ("entrypoint", "source-review")
OBSERVED_PROOF = (*PRODUCT_PROOF, "contract-only")
OUTCOMES = ("pass", "fail", "not-run", "unknown")


def _sha(value: Any, field: str) -> str:
    value = _text(value, field, 40)
    if not SHA.fullmatch(value):
        raise ValueError("invalid candidate identity")
    return value


def _identifier(value: Any) -> str:
    value = _text(value, "requirement id", 5)
    if not IDENTITY.fullmatch(value):
        raise ValueError("invalid requirement identity")
    return value


def _entrypoint(value: Any, kind: str) -> str:
    value = _text(value, "entrypoint", 400)
    if kind == "source-review":
        if value != "none":
            raise ValueError("source review has no command")
    elif value == "none":
        raise ValueError("expected or reported command is required")
    return value


def review_trace(payload: Any) -> dict[str, Any]:
    """Compare supplied identities and evidence categories, not evidence semantics."""
    packet = _require_keys(
        payload,
        {"repository", "baseline", "candidate", "requirements", "observations"},
        "review packet",
    )
    repository = _text(packet["repository"], "repository", 140)
    if not REPO.fullmatch(repository):
        raise ValueError("invalid repository")
    baseline = _sha(packet["baseline"], "baseline")
    candidate = _sha(packet["candidate"], "candidate")

    raw_req = packet["requirements"]
    if not isinstance(raw_req, list) or not 1 <= len(raw_req) <= MAX_REQUIREMENTS:
        raise ValueError("requirement limit")
    req: dict[str, dict[str, str]] = {}
    for row in raw_req:
        item = _require_keys(
            row, {"id", "criterion", "required_kind", "entrypoint"}, "requirement"
        )
        identity = _identifier(item["id"])
        if identity in req:
            raise ValueError("duplicate requirement")
        kind = item["required_kind"]
        if kind not in PRODUCT_PROOF:
            raise ValueError("product acceptance requires direct proof")
        req[identity] = {
            "id": identity,
            "criterion": _text(item["criterion"], "criterion", 400),
            "required_kind": kind,
            "entrypoint": _entrypoint(item["entrypoint"], kind),
        }

    raw_obs = packet["observations"]
    if not isinstance(raw_obs, list) or len(raw_obs) > len(req):
        raise ValueError("observation limit")
    obs: dict[str, dict[str, str]] = {}
    for row in raw_obs:
        item = _require_keys(
            row,
            {
                "requirement_id",
                "repository",
                "candidate",
                "kind",
                "entrypoint",
                "outcome",
                "reference",
            },
            "observation",
        )
        identity = _identifier(item["requirement_id"])
        if identity not in req or identity in obs:
            raise ValueError("unknown or duplicate requirement observation")
        kind = item["kind"]
        outcome = item["outcome"]
        if kind not in OBSERVED_PROOF or outcome not in OUTCOMES:
            raise ValueError("invalid observed proof or outcome")
        observed_repository = _text(item["repository"], "observed repository", 140)
        if not REPO.fullmatch(observed_repository):
            raise ValueError("invalid observed repository")
        obs[identity] = {
            "repository": observed_repository,
            "candidate": _sha(item["candidate"], "observed candidate"),
            "kind": kind,
            "entrypoint": _entrypoint(item["entrypoint"], kind),
            "outcome": outcome,
            "reference": _text(item["reference"], "sanitized evidence reference", 200),
        }

        if outcome in ("pass", "fail") and obs[identity]["reference"] == "none":
            raise ValueError("reported outcome requires a review reference")

    rows = []
    for identity in sorted(req):
        requirement = req[identity]
        evidence = obs.get(identity)
        if evidence is None:
            disposition = "MISSING_EVIDENCE"
        elif evidence["repository"] != repository:
            disposition = "WRONG_REPOSITORY"
        elif evidence["candidate"] != candidate:
            disposition = "WRONG_CANDIDATE"
        elif evidence["outcome"] == "not-run":
            disposition = "NOT_RUN_REPORTED"
        elif evidence["outcome"] == "unknown":
            disposition = "UNKNOWN_REPORTED"
        elif evidence["kind"] != requirement["required_kind"]:
            disposition = "WRONG_EVIDENCE_KIND"
        elif evidence["entrypoint"] != requirement["entrypoint"]:
            disposition = "WRONG_ENTRYPOINT"
        elif evidence["outcome"] == "fail":
            disposition = "REPORTED_FAILURE"
        else:
            disposition = "REPORTED_MATCH_REVIEW_REQUIRED"
        rows.append(
            {
                "requirement": requirement,
                "reported_observation": evidence,
                "disposition": disposition,
            }
        )

    matches = sum(
        row["disposition"] == "REPORTED_MATCH_REVIEW_REQUIRED" for row in rows
    )
    return {
        "status": "ADVISORY_REVIEW_REQUIRED",
        "authority": "none",
        "acceptance": "NOT_ESTABLISHED",
        "repository": repository,
        "baseline": baseline,
        "candidate": candidate,
        "requirements_total": len(rows),
        "reported_matches_pending_review": matches,
        "unresolved_before_human_review": len(rows) - matches,
        "trace": rows,
        "limitations": [
            "Requirement coverage, proof kind, repository and candidate identities and evidence are supplied by the reviewer, not authenticated by this tool.",
            "One reported observation per requirement; a reviewer must resolve conflicts or report unknown.",
            "Contract-only green is not a product entrypoint or source review.",
            "A reported match does not establish test execution, semantic correctness, acceptance, approval or merge authority.",
        ],
    }


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def main() -> int:
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError("input limit")
        outcome = review_trace(json.loads(raw, object_pairs_hook=_pairs))
    except (ValueError, TypeError, RecursionError, UnicodeError):
        print("HOLD: invalid review packet; human review required", file=sys.stderr)
        return 2
    print(json.dumps(outcome, indent=2, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
