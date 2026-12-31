"""Workflow, credential-boundary, and single-path security regressions."""

import base64
import copy
import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest

from scripts.slugger_experiment import (
    MAINTENANCE_HANDLER,
    PROTECTED_PROMPT_ENV,
    Rejected,
    admit,
    execute_registered,
    package_candidate,
    protected_prompt,
    verify_source,
)

WORKFLOWS = Path(".github/workflows")
TARGET = WORKFLOWS / "codex-execute.yml"
EXPERIMENT = WORKFLOWS / "slugger-experiment.yml"
HISTORICAL_BRIDGE = "c9a3c90fdf2685f4b7d52e5388bbdd24ca8d09144c8f135c7c1727fc40e67d62"
DIAGNOSTIC_BRIDGE = "40ff92fc6c37d1831b43cc9faaee41c54cb7b3cc4c824f0cd0116ce6f83800f4"
DIAGNOSTIC_EXPERIMENT = "sg002-orbital-defender-v02"


def test_exactly_one_executor_and_expected_workflows() -> None:
    assert tuple(sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])) == (
        WORKFLOWS / "ci.yml",
        TARGET,
        WORKFLOWS / "publication-canary.yml",
        EXPERIMENT,
    )
    for obsolete in (
        Path("mvp/target_adapter"),
        Path("tests/conformance"),
        Path("scripts/generate_conformance_report.py"),
        Path("artifacts/conformance/TC-MVP-CI-001-v1.md"),
    ):
        assert not obsolete.exists()


def test_target_exposes_exact_two_input_dispatch_and_pinned_receiver() -> None:
    text = TARGET.read_text(encoding="utf-8")
    trigger = text.split("on:", 1)[1].split("permissions:", 1)[0]
    inputs = trigger.split("inputs:", 1)[1]
    assert "workflow_dispatch:" in trigger
    assert "workflow_call:" not in text
    assert re.findall(r"^      ([a-z_]+):$", inputs, re.MULTILINE) == [
        "execution_input_json",
        "concurrency_group",
    ]
    receiver_ref = (
        "uses: Young-Consultations/.github/.github/workflows/"
        "codex-result-receiver.yml@ai-sdlc-v5.1.2"
    )
    assert receiver_ref in text
    assert text.count("codex-result-receiver.yml@") == 1
    assert "CODEX_TRUSTED_JOURNAL_AUTHORS" not in text
    assert "secrets: inherit" not in text
    receiver = text.split("  report:", 1)[1]
    assert "CODEX_RESULT_TOKEN" not in text
    assert receiver.count("RESULT_WRITER_PRIVATE_KEY:") == 1
    assert "secrets.AI_SDLC_RESULT_WRITER_PRIVATE_KEY" in receiver
    assert "OPENAI_API_KEY" not in receiver
    assert "TARGET_PUBLICATION_TOKEN" not in receiver


def test_target_has_least_privilege_and_credential_separation() -> None:
    text = TARGET.read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in text
    assert "persist-credentials: false" in text
    assert "id: executor-binding" in text
    assert "vars.CODEX_AUTHORIZED_CONTROL_PLANE_SHA" in text
    assert "id: result-preflight" in text
    assert "environment: slugger-codex-production" in text
    assert "@openai/codex@0.154.0" in text
    assert "CODEX_TARGET_TRUSTED_CALLERS" in text
    assert "TARGET_PUBLICATION_TOKEN" in text
    assert "OPENAI_API_KEY" in text
    assert "gh pr merge" not in text
    assert "git push origin main" not in text
    references = re.findall(r"(?:uses: )\S+@(\S+)", text)
    commit_references = [ref for ref in references if not ref.startswith("ai-sdlc-")]
    assert commit_references and all(
        re.fullmatch(r"[0-9a-f]{40}", ref) for ref in commit_references
    )


def test_normal_ci_has_no_codex_or_publication_effect() -> None:
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8").lower()
    for forbidden in (
        "openai_api_key",
        "target_publication_token",
        "codex exec",
        "git checkout -b",
        "git push",
        "gh pr create",
        "gh pr merge",
        "gh release",
        "environment:",
        "secrets.",
    ):
        assert forbidden not in text
    assert "python scripts/run_tc_mvp_ci_001.py" in text
    assert "git diff --exit-code -- .ai-sdlc/conformance/tc-mvp-ci-001.json" in text


def test_experiment_gateway_is_manual_only_with_scoped_secret_mappings() -> None:
    text = EXPERIMENT.read_text(encoding="utf-8")
    trigger = text.split("on:", 1)[1].split("permissions:", 1)[0]
    assert re.findall(r"^  ([a-z_]+):", trigger, re.MULTILINE) == ["workflow_dispatch"]
    assert "permissions:\n  contents: read\n" in text
    assert "environment: slugger-codex-production" in text
    assert "github.ref_type == 'tag'" in text
    assert "github.run_attempt == 1" in text
    assert "github.actor == 'mightyjoe909'" in text
    assert "persist-credentials: false" in text
    assert "${{ secrets.OPENAI_API_KEY }}" in text
    assert text.count("${{ secrets.") == 2
    assert text.count("${{ secrets.SLUGGER_EXPERIMENT_PROMPT_B64 }}") == 1
    first, rest = text.split("- name: One reviewed provider call", 1)
    provider, last = rest.split("- name: Encrypt candidate for Pi review", 1)
    for secret in ("OPENAI_API_KEY", PROTECTED_PROMPT_ENV):
        assert "${{ secrets." + secret + " }}" in provider
        assert "${{ secrets." + secret + " }}" not in first + last
    assert "TARGET_PUBLICATION_TOKEN" not in text
    assert "secrets: inherit" not in text
    assert "codex-result-receiver" not in text
    assert "gh pr " not in text
    assert "git push" not in text
    assert "scripts/slugger_experiment.py preflight" in text
    assert "scripts/slugger_experiment.py execute" in text
    assert "scripts/slugger_experiment.py package" in text
    assert "candidate.cms" in text
    refs = re.findall(r"uses:\s+\S+@(\S+)", text)
    assert len(refs) == 2 and all(re.fullmatch(r"[0-9a-f]{40}", ref) for ref in refs)


def experiment_fixture():
    registry = json.loads(Path("config/slugger-experiments.json").read_text())
    env = {
        "EXPERIMENT_ID": "sg001-desert-rover-v01",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_ACTOR": "mightyjoe909",
        "GITHUB_REF": "refs/tags/sg001-experiment-v0.1",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_RUN_NUMBER": "1",
        "GITHUB_SHA": "a" * 40,
        "APPROVED_SHA": "a" * 40,
    }
    return registry, env


def test_registered_experiment_admission_and_exact_source():
    registry, env = experiment_fixture()
    entry = admit(registry, env)
    assert entry["handler"] == "static-web-v1"
    assert entry["bridge_sha256"] == HISTORICAL_BRIDGE
    with pytest.raises(Rejected, match="^bridge_pin$"):
        verify_source(Path.cwd().resolve(), entry)
    # Current-source coverage with a synthetic entry, never a registry edit.
    current = dict(entry, bridge_sha256=DIAGNOSTIC_BRIDGE)
    prompt = verify_source(Path.cwd().resolve(), current)
    assert prompt.name == "desert_rover_prompt.txt"


def diagnostic_fixture():
    registry, env = experiment_fixture()
    env.update(
        EXPERIMENT_ID=DIAGNOSTIC_EXPERIMENT,
        GITHUB_REF="refs/tags/sg002-experiment-v0.2",
        GITHUB_RUN_NUMBER="4",
    )
    return registry, env


def test_diagnostic_registration_and_exact_source():
    registry, env = diagnostic_fixture()
    entry = admit(registry, env)
    assert entry == {
        **registry["experiments"]["sg002-orbital-defender-v01"],
        "tag": "sg002-experiment-v0.2",
        "run_number": 4,
        "bridge_sha256": DIAGNOSTIC_BRIDGE,
    }
    assert entry["handler"] == "static-web-v1"
    prompt = verify_source(Path.cwd().resolve(), entry)
    assert prompt.name == "orbital_defender_prompt.txt"


@pytest.mark.parametrize(
    ("key", "bad", "reason"),
    [
        ("GITHUB_REF", "refs/tags/sg002-experiment-v0.1", "ref"),
        ("GITHUB_RUN_NUMBER", "3", "run_binding"),
        ("GITHUB_RUN_ATTEMPT", "2", "attempt"),
        ("GITHUB_SHA", "b" * 40, "sha_binding"),
    ],
)
def test_diagnostic_registration_rejects_unbound_execution(key, bad, reason):
    registry, env = diagnostic_fixture()
    env[key] = bad
    with pytest.raises(Rejected, match=f"^{reason}$"):
        admit(registry, env)


def test_diagnostic_registration_rejects_bridge_digest_mismatch():
    registry, env = diagnostic_fixture()
    registry["experiments"][DIAGNOSTIC_EXPERIMENT]["bridge_sha256"] = HISTORICAL_BRIDGE
    with pytest.raises(Rejected, match="^bridge_pin$"):
        verify_source(Path.cwd().resolve(), admit(registry, env))


def test_original_orbital_registration_rejects_current_bridge():
    registry, env = diagnostic_fixture()
    env.update(
        EXPERIMENT_ID="sg002-orbital-defender-v01",
        GITHUB_REF="refs/tags/sg002-experiment-v0.1",
        GITHUB_RUN_NUMBER="3",
    )
    entry = admit(registry, env)
    assert entry["bridge_sha256"] == HISTORICAL_BRIDGE
    with pytest.raises(Rejected, match="^bridge_pin$"):
        verify_source(Path.cwd().resolve(), entry)


@pytest.mark.parametrize(
    "status,reason", [(429, "http_rate_limit"), (503, "http_server")]
)
def test_diagnostic_cli_http_failure_categories(status, reason, monkeypatch, capsys):
    import importlib.util

    web = Path("examples/experimental/web_generation").resolve()
    monkeypatch.syspath_prepend(str(web))
    spec = importlib.util.spec_from_file_location(
        "diagnostic_bridge_fixture", web / "real_web_generation.py"
    )
    assert spec and spec.loader
    bridge = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bridge)

    def fixture_failure():
        raise bridge.Rejected(bridge.http_rejection(status))

    monkeypatch.setattr(bridge, "main", fixture_failure)
    assert bridge.cli() == 2
    captured = capsys.readouterr()
    assert captured.out == (
        f"SG001_3_HOLD no_retry no_publication stage=transport reason={reason}\n"
    )
    assert captured.err == ""


def test_second_registration_reuses_same_gateway():
    registry, env = experiment_fixture()
    next_entry = copy.deepcopy(registry["experiments"][env["EXPERIMENT_ID"]])
    run_number = max(row["run_number"] for row in registry["experiments"].values()) + 1
    tag = f"slugger-experiment-fixture-{run_number}"
    experiment_id = f"fixture-v{run_number}"
    next_entry.update(tag=tag, run_number=run_number)
    registry["experiments"][experiment_id] = next_entry
    env.update(
        EXPERIMENT_ID=experiment_id,
        GITHUB_REF=f"refs/tags/{tag}",
        GITHUB_RUN_NUMBER=str(run_number),
    )
    assert admit(registry, env) == next_entry


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("GITHUB_EVENT_NAME", "push"),
        ("GITHUB_ACTOR", "other"),
        ("GITHUB_REF", "refs/heads/main"),
        ("GITHUB_REF", "refs/tags/codex-adapter-v5.1.2"),
        ("GITHUB_RUN_ATTEMPT", "2"),
        ("GITHUB_RUN_NUMBER", "2"),
        ("GITHUB_SHA", "b" * 40),
        ("APPROVED_SHA", "not-a-sha"),
        ("EXPERIMENT_ID", "unregistered"),
    ],
)
def test_experiment_rejects_unbound_execution(key, bad):
    registry, env = experiment_fixture()
    env[key] = bad
    with pytest.raises(Rejected):
        admit(registry, env)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("handler", "shell"),
        ("prompt_name", "../../untrusted.txt"),
        ("prompt_name", "/tmp/rogue_prompt.txt"),
        ("prompt_sha256", "not-a-digest"),
        ("run_number", True),
    ],
)
def test_experiment_rejects_unsafe_registration(key, bad):
    registry, env = experiment_fixture()
    registry["experiments"][env["EXPERIMENT_ID"]][key] = bad
    with pytest.raises(Rejected):
        admit(registry, env)


def test_experiment_rejects_duplicate_binding():
    registry, env = experiment_fixture()
    registry["experiments"]["duplicate"] = registry["experiments"][
        env["EXPERIMENT_ID"]
    ].copy()
    with pytest.raises(Rejected):
        admit(registry, env)


def test_experiment_rejects_prompt_digest_mismatch():
    registry, env = diagnostic_fixture()
    registry["experiments"][env["EXPERIMENT_ID"]]["prompt_sha256"] = "b" * 64
    with pytest.raises(Rejected, match="^prompt_pin$"):
        verify_source(Path.cwd().resolve(), admit(registry, env))


def test_experiment_package_exact_members(tmp_path):
    import tarfile

    home = tmp_path / "home"
    candidate = home / "sg001-3-desert-rover-candidate-v1"
    candidate.mkdir(parents=True)
    expected = {"index.html", "styles.css", "app.js", "README.md", "qualification.json"}
    for name in expected:
        (candidate / name).write_text("inert fixture", encoding="utf-8")
    package_candidate(tmp_path, home)
    with tarfile.open(tmp_path / "candidate.tar") as archive:
        assert {member.name for member in archive.getmembers()} == expected
        assert all(member.isfile() for member in archive.getmembers())
    (candidate / "unapproved.txt").write_text("inert fixture")
    with pytest.raises(Rejected):
        package_candidate(tmp_path, home)


def maintenance_fixture():
    registry, env = experiment_fixture()
    env.update(
        EXPERIMENT_ID="sg001-desert-rover-v02",
        GITHUB_REF="refs/tags/sg001-experiment-v0.2",
        GITHUB_RUN_NUMBER="2",
    )
    return registry, env


def test_maintenance_registration_and_exact_source():
    registry, env = maintenance_fixture()
    entry = admit(registry, env)
    assert entry["handler"] == MAINTENANCE_HANDLER
    assert entry["baseline_sha"] == "9f8b51aded3a88a2504a2b9abd8e44771fb8a16d"
    assert entry["prompt_bytes"] == 21892
    assert (
        entry["prompt_sha256"]
        == "2d16927c632a4c56ce5811a86c2ac75261f3c1858454211ae7a4c927f06e6a49"
    )
    assert entry["bridge_sha256"] == HISTORICAL_BRIDGE
    with pytest.raises(Rejected, match="^bridge_pin$"):
        verify_source(Path.cwd().resolve(), entry)
    # Exercise the maintenance branch with the current bridge without
    # changing the consumed maintenance registration or protected prompt.
    current = dict(entry, bridge_sha256=DIAGNOSTIC_BRIDGE)
    assert verify_source(Path.cwd().resolve(), current) is None


def private_fixture(raw=b"private deterministic fixture"):
    registry, env = maintenance_fixture()
    entry = dict(admit(registry, env))
    entry.update(prompt_bytes=len(raw), prompt_sha256=hashlib.sha256(raw).hexdigest())
    env = {
        "OPENAI_API_KEY": "inert-test-key",
        PROTECTED_PROMPT_ENV: base64.b64encode(raw).decode("ascii"),
    }
    return entry, env, raw


@pytest.mark.parametrize(
    "key,bad",
    [
        ("prompt_bytes", True),
        ("prompt_bytes", 0),
        ("prompt_bytes", 32769),
        ("baseline_sha", "not-a-sha"),
        ("handler", "shell"),
    ],
)
def test_maintenance_invalid_registration(key, bad):
    registry, env = maintenance_fixture()
    registry["experiments"][env["EXPERIMENT_ID"]][key] = bad
    with pytest.raises(Rejected):
        admit(registry, env)


def test_private_prompt_valid_and_rejected():
    entry, env, raw = private_fixture()
    assert protected_prompt(entry, env) == raw
    for bad in ("", "not base64", "abc", "Zg==\n", "Zh==", "A" * 43693):
        with pytest.raises(ValueError):
            protected_prompt(entry, {PROTECTED_PROMPT_ENV: bad})
    for modified in (
        dict(entry, prompt_bytes=len(raw) + 1),
        dict(entry, prompt_sha256="0" * 64),
        dict(entry, handler="static-web-v1"),
    ):
        with pytest.raises(Rejected):
            protected_prompt(modified, env)
    with pytest.raises(ValueError):
        wrong_entry, wrong_env, _ = private_fixture(b"\xff")
        protected_prompt(wrong_entry, wrong_env)


@pytest.mark.parametrize("fail", [False, True])
def test_maintenance_secret_removed_from_child_and_cleaned(tmp_path, monkeypatch, fail):
    entry, env, raw = private_fixture()
    calls = []

    def fake_run(args, *, check, timeout, env):
        calls.append(args)
        assert check is True and timeout == 120
        assert PROTECTED_PROMPT_ENV not in env
        assert "--protected-maintenance" in args
        assert raw.decode("ascii") not in " ".join(args)
        assert (tmp_path / "protected-prompt.txt").read_bytes() == raw
        if fail:
            raise subprocess.CalledProcessError(2, args)

    monkeypatch.setattr(subprocess, "run", fake_run)
    if fail:
        with pytest.raises(subprocess.CalledProcessError):
            execute_registered(entry, None, tmp_path, env)
    else:
        execute_registered(entry, None, tmp_path, env)
    assert len(calls) == 1
    assert not (tmp_path / "protected-prompt.txt").exists()


def test_maintenance_rejects_bad_input_before_provider(tmp_path, monkeypatch):
    entry, env, _ = private_fixture()
    env[PROTECTED_PROMPT_ENV] = "invalid"

    def forbidden(*args, **kwargs):
        pytest.fail("provider process attempted before prompt verification")

    monkeypatch.setattr(subprocess, "run", forbidden)
    with pytest.raises(ValueError):
        execute_registered(entry, None, tmp_path, env)
    assert not list(tmp_path.iterdir())
