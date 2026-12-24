# Slugger

Slugger is the execution and product-generation boundary in the Young Consultations
AI-assisted delivery system. The authoritative product direction is
[`docs/VISION.md`](docs/VISION.md); [`AI_CONTEXT.md`](AI_CONTEXT.md) defines the
required reading order and implementation policy.

## Current next-MVP status

The supported target interface is the organization next-MVP adapter described by
[`docs/next-mvp.md`](docs/next-mvp.md). It consumes
`ai-sdlc-contract/v2`, executes only an admitted task in this repository,
produces at most one validated managed draft pull request, and sends one canonical
result.

The issue #135 recovery work is no longer an unpublished candidate. The current
organization registry binds Slugger to immutable target
`codex-adapter-v5.1.2` at
`ede0e79bcb137c4e5d5c319a046317a1d212a73a`, with passing
`TC-MVP-CI-001` offline conformance evidence. Slugger is **enabled** in the
published 5.1.2 runtime state. The live verify-only delivery
[portfolio task #185](https://github.com/Young-Consultations/portfolio-tasks/issues/185)
passed validation and tests and returned a receiver-validated source result.
Separate no-model canary and readiness verification established publication
readiness for this release. Current target activation remains separate mutable
control-plane state enforced by the organization router.

The single `.github/workflows/codex-execute.yml` remains the canonical target
entry point; there is no parallel target adapter. Its exact 5.1.2 workflow/adapter
content and receiver pin are immutable target evidence and are not rewritten by
this documentation reconciliation. There is currently no supported local CLI,
manual Codex demo, direct production publication, certification, release, or
full-SDLC execution path.

The organization source/control plane is currently published as
`ai-sdlc-v5.1.2`. Slugger's target-specific compatibility evidence remains:

```text
target adapter: codex-adapter-v5.1.2
target commit: ede0e79bcb137c4e5d5c319a046317a1d212a73a
control-plane release: ai-sdlc-v5.1.2
control-plane commit: 218229b9c330af45d4bfe27764d2fe8d624d8f0b
shared compatibility source: Young-Consultations/.github@e27b8a541afbd27b4be5606a19ffa43637ad312a
contract: ai-sdlc-contract/v2
fixture manifest: TC-MVP-CI-001 v2.3.0 (29 scenarios)
```

The first separately authorized REAL implementation delivery is
[portfolio task #186](https://github.com/Young-Consultations/portfolio-tasks/issues/186).
Its first attempt passed validation and tests, returned a canonical authenticated
result, and produced [draft PR #122](https://github.com/Young-Consultations/slugger/pull/122).
This is implementation-to-draft evidence, not human acceptance, merge,
deployment, or authority for further execution. No retries, reapproval, replay,
or automatic enablement of other targets are authorized.

Canonical schemas and fixtures remain owned by the organization control plane.
The byte-identical copies checked in here are offline validation inputs bound to
their upstream Git blob identities; they are not a local fork. See
[`docs/shared-contract-orchestration.md`](docs/shared-contract-orchestration.md)
for the subordinate integration summary and
`.ai-sdlc/conformance/tc-mvp-ci-001.json` for zero-effect evidence.

## Repository contents

Existing Python MVP, CLI, multi-agent, provider, publication, approval, release,
and full-SDLC modules and their tests are retained only as quarantined historical
or experimental blueprints. They are not installed as a console command, are not
called by the target workflow, and do not establish supported behavior or
next-MVP conformance. [`docs/mvp.md`](docs/mvp.md) is explicitly historical and
[`docs/production-readiness.md`](docs/production-readiness.md) is longer-term
background.

The repository-wide disposition and migration record is
[`docs/next-mvp-migration.md`](docs/next-mvp-migration.md).

## Development checks

Normal CI is hermetic: it has read-only repository permission and does not call
Codex or mutate GitHub branches or pull requests. Blueprint regression tests remain
to detect accidental code decay while extraction/removal decisions are deferred;
they are not next-MVP acceptance or certification evidence.

```bash
pip install -c constraints-ci.txt -e ".[test]"
ruff check .
ruff format --check .
python -m mypy mvp cli
pytest tests/
python -m build
git diff --check
```

## Responsibility boundary

Slugger does not own portfolio intent, priority, or approval; organization
contracts, routing, registration, compatibility, or result receiving; human
review or merge; release, deployment, or production decisions; or sibling
repository implementation. Automation will end at a draft pull request and a
canonical result. Local implementation and conformance do not enable the target;
activation remains an organization control-plane decision with fail-closed
behavior and deny-only rollback authority. Human review and merge remain required.

See [`CONTRIBUTING.md`](CONTRIBUTING.md), [`SECURITY.md`](SECURITY.md), and
[`docs/mvp-merge-governance.md`](docs/mvp-merge-governance.md) before contributing.
