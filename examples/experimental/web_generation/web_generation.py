"""SG-001.2a: independent, experimental mock-only static-web intake."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from typing import Callable

MAX_IDEA_BYTES = 2000
MAX_FILES = 32
MAX_FILE_BYTES = 128 * 1024
MAX_TOTAL_BYTES = 512 * 1024
MAX_PATH = 250
REQUIRED = frozenset({"index.html", "app.js", "styles.css", "README.md"})
OPTIONAL = frozenset({"manifest.json", "service-worker.js"})
ASSET_SUFFIXES = (".txt", ".md", ".css", ".js", ".html", ".json")
PROJECT = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
SECRET_COMPONENT = re.compile(
    r"(?:^|[._-])(?:secrets?|credentials?|tokens?|password|passwd|private)(?:$|[._-])",
    re.IGNORECASE,
)
PASS_CLASSIFICATION = "MOCK_CANDIDATE_VALIDATED_NOT_GAME_ACCEPTANCE"


@dataclass(frozen=True)
class InventoryEntry:
    path: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class Result:
    classification: str
    provider_calls: int
    diagnostics: tuple[str, ...] = ()
    inventory: tuple[InventoryEntry, ...] = ()


def _request_ok(project_name: object, idea: object) -> bool:
    if type(project_name) is not str or not 1 <= len(project_name) <= 80:
        return False
    if not PROJECT.fullmatch(project_name):
        return False
    if type(idea) is not str or not idea.strip() or len(idea) > MAX_IDEA_BYTES:
        return False
    try:
        return len(idea.encode("utf-8")) <= MAX_IDEA_BYTES
    except UnicodeError:
        return False


def _render(project_name: str, idea: str) -> str:
    # JSON preserves the original idea without allowing it to add policy fields.
    return json.dumps(
        {
            "profile": "SG-001-web-mock-v1",
            "project_name": project_name,
            "idea": idea,
            "required": sorted(REQUIRED),
            "optional": sorted(OPTIONAL),
            "asset_suffixes": ASSET_SUFFIXES,
            "limits": [MAX_FILES, MAX_FILE_BYTES, MAX_TOTAL_BYTES],
            "boundary": "mock only; no materialization, execution, or publication",
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def _allowed_path(path: object) -> bool:
    if type(path) is not str or not 1 <= len(path) <= MAX_PATH:
        return False
    parts = path.split("/")
    if any(not SEGMENT.fullmatch(part) for part in parts):
        return False
    if any(
        SECRET_COMPONENT.search(part)
        or part.casefold().startswith(("id_rsa", "id_dsa", "id_ed25519", "id_ecdsa"))
        for part in parts
    ):
        return False
    return (
        path in REQUIRED
        or path in OPTIONAL
        or (
            len(parts) >= 2
            and parts[0] == "assets"
            and parts[-1].endswith(ASSET_SUFFIXES)
        )
    )


def _validate(candidate: object) -> Result:
    # A plain mapping of immutable bytes only; do not invoke custom mapping hooks.
    if type(candidate) is not dict:
        return Result("INVALID_CANDIDATE", 1, ("not_plain_mapping",))
    if not 1 <= len(candidate) <= MAX_FILES:
        return Result("INVALID_CANDIDATE", 1, ("file_count",))
    errors: set[str] = set()
    folded: set[str] = set()
    total = 0
    for path, data in candidate.items():
        if not _allowed_path(path):
            errors.add("unsupported_or_unsafe_path")
            continue
        key = path.casefold()
        if key in folded or any(
            key.startswith(old + "/") or old.startswith(key + "/") for old in folded
        ):
            errors.add("duplicate_or_case_collision")
        folded.add(key)
        if type(data) is not bytes:
            errors.add("invalid_content_type")
            continue
        total += len(data)
        if not 1 <= len(data) <= MAX_FILE_BYTES:
            errors.add("file_size")
            continue
        try:
            data.decode("utf-8")
        except UnicodeError:
            errors.add("invalid_utf8")
    if total > MAX_TOTAL_BYTES:
        errors.add("aggregate_size")
    if not REQUIRED.issubset(candidate):
        errors.add("missing_required_files")
    if errors:
        return Result("INVALID_CANDIDATE", 1, tuple(sorted(errors)))
    inventory = tuple(
        InventoryEntry(
            path, len(candidate[path]), hashlib.sha256(candidate[path]).hexdigest()
        )
        for path in sorted(candidate)
    )
    return Result(PASS_CLASSIFICATION, 1, inventory=inventory)


def generate_mock_web_candidate(
    project_name: str,
    idea: str,
    provider: Callable[[str], object],
) -> Result:
    """Invoke the supplied mock once; never create a default provider.

    The caller must inject an inert fixture, not a real service. Structural
    validation is neither a JavaScript safety proof nor game acceptance.
    """
    if not _request_ok(project_name, idea):
        return Result("INVALID_REQUEST", 0, ("invalid_request",))
    if not callable(provider):
        return Result("INVALID_PROVIDER", 0, ("provider_not_callable",))
    instruction = _render(project_name, idea)
    try:
        candidate = provider(instruction)
    except Exception:
        return Result("PROVIDER_ERROR", 1, ("provider_exception",))
    return _validate(candidate)
