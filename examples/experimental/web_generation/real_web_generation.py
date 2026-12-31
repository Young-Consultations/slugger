"""SG-001.3 source-only experimental one-call bridge. No model call by default.
Run from an exact staged package on the Pi only after separate owner approval.
No candidate execution, publication, retry or fallback. Uses existing Slugger
OpenAIProvider authentication/configuration; narrower current API transport
because OpenAIProvider.complete forwards legacy max_tokens and drops usage.
"""

import argparse
import dataclasses
import hashlib
import json
import os
from pathlib import Path
import re
import sys

import requests
from models.provider import ProviderConfig, ProviderType
from providers.openai_provider import OpenAIProvider
from web_generation import PASS_CLASSIFICATION, _validate

MODEL = "gpt-6-luna"
MAX_COMPLETION_TOKENS = 16000
MAX_PROMPT_BYTES = 8192
MAX_MAINTENANCE_PROMPT_BYTES = 32768
MAX_RESPONSE_BYTES = 512 * 1024
OUTPUT_NAMES = frozenset(("index.html", "styles.css", "app.js", "README.md"))
SECRET = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})"
)


class Rejected(ValueError):
    pass


# Only constant, reviewed labels may appear in a failure receipt. Never
# interpolate exception text, HTTP bodies, headers, URLs, prompts or model data.
REJECTION_LABELS = {
    "duplicate_json_key": ("validation", "duplicate_json_key"),
    "invalid_response_text": ("candidate", "invalid_response_text"),
    "candidate_json_malformed": ("candidate", "json_malformed"),
    "exact_output_paths": ("candidate", "exact_output_paths"),
    "invalid_text_or_secret": ("candidate", "invalid_text_or_secret"),
    "candidate_structure": ("candidate", "candidate_structure"),
    "provider_or_prompt_unavailable": ("admission", "provider_or_prompt_unavailable"),
    "provider_identity": ("admission", "provider_identity"),
    "provider_http_auth": ("transport", "http_auth"),
    "provider_http_rate_limit": ("transport", "http_rate_limit"),
    "provider_http_client": ("transport", "http_client"),
    "provider_http_server": ("transport", "http_server"),
    "provider_http_redirect": ("transport", "http_redirect"),
    "provider_http_other": ("transport", "http_other"),
    "response_size": ("transport", "response_size"),
    "provider_json_malformed": ("envelope", "json_malformed"),
    "provider_model_mismatch": ("envelope", "model_mismatch"),
    "provider_choice_shape": ("envelope", "choice_shape"),
    "provider_finish_length": ("envelope", "finish_length"),
    "provider_finish_content_filter": ("envelope", "finish_content_filter"),
    "provider_finish_other": ("envelope", "finish_other"),
    "usage_unverified_or_out_of_bound": (
        "envelope",
        "usage_unverified_or_out_of_bound",
    ),
    "provider_refusal_or_tool_call": ("envelope", "refusal_or_tool_call"),
    "prompt_size": ("admission", "prompt_size"),
    "existing_provider_credential_missing": ("admission", "credential_missing"),
    "output_exists": ("local", "output_exists"),
    "invalid_mode": ("admission", "invalid_mode"),
    "prompt_required": ("admission", "prompt_required"),
}


def http_rejection(status):
    if type(status) is int:
        if status in (401, 403):
            return "provider_http_auth"
        if status == 429:
            return "provider_http_rate_limit"
        if 400 <= status < 500:
            return "provider_http_client"
        if 500 <= status < 600:
            return "provider_http_server"
        if 300 <= status < 400:
            return "provider_http_redirect"
    return "provider_http_other"


def safe_failure_label(exc):
    if type(exc) is Rejected:
        if len(exc.args) == 1 and type(exc.args[0]) is str:
            return REJECTION_LABELS.get(exc.args[0], ("unknown", "rejection"))
        return "unknown", "rejection"
    # RequestException subclasses OSError; keep the transport cases first.
    if isinstance(exc, requests.Timeout):
        return "transport", "timeout"
    if isinstance(exc, requests.ConnectionError):
        return "transport", "connection"
    if isinstance(exc, requests.RequestException):
        return "transport", "request_error"
    if isinstance(exc, UnicodeError):
        return "validation", "encoding"
    if isinstance(exc, json.JSONDecodeError):
        return "validation", "json_malformed"
    if isinstance(exc, OSError):
        return "local", "io_error"
    if isinstance(exc, (TypeError, AttributeError, KeyError, ValueError)):
        return "validation", "shape_or_value"
    return "unknown", "failure"


def unique_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise Rejected("duplicate_json_key")
        out[key] = value
    return out


def candidate_from_text(text):
    if type(text) is not str or len(text.encode("utf-8")) > MAX_RESPONSE_BYTES:
        raise Rejected("invalid_response_text")
    try:
        data = json.loads(text, object_pairs_hook=unique_object)
    except json.JSONDecodeError:
        raise Rejected("candidate_json_malformed") from None
    if type(data) is not dict or set(data) != OUTPUT_NAMES:
        raise Rejected("exact_output_paths")
    if any(type(x) is not str or SECRET.search(x) for x in data.values()):
        raise Rejected("invalid_text_or_secret")
    files = {name: value.encode("utf-8") for name, value in data.items()}
    # Reuse the qualified structural validator only. Never call the mock
    # generator with a real provider or report its mock classification.
    checked = _validate(files)
    if checked.classification != PASS_CLASSIFICATION:
        raise Rejected("candidate_structure")
    return files, [dataclasses.asdict(i) for i in checked.inventory]


def prompt_size_ok(prompt, bound):
    return (
        type(prompt) is str
        and bound in (MAX_PROMPT_BYTES, MAX_MAINTENANCE_PROMPT_BYTES)
        and 0 < len(prompt.encode("utf-8")) <= bound
    )


class ExperimentalWebProvider(OpenAIProvider):
    """Single text-only request; no tools, redirects or automatic retries."""

    def generate_web_once(self, prompt, *, max_prompt_bytes=MAX_PROMPT_BYTES):
        if not self.is_available() or not prompt_size_ok(prompt, max_prompt_bytes):
            raise Rejected("provider_or_prompt_unavailable")
        if self.config.model != MODEL or self._base_url != "https://api.openai.com/v1":
            raise Rejected("provider_identity")
        payload = {
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "n": 1,
            "max_completion_tokens": MAX_COMPLETION_TOKENS,
            "reasoning_effort": "low",
            "response_format": {"type": "json_object"},
            "service_tier": "default",
        }
        # No ambient proxies/auth, no redirects, bounded response size.
        chunks = bytearray()
        with requests.Session() as session:
            session.trust_env = False
            with session.post(
                self._base_url + "/chat/completions",
                headers=self._auth_headers(),
                json=payload,
                timeout=(10, 75),
                stream=True,
                allow_redirects=False,
            ) as response:
                if response.status_code != 200:
                    raise Rejected(http_rejection(response.status_code))
                for chunk in response.iter_content(8192):
                    chunks.extend(chunk)
                    if len(chunks) > MAX_RESPONSE_BYTES:
                        raise Rejected("response_size")
        try:
            data = json.loads(chunks.decode("utf-8"), object_pairs_hook=unique_object)
        except json.JSONDecodeError:
            raise Rejected("provider_json_malformed") from None
        choices = data.get("choices")
        model = data.get("model", "")
        if type(model) is not str or not (
            model == MODEL or model.startswith(MODEL + "-")
        ):
            raise Rejected("provider_model_mismatch")
        if type(choices) is not list or len(choices) != 1:
            raise Rejected("provider_choice_shape")
        finish_reason = choices[0].get("finish_reason")
        if finish_reason != "stop":
            if finish_reason == "length":
                raise Rejected("provider_finish_length")
            if finish_reason == "content_filter":
                raise Rejected("provider_finish_content_filter")
            raise Rejected("provider_finish_other")
        usage = data.get("usage", {})
        counts = {k: usage.get(k) for k in ("prompt_tokens", "completion_tokens")}
        if (
            any(type(v) is not int or v < 0 for v in counts.values())
            or counts["prompt_tokens"] > 10000
            or counts["completion_tokens"] > MAX_COMPLETION_TOKENS
        ):
            raise Rejected("usage_unverified_or_out_of_bound")
        message = choices[0].get("message", {})
        if message.get("refusal") or message.get("tool_calls"):
            raise Rejected("provider_refusal_or_tool_call")
        files, inventory = candidate_from_text(message.get("content"))
        return files, inventory, model, counts


def selftest():
    valid = {n: "fixture\n" for n in OUTPUT_NAMES}
    files, inventory = candidate_from_text(json.dumps(valid))
    assert set(files) == OUTPUT_NAMES and len(inventory) == 4
    bad = [
        "{}",
        '{"index.html":"x","index.html":"y"}',
        json.dumps(dict(valid, **{"service-worker.js": "fixture"})),
        json.dumps({**valid, "app.js": ""}),
        json.dumps({**valid, "app.js": "x" * (128 * 1024 + 1)}),
        json.dumps({**valid, "app.js": 42}),
        json.dumps({**valid, "app.js": "sk-" + "X" * 20}),
        "not json",
    ]
    for value in bad:
        try:
            candidate_from_text(value)
        except (Rejected, ValueError):
            continue
        raise AssertionError("negative accepted")
    print("SG001_3_STRUCTURAL_SELFTEST_PASS cases=9 provider_calls=0")
    assert prompt_size_ok("x" * 8192, MAX_PROMPT_BYTES)
    assert not prompt_size_ok("x" * 8193, MAX_PROMPT_BYTES)
    assert prompt_size_ok("x" * 32768, MAX_MAINTENANCE_PROMPT_BYTES)
    assert not prompt_size_ok("x" * 32769, MAX_MAINTENANCE_PROMPT_BYTES)
    assert not prompt_size_ok("x", MAX_MAINTENANCE_PROMPT_BYTES + 1)
    print("SLUGGER_PROMPT_BOUND_SELFTEST_PASS cases=5 provider_calls=0")


def execute(prompt_path, output, *, max_prompt_bytes=MAX_PROMPT_BYTES):
    prompt = prompt_path.read_bytes().decode("utf-8")
    if not prompt_size_ok(prompt, max_prompt_bytes):
        raise Rejected("prompt_size")
    provider = ExperimentalWebProvider(
        ProviderConfig(
            name="sg001-3-experimental",
            provider_type=ProviderType.OPENAI,
            model=MODEL,
            timeout_seconds=75,
        )
    )
    if not provider.is_available():
        raise Rejected("existing_provider_credential_missing")
    # Exact path fixed; existence consumes only this real-generation attempt.
    if output.exists():
        raise Rejected("output_exists")
    marker = Path.home() / ".sg001-3-real-generation-v1-spent"
    marker.mkdir(mode=0o700)  # atomic; no retry on timeout or ambiguous outcome
    output.mkdir(mode=0o700)
    files, inventory, model, usage = provider.generate_web_once(
        prompt, max_prompt_bytes=max_prompt_bytes
    )
    for name in sorted(files):
        with (output / name).open("xb") as handle:
            handle.write(files[name])
    receipt = {
        "disposition": "REAL_CANDIDATE_STRUCTURALLY_VALIDATED_REVIEW_REQUIRED",
        "game_acceptance": "NOT_ESTABLISHED",
        "authority": "none",
        "provider": "openai",
        "requested_model": MODEL,
        "reported_model": model,
        "provider_calls": 1,
        "usage": usage,
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "inventory": inventory,
        "candidate_execution": "NOT_RUN",
    }
    raw = json.dumps(receipt, sort_keys=True, indent=2) + "\n"
    with (output / "qualification.json").open("x", encoding="utf-8") as handle:
        handle.write(raw)
    print("SG001_3_REAL_CANDIDATE_REVIEW_REQUIRED", raw)


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--selftest", action="store_true")
    modes.add_argument("--execute", action="store_true")
    parser.add_argument("--prompt", type=Path)
    parser.add_argument("--protected-maintenance", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        if args.protected_maintenance:
            raise Rejected("invalid_mode")
        selftest()
        return 0
    if args.prompt is None:
        raise Rejected("prompt_required")
    execute(
        args.prompt,
        Path.home() / "sg001-3-desert-rover-candidate-v1",
        max_prompt_bytes=(
            MAX_MAINTENANCE_PROMPT_BYTES
            if args.protected_maintenance
            else MAX_PROMPT_BYTES
        ),
    )
    return 0


def cli():
    try:
        return main()
    except (
        Rejected,
        OSError,
        UnicodeError,
        ValueError,
        requests.RequestException,
        TypeError,
        AttributeError,
        KeyError,
    ) as exc:
        stage, category = safe_failure_label(exc)
        # Preserve the historical HOLD marker, exit status and fail-closed
        # behavior. Only constant allowlisted labels leave the runner.
        print(f"SG001_3_HOLD no_retry no_publication stage={stage} reason={category}")
        return 2


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(cli())
