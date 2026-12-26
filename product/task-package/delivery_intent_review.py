"""Small advisory delivery-intent review over the existing Slugger trace reviewer."""

from __future__ import annotations

import json
import re
import sys
from typing import Any

from task_package import REPO, _path, _require_keys, _text
from verification_review import _identifier, _sha, review_trace

MAX_INPUT = 65536
CID = re.compile(r"C-[0-9]{3}")
MATCH = "REPORTED_MATCH_REVIEW_REQUIRED"


def _paths(value, allow_empty=False):
    if (
        not isinstance(value, list)
        or len(value) > 20
        or (not value and not allow_empty)
    ):
        raise ValueError("invalid path list")
    paths = [_path(p) for p in value]
    if len(paths) != len(set(paths)):
        raise ValueError("duplicate path")
    return sorted(paths)


def _ref(value):
    return _text(value, "sanitized evidence reference", 200)


def _repository(value):
    value = _text(value, "observed repository", 140)
    if not REPO.fullmatch(value):
        raise ValueError("invalid observed repository")
    return value


def _bound(record, repository, candidate):
    observed_repo = _repository(record["repository"])
    observed_candidate = _sha(record["candidate"], "observed candidate")
    return observed_repo == repository and observed_candidate == candidate


def review_delivery(payload: Any) -> dict[str, Any]:
    item = _require_keys(
        payload,
        {
            "source_issue",
            "candidate_role",
            "trace",
            "technical",
            "executor",
            "required_changed_paths",
            "diff",
            "coverage",
            "correction_binding",
        },
        "delivery review",
    )
    issue = item["source_issue"]
    if type(issue) is not int or issue < 1:
        raise ValueError("invalid issue")
    role = item["candidate_role"]
    if role not in ("managed-original", "independent-correction"):
        raise ValueError("invalid role")

    trace = review_trace(item["trace"])
    repo, candidate = trace["repository"], trace["candidate"]
    for row in trace["trace"]:
        evidence = row["reported_observation"]
        if (
            evidence
            and evidence["outcome"] in ("pass", "fail")
            and evidence["reference"] == "none"
        ):
            raise ValueError("reported outcome requires a review reference")
    technical = _require_keys(
        item["technical"],
        {"repository", "candidate", "status", "reference"},
        "technical observation",
    )
    _ref(technical["reference"])
    if technical["status"] not in ("PASS", "FAIL", "UNKNOWN"):
        raise ValueError("invalid technical status")
    if technical["status"] != "UNKNOWN" and technical["reference"] == "none":
        raise ValueError("reported technical status requires reference")
    technical_bound = _bound(technical, repo, candidate)
    technical_status = technical["status"] if technical_bound else "UNKNOWN"

    executor = _require_keys(
        item["executor"],
        {"repository", "candidate", "signal", "basis", "reference"},
        "executor signal",
    )
    _ref(executor["reference"])
    if not _bound(executor, repo, candidate):
        raise ValueError("executor candidate mismatch")
    signal = executor["signal"]
    if signal == "EXPLICIT_INCOMPLETE":
        if (
            role != "managed-original"
            or executor["basis"] != "DIRECT_REVIEW_RECORD"
            or executor["reference"] == "none"
        ):
            raise ValueError("explicit incomplete requires directly supported evidence")
    elif signal == "NOT_ESTABLISHED":
        if (
            role != "managed-original"
            or executor["basis"] != "NONE"
            or executor["reference"] != "none"
        ):
            raise ValueError("unknown executor signal requires no asserted evidence")
    elif signal == "NOT_APPLICABLE":
        if (
            role != "independent-correction"
            or executor["basis"] != "NONE"
            or executor["reference"] != "none"
        ):
            raise ValueError("executor not applicable only to independent correction")
    else:
        raise ValueError("executor completion cannot be inferred")

    binding = item["correction_binding"]
    binding_matches = False
    if role == "managed-original":
        if binding is not None:
            raise ValueError("original cannot borrow correction binding")
    else:
        binding = _require_keys(
            binding,
            {
                "repository",
                "head",
                "head_tree",
                "merged_commit",
                "merged_tree",
                "reference",
            },
            "correction tree binding",
        )
        _ref(binding["reference"])
        if binding["reference"] == "none":
            raise ValueError("correction binding requires reference")
        head = _sha(binding["head"], "correction head")
        head_tree = _sha(binding["head_tree"], "head tree")
        merged = _sha(binding["merged_commit"], "merged commit")
        merged_tree = _sha(binding["merged_tree"], "merged tree")
        binding_matches = (
            _repository(binding["repository"]) == repo
            and head == candidate
            and head_tree == merged_tree
            and merged != head
        )

    required = _paths(item["required_changed_paths"])
    diff = _require_keys(
        item["diff"],
        {"repository", "candidate", "paths", "reference"},
        "changed path observation",
    )
    _ref(diff["reference"])
    if diff["reference"] == "none":
        raise ValueError("changed path observation requires reference")
    observed = _paths(diff["paths"], allow_empty=True)
    diff_bound = _bound(diff, repo, candidate)
    missing = sorted(set(required) - set(observed)) if diff_bound else required
    unexpected = sorted(set(observed) - set(required)) if diff_bound else []

    coverage = _require_keys(
        item["coverage"],
        {"source_reference", "expected_count", "criteria"},
        "source criterion coverage",
    )
    if _ref(coverage["source_reference"]) == "none":
        raise ValueError("criterion coverage requires a source reference")
    count = coverage["expected_count"]
    if type(count) is not int or not 1 <= count <= 20:
        raise ValueError("invalid criterion count")
    expected = [f"C-{n:03d}" for n in range(1, count + 1)]
    provided = coverage["criteria"]
    if not isinstance(provided, list) or len(provided) > count:
        raise ValueError("invalid criterion rows")
    mappings = {}
    for row in provided:
        entry = _require_keys(row, {"id", "label", "trace_ids"}, "criterion mapping")
        cid = _text(entry["id"], "criterion id", 5)
        if not CID.fullmatch(cid) or cid not in expected or cid in mappings:
            raise ValueError("unexpected or duplicate criterion id")
        label = _text(entry["label"], "criterion label", 200)
        ids = entry["trace_ids"]
        if not isinstance(ids, list) or len(ids) > 20:
            raise ValueError("invalid criterion proof mapping")
        normalized = [_identifier(identity) for identity in ids]
        if len(normalized) != len(set(normalized)):
            raise ValueError("duplicate criterion proof")
        mappings[cid] = (label, sorted(normalized))

    dispositions = {
        row["requirement"]["id"]: row["disposition"] for row in trace["trace"]
    }
    criteria = []
    for cid in expected:
        label, ids = mappings.get(cid, ("not mapped", []))
        missing_ids = [identity for identity in ids if identity not in dispositions]
        unresolved_ids = [
            identity for identity in ids if dispositions.get(identity) != MATCH
        ]
        complete = bool(ids) and not unresolved_ids
        criteria.append(
            {
                "id": cid,
                "label": label,
                "trace_ids": ids,
                "missing_trace_ids": missing_ids,
                "unresolved_trace_ids": unresolved_ids,
                "disposition": "REPORTED_MATCHES_REVIEW_REQUIRED"
                if complete
                else "UNRESOLVED",
            }
        )
    unresolved = sum(row["disposition"] == "UNRESOLVED" for row in criteria)
    reasons = []
    if not technical_bound:
        reasons.append("TECHNICAL_IDENTITY_MISMATCH")
    if technical_status != "PASS":
        reasons.append("TECHNICAL_NOT_PASS")
    if signal == "EXPLICIT_INCOMPLETE":
        reasons.append("EXPLICIT_EXECUTOR_INCOMPLETE")
    if role == "independent-correction" and not binding_matches:
        reasons.append("CORRECTION_TREE_BINDING_MISMATCH")
    if not diff_bound:
        reasons.append("DIFF_IDENTITY_MISMATCH")
    if missing:
        reasons.append("REQUIRED_CHANGED_PATHS_MISSING")
    if unexpected:
        reasons.append("UNEXPECTED_CHANGED_PATHS")
    if trace["unresolved_before_human_review"]:
        reasons.append("REQUIREMENT_PROOF_UNRESOLVED")
    if unresolved:
        reasons.append("SOURCE_CRITERION_COVERAGE_UNRESOLVED")
    return {
        "source_issue": issue,
        "candidate_role": role,
        "repository": repo,
        "baseline": trace["baseline"],
        "candidate": candidate,
        "technical_status_reported": technical_status,
        "technical_identity_matched": technical_bound,
        "technical_reference": technical["reference"],
        "executor_signal": signal,
        "executor_reference": executor["reference"],
        "reported_correction_binding": binding,
        "correction_tree_binding_matches": binding_matches
        if role == "independent-correction"
        else None,
        "technical_executor_disagreement": technical_status == "PASS"
        and signal == "EXPLICIT_INCOMPLETE",
        "diff_identity_matched": diff_bound,
        "missing_required_changed_paths": missing,
        "unexpected_changed_paths": unexpected,
        "criterion_source_reference": coverage["source_reference"],
        "criteria_expected": count,
        "criteria_unresolved": unresolved,
        "criterion_coverage": criteria,
        "trace_review": trace,
        "intent_disposition": "HOLD" if reasons else "REVIEW_REQUIRED",
        "hold_reasons": reasons,
        "authority": "none",
        "acceptance": "NOT_ESTABLISHED",
        "limitations": [
            "Evidence and mappings are reported by a reviewer, not fetched or authenticated.",
            "Structural coverage and reported matching proof do not establish semantic criterion satisfaction.",
            "A technical pass is separate from executor completeness, intent, and integration; corrections never confer credit on originals.",
        ],
    }


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def main():
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError("input limit")
        result = review_delivery(json.loads(raw, object_pairs_hook=_pairs))
    except (ValueError, TypeError, RecursionError, UnicodeError):
        print(
            "HOLD: invalid delivery intent review; human review required",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
