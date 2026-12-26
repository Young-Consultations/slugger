# Slugger independent product — task-package prototype
Status: **native synthetic prototype technically verified; proposed-only, not a delivery or approval interface.**

This product experiment is independent of the accepted V5.1.2 target adapter. The immutable tag remains `ede0e79bcb137c4e5d5c319a046317a1d212a73a`, and the historical documentation-only baseline was `afd10cbc05c9b1b8dc219d0653110478c3e0f8fd`. Original managed draft #122 is preserved; independent #123 was separately merged. No target workflow, router, activation, approval, publication or deployment behavior changes.

Given a human-supplied sanitized selected-file inventory and a feature/defect request, the standard-library CLI produces a deterministic repository context assessment, risk observations, implementation plan, acceptance criteria and a proposed Portfolio-compatible issue body. It reports partial inventory/unknowns, does not authenticate source claims or infer code semantics, and cannot submit an issue. Suggested label is only chatgpt-task; executor human, review-required sensitivity; authorization none. No model, network, credentials, subprocess or repository write. Slugger proposal paths remain limited to product, docs/product and tests/product. The additional Consulting Workbench slice described below is proposal-only. Historical experimental orchestration stays quarantined.

The Dec 23, 2026 Arizona Pi demonstration exercised exact task-package program, example and tests. Nine focused tests plus one exact source-only Portfolio parser fixture passed; deterministic output matched and malformed/oversized input rejected. Parser-only fixture used the existing Portfolio source parser at commit d8a0e9d58e29ac00859fb673d9eb677f33b177ed, blob aaf662d2391c51f1fbeec28b9c6d3997c26791d5; the full Portfolio package was not installed or tested. Example is synthetic against a historical selected inventory, not an authorized task.

Usage only within separately approved execution scope:
```sh
cd product/task-package
python3 -B -S -m unittest -v test_task_package
python3 -B -S task_package.py < example.json
```
The Dec 24 Pi format-only qualification reformatted all three Python files, preserved their ASTs and comments, passed lint and all ten focused tests, and reproduced the prior demo digest. The separate compatibility fixture is deliberately not named `test_*.py` to prevent accidental collection without the pinned parser. For an independently authorized parser-only check, put the exact pinned Portfolio parser package source on PYTHONPATH and run `python3 -B -S -m unittest -v portfolio_compatibility_fixture` from the prototype directory; do not install a second router. A human checks the proposal before manually entering it into existing Portfolio Tasks. No new delivery, model, approval label or effect is authorized by technical success.

## Bounded Consulting Workbench proposals

The integrated proposal CLI supports Feature proposals for
`Young-Consultations/consulting-playbook` limited to these exact paths:

- `consulting/workbench/workbench.py`
- `consulting/workbench/test_workbench.py`
- `consulting/workbench/README.md`

Use the existing input structure; provide a sanitized inventory for an exact
Consulting commit, set `context.repository` to the Consulting repository,
`request.kind` to `Feature`, and `request.affected_paths` to a nonempty
subset of these paths. Run `python3 -B -S task_package.py < reviewed.json`
only within authorized scope. The output uses Project consulting-playbook
and the Consulting target repository, with human executor, review-required
sensitivity, proposed status, no authorization and only the chatgpt-task label
suggestion. Other task kinds, unlisted paths and other repositories are denied.
Partial inventory and unobserved paths still require review.

Proposal support does not grant governed delivery authority. The frozen V5.1.2
Slugger execution validator rejected changes under product/ during Portfolio
#190; that failure remains a separate policy gap. The separately integrated correction does not change the validator, adapter or
release. Its native verification covered 12 focused product tests, one exact
Portfolio parser compatibility fixture, 13 denied CLI cases and byte-identical
legacy output; PR #125 also passed its 10 pre/postmerge CI jobs. The original
#190 remains a failed governed delivery. Proposal support is not permission to
execute.

## Advisory review tools (independent product)

The proposal CLI remains unchanged. Two separate, standard-library read-only
commands reuse the existing advisory reviewers; they do not run tests or fetch
evidence. Provide only sanitized, human-reviewed inputs.

- `verification_review.py`: requirement IDs, exact criteria, proof kinds and
  expected entrypoints are compared with reported observations of the same
  repository and immutable candidate. A green contract-only test cannot match a
  product-entrypoint requirement.
- `delivery_intent_review.py`: reuses that trace and checks explicit incomplete
  executor signals, identity-bound technical results, required changed paths,
  criterion mapping completeness and independent correction tree identity.

The example packet builders in `test_verification_review.py` and
`test_delivery_intent_review.py` show each exact JSON input shape without
historical records. For separately authorized local use, prepare the packet
manually, review it, then run:

```sh
python3 -B -S verification_review.py < trace.json
python3 -B -S delivery_intent_review.py < delivery.json
python3 -B -S -m unittest -v test_verification_review test_delivery_intent_review
```

Review output is deterministic and advisory. Missing or contradictory proof is
unresolved; reported matches still require human judgment. The tools do not
authenticate evidence, establish semantic acceptance, approve integration,
change target policy, grant execution or submit a task. No private historical
fixtures or evidence locators belong in the public product. The four Python files passed nine focused synthetic tests on the designated
Raspberry Pi on December 25, 2026, including actual CLI behavior, after serial
Ruff formatting preserved their ASTs and comments. This technical evidence is
not operational qualification or integration acceptance. Historical evidence
was not replayed.
