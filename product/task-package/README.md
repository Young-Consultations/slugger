# Slugger independent product — task-package prototype
Status: **native synthetic prototype technically verified; proposed-only, not a delivery or approval interface.**

This product experiment is independent of the accepted V5.1.2 target adapter. The immutable tag remains `ede0e79bcb137c4e5d5c319a046317a1d212a73a`, and the current documentation-only main baseline is `afd10cbc05c9b1b8dc219d0653110478c3e0f8fd`. Original managed draft #122 is preserved; independent #123 was separately merged. No target workflow, router, activation, approval, publication or deployment behavior changes.

Given a human-supplied sanitized selected-file inventory and a feature/defect request, the standard-library CLI produces a deterministic repository context assessment, risk observations, implementation plan, acceptance criteria and a proposed Portfolio-compatible issue body. It reports partial inventory/unknowns, does not authenticate source claims or infer code semantics, and cannot submit an issue. Suggested label is only chatgpt-task; executor human, review-required sensitivity; authorization none. No model, network, credentials, subprocess or repository write. Allowed proposal paths are limited to product, docs/product and tests/product. Historical experimental orchestration stays quarantined.

The Dec 23, 2026 Arizona Pi demonstration exercised exact task-package program, example and tests. Nine focused tests plus one exact source-only Portfolio parser fixture passed; deterministic output matched and malformed/oversized input rejected. Parser-only fixture used the existing Portfolio source parser at commit d8a0e9d58e29ac00859fb673d9eb677f33b177ed, blob aaf662d2391c51f1fbeec28b9c6d3997c26791d5; the full Portfolio package was not installed or tested. Example is synthetic against a historical selected inventory, not an authorized task.

Usage only within separately approved execution scope:
```sh
cd product/task-package
python3 -B -S -m unittest -v test_task_package
python3 -B -S task_package.py < example.json
```
The Dec 24 Pi format-only qualification reformatted all three Python files, preserved their ASTs and comments, passed lint and all ten focused tests, and reproduced the prior demo digest. The separate compatibility fixture is deliberately not named `test_*.py` to prevent accidental collection without the pinned parser. For an independently authorized parser-only check, put the exact pinned Portfolio parser package source on PYTHONPATH and run `python3 -B -S -m unittest -v portfolio_compatibility_fixture` from the prototype directory; do not install a second router. A human checks the proposal before manually entering it into existing Portfolio Tasks. No new delivery, model, approval label or effect is authorized by technical success.
