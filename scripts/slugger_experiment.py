"""Reviewed Slugger product experiment admission and typed handler dispatch.

No arbitrary commands, dynamic imports, credential transfer, or candidate execution.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

OWNER = "mightyjoe909"
ROOT = Path(__file__).resolve().parents[1]
WEB = "examples/experimental/web_generation"
REGISTRY = "config/slugger-experiments.json"
HANDLER = "static-web-v1"
MAINTENANCE_HANDLER = "static-web-maintenance-v1"
PROTECTED_PROMPT_ENV = "SLUGGER_EXPERIMENT_PROMPT_B64"
MAINTENANCE_PROMPT_MAX = 32768
BRIDGE = f"{WEB}/real_web_generation.py"
WEB_FILES = ("index.html", "styles.css", "app.js", "README.md", "qualification.json")
WEB_PINS = {
    "providers/openai_provider.py": "c08a84815a9b0d66375fe4b51c635a1fb97ae71c",
    "models/provider.py": "a75ac7bfc15d4a62044e712d772cf457a0e1d4dd",
    "providers/base.py": "8fb0b4df16df535c54e596e9590d7c012367a558",
    f"{WEB}/web_generation.py": "ddb76341ed3a139d5cb8aa51bc49d87a362dbf98",
}


class Rejected(ValueError):
    pass


def need(condition, reason):
    if not condition:
        raise Rejected(reason)


def unique_object(pairs):
    out = {}
    for key, value in pairs:
        need(key not in out, "duplicate_json_key")
        out[key] = value
    return out


def matches(value, pattern):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def admit(registry, env):
    """Pure, fail-closed admission for an owner-reviewed exact snapshot."""
    need(
        type(registry) is dict and set(registry) == {"schema", "experiments"},
        "registry_shape",
    )
    need(registry["schema"] == "slugger-experiments/v1", "registry_schema")
    entries = registry["experiments"]
    need(type(entries) is dict and 0 < len(entries) <= 32, "registry_entries")
    tags = set()
    numbers = set()
    for key, row in entries.items():
        need(matches(key, r"[a-z0-9][a-z0-9-]{0,63}"), "experiment_id")
        need(type(row) is dict, "entry_fields")
        handler = row.get("handler")
        need(handler in (HANDLER, MAINTENANCE_HANDLER), "unsupported_handler")
        fields = {
            "handler",
            "tag",
            "run_number",
            "prompt_name",
            "prompt_sha256",
            "bridge_sha256",
        }
        if handler == MAINTENANCE_HANDLER:
            fields.update({"prompt_bytes", "baseline_sha"})
        need(set(row) == fields, "entry_fields")
        if handler == MAINTENANCE_HANDLER:
            need(
                type(row["prompt_bytes"]) is int
                and 0 < row["prompt_bytes"] <= MAINTENANCE_PROMPT_MAX,
                "prompt_size",
            )
            need(matches(row["baseline_sha"], r"[0-9a-f]{40}"), "baseline_sha")
        need(
            matches(
                row["tag"],
                r"(?:sg[0-9]{3}-experiment-v[0-9]+\.[0-9]+|slugger-experiment-[a-z0-9][a-z0-9-]{0,62})",
            ),
            "tag_format",
        )
        need(type(row["run_number"]) is int and row["run_number"] > 0, "run_number")
        need(
            row["tag"] not in tags and row["run_number"] not in numbers,
            "duplicate_binding",
        )
        tags.add(row["tag"])
        numbers.add(row["run_number"])
        need(
            matches(row["prompt_name"], r"[a-z][a-z0-9_]{0,62}_prompt\.txt"),
            "prompt_path",
        )
        need(matches(row["prompt_sha256"], r"[0-9a-f]{64}"), "prompt_digest")
        need(matches(row["bridge_sha256"], r"[0-9a-f]{64}"), "bridge_digest")
    selector = env.get("EXPERIMENT_ID")
    need(matches(selector, r"[a-z0-9][a-z0-9-]{0,63}"), "selector")
    selected = entries.get(selector)
    need(selected is not None, "unregistered_experiment")
    need(env.get("GITHUB_EVENT_NAME") == "workflow_dispatch", "event")
    need(env.get("GITHUB_ACTOR") == OWNER, "actor")
    need(env.get("GITHUB_REF") == "refs/tags/" + selected["tag"], "ref")
    need(env.get("GITHUB_RUN_ATTEMPT") == "1", "attempt")
    need(env.get("GITHUB_RUN_NUMBER") == str(selected["run_number"]), "run_binding")
    approved_sha = env.get("APPROVED_SHA")
    need(
        matches(approved_sha, r"[0-9a-f]{40}")
        and env.get("GITHUB_SHA") == approved_sha,
        "sha_binding",
    )
    return selected


def read_exact(root, relative, limit):
    path = root / relative
    need(path.resolve() == path and path.is_file(), "source_path")
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    need(len(data) <= limit, "source_bound")
    return data


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git_blob(data):
    return hashlib.sha1(
        b"blob " + str(len(data)).encode() + b"\0" + data, usedforsecurity=False
    ).hexdigest()


def verify_source(root, entry):
    need(
        digest(read_exact(root, BRIDGE, 65536)) == entry["bridge_sha256"], "bridge_pin"
    )
    for name, expected in WEB_PINS.items():
        need(
            git_blob(read_exact(root, name, 65536)) == expected,
            "handler_dependency_pin",
        )
    if entry["handler"] == MAINTENANCE_HANDLER:
        return None
    prompt_path = f"{WEB}/{entry['prompt_name']}"
    prompt = read_exact(root, prompt_path, 8192)
    need(0 < len(prompt) and digest(prompt) == entry["prompt_sha256"], "prompt_pin")
    return root / prompt_path


def protected_prompt(entry, env):
    need(entry["handler"] == MAINTENANCE_HANDLER, "private_handler")
    encoded = env.get(PROTECTED_PROMPT_ENV)
    need(
        type(encoded) is str
        and 0 < len(encoded) <= 4 * ((MAINTENANCE_PROMPT_MAX + 2) // 3)
        and matches(encoded, r"[A-Za-z0-9+/]+={0,2}"),
        "private_prompt_encoding",
    )
    raw = base64.b64decode(encoded, validate=True)
    need(
        base64.b64encode(raw).decode("ascii") == encoded,
        "private_prompt_canonical",
    )
    need(
        0 < len(raw) <= MAINTENANCE_PROMPT_MAX
        and len(raw) == entry["prompt_bytes"]
        and digest(raw) == entry["prompt_sha256"],
        "private_prompt_pin",
    )
    raw.decode("utf-8")
    return raw


def execute_registered(entry, prompt, work, env):
    need(bool(env.get("OPENAI_API_KEY")), "key_missing")
    need(not env.get("CODEX_API_KEY"), "unexpected_secret")
    child_env = dict(env)
    child_env.pop(PROTECTED_PROMPT_ENV, None)
    args = [sys.executable, "-B", str(ROOT / BRIDGE), "--execute", "--prompt"]
    if entry["handler"] == HANDLER:
        need(not env.get(PROTECTED_PROMPT_ENV), "unexpected_private_prompt")
        subprocess.run([*args, str(prompt)], check=True, timeout=120, env=child_env)
        return
    # No prompt source in public checkout, dispatch input, command line or logs.
    raw = protected_prompt(entry, env)
    private_path = work / "protected-prompt.txt"
    created = False
    try:
        with private_path.open("xb") as handle:
            created = True
            handle.write(raw)
        subprocess.run(
            [*args, str(private_path), "--protected-maintenance"],
            check=True,
            timeout=120,
            env=child_env,
        )
    finally:
        if created:
            private_path.unlink()


def package_candidate(work, home):
    candidate = home / "sg001-3-desert-rover-candidate-v1"
    need(candidate.resolve() == candidate and candidate.is_dir(), "candidate_path")
    need({p.name for p in candidate.iterdir()} == set(WEB_FILES), "candidate_inventory")
    for name in WEB_FILES:
        path = candidate / name
        need(
            path.resolve() == path
            and path.is_file()
            and 0 < path.stat().st_size <= 128 * 1024,
            "candidate_member",
        )
    with tarfile.open(
        work / "candidate.tar", "x", format=tarfile.USTAR_FORMAT
    ) as archive:
        for name in WEB_FILES:
            archive.add(candidate / name, arcname=name, recursive=False)
    need((work / "candidate.tar").stat().st_size <= 600000, "archive_bound")


def main():
    need(
        len(sys.argv) == 2 and sys.argv[1] in {"preflight", "execute", "package"},
        "mode",
    )
    env = os.environ
    need(env.get("GITHUB_WORKSPACE") == str(ROOT), "workspace")
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    ).stdout.strip()
    need(head == env.get("APPROVED_SHA"), "checkout")
    registration = json.loads(
        read_exact(ROOT, REGISTRY, 32768), object_pairs_hook=unique_object
    )
    entry = admit(registration, env)
    prompt = verify_source(ROOT, entry)
    work = Path(env["RUNNER_TEMP"]) / "slugger-experiment"
    home = work / "home"
    need(
        work.resolve() == work
        and home.resolve() == home
        and home.is_dir()
        and env.get("HOME") == str(home),
        "work_root",
    )
    mode = sys.argv[1]
    if mode == "preflight":
        need(
            not env.get("OPENAI_API_KEY")
            and not env.get("CODEX_API_KEY")
            and not env.get(PROTECTED_PROMPT_ENV),
            "unexpected_secret",
        )
        subprocess.run(
            [sys.executable, "-B", str(ROOT / BRIDGE), "--selftest"],
            check=True,
            timeout=20,
        )
        print("SLUGGER_EXPERIMENT_PREFLIGHT_PASS provider_calls=0")
    elif mode == "execute":
        execute_registered(entry, prompt, work, env)
    else:
        need(
            not env.get("OPENAI_API_KEY")
            and not env.get("CODEX_API_KEY")
            and not env.get(PROTECTED_PROMPT_ENV),
            "unexpected_secret",
        )
        package_candidate(work, home)
        print("SLUGGER_EXPERIMENT_PACKAGE_READY review_required")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except (
        Rejected,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
        tarfile.TarError,
    ):
        print("SLUGGER_EXPERIMENT_HOLD no_retry no_publication")
        sys.exit(2)
