# Lesson 16 Test Evidence

Locally executed in this worktree:

```text
python -m pytest -q tests/test_multi_agent_orchestration.py
36 passed, 1 dependency deprecation warning

python -m pytest -q
255 passed, 1 dependency deprecation warning
```

The orchestration tests cover dependency validation, scheduling, retries,
role/capability enforcement, handoff provenance and delivery, conflict
resolution/serialization, cancellation and blocked dependents, output/evidence
gates, comparison failure behavior, and the four-role pipeline. The repeated
pipeline test uses one SQLite database and verifies that two runs have distinct
workflow IDs and leave 14 actual tool-invocation rows (7 after the first run,
then 14 total).

The pipeline's **Tester** is a deterministic role adapter that runs the fixed
seven-case Calculator regression through the local `WorkflowEngine` and MCP
tools. Its evidence is the persisted workflow result and structured case
outputs, including the actual invocation count. The **Reviewer** is also a
deterministic adapter: it checks the returned workflow state, invocation count,
and declared simulation scope. It does not independently run pytest or inspect
an actual repository diff. The executed pytest results above are separate
repository test-run evidence.

Both pytest commands ran locally with Python 3.14.10. **REAL NATIVE execution:
NOT TESTED. MANUAL execution: NOT TESTED.** External CI, packaging builds, and
other validators were not run.
