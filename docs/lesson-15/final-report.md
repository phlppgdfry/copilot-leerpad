# Lesson 15 — Final Technical Report

## Assessment

- **Technical status:** **CONDITIONAL PASS — 87/100**
- **Learning assessment:** **EXTERNAL — CHATGPT**; the knowledge check and
  practical challenge remain pending.
- **Branch:** `lesson-15/autonomous-agent-workflows`
- **Base commit:** `ff195a19cb024e023f5e699200f46255dea0c7b1` (Lesson 14
  `origin/main` at local validation).
- **Issue:** #24 (open).
- **PR:** #25 (open against `main`).
- **Implementation commit:** `bcf2cc04df122b44b396215c8697862e5ec38f93`.

The score meets the rubric's numeric threshold, and no unresolved BLOCKER or
MAJOR finding remains. The overall verdict remains conditional because
gh-aw/native agent execution and production human approval were not verified.

## Architecture and execution

The implementation adds the `workflow_engine` package with version-3 JSON
contracts, deterministic DAG planning, a centralized finite-state machine,
approval-provider interfaces, SQLite persistence, bounded execution/recovery,
and a fixed Calculator MCP client. The planner validates identifiers,
dependencies, direct references, cycles, task/step membership, expected
operations, and allowed tools; it orders ready steps deterministically.
Callers provide explicit typed steps. There is no natural-language task
decomposition or live AI planner.

The runtime enforces structured output shape, operation, type, and expected
result. A mismatch records `expected_output_mismatch` and fails the step.
Contracts reject malformed and mixed `$ref` objects. The JSON Schema matches
the runtime constraints for objectives, expected result types, classifier
categories, tolerance, and `$ref` shape.

Valid workflow transitions are:

- `PENDING` → `RUNNING` or `CANCELLED`
- `RUNNING` → `WAITING_APPROVAL`, `SUCCEEDED`, `FAILED`, `CANCELLED`, or
  `RECOVERY_REQUIRED`
- `WAITING_APPROVAL` → `RUNNING`, `FAILED`, or `CANCELLED`
- `RECOVERY_REQUIRED` → `RUNNING`, `WAITING_APPROVAL`, `FAILED`, or
  `CANCELLED`
- `SUCCEEDED`, `FAILED`, and `CANCELLED` are terminal.

Step transitions are separately defined and tested. The engine stores
transition history, step states, outputs, attempts, approvals, invocation
evidence, timestamps, correlation IDs, and failure details in SQLite schema
version 2. Duplicate workflow IDs with changed definitions are rejected.

## Tools, approvals, and reliability

Only these fixed Calculator tools can execute: add, subtract, multiply,
divide, power, percentage, and number classification. The command and MCP
server path are fixed in code; workflow data cannot select arbitrary
commands, modules, or filesystem paths.

Approval receipts bind workflow digest, plan version, step, exact action and
arguments, and scope. Without a provider, approval-gated steps wait. The
included simulated provider is test/demo-only and does not prove human
authorization. No production human approval provider or sensitive external
write tool is included.

Retries are limited to 1–5 attempts, bounded backoff, and classified
transient errors. Persistent idempotency keys and safe replay support the
side-effect-free Calculator tools. Completed steps are not re-invoked.
SQLite and an MCP process do not share a transaction; exactly-once execution
is not claimed. An uncertain external call would require reconciliation.

The 1,001-digit expected-result regression now records a mismatch and reaches
terminal failure rather than leaving workflow state `RUNNING`.

## MCP execution evidence

The installed wheel executed all three examples using the official SDK stdio
client and the local Calculator MCP server:

```text
calculator-pipeline-v1: SUCCEEDED; steps=2, attempts=2, tool_invocations=2, discrepancies=0
regression-analysis-v1: SUCCEEDED; steps=7, attempts=7, tool_invocations=7, discrepancies=0
failure-recovery-v1: SUCCEEDED; steps=1, attempts=2, tool_invocations=2, discrepancies=0
```

The regression workflow checks seven fixed Calculator operations and fails
on discrepancies. The recovery example injects one transient failure, retries,
and succeeds. `evidence_requirements` is validated metadata; the engine writes
its standard evidence channels but does not gate completion on every declared
category being present.

## Validation and audits

- Full suite: **219 passed**, one existing AnyIO `CallSpec2` deprecation
  warning.
- GitHub Python CI: **passed** on Python 3.11, 3.12, 3.13, and 3.14.
- GitHub security checks: CodeQL `Analyze (actions)`, `Analyze (python)`, and
  the combined CodeQL check **passed**.
- `validate_agent_workflow.py`: passed.
- `validate_mcp_research.py`: passed; source report remains read-only.
- Tracked and untracked whitespace checks: passed.
- Wheel/sdist build, temporary wheel installation, installed CLI and workflow
  entry points: passed.
- Calculator CLI compatibility: add `2 + 3` → `5`; subtract `-2 - 3` → `-5`;
  mixed float multiply → `-10.0`; divide `12 / 3` → `4.0`; division-by-zero
  behavior returned the expected error and exit code.
- Independent Tester: **PASS**.
- Independent Reviewer: **PASS**, no remaining findings.
- Credential scan: the sole pattern hit is a synthetic token-shaped security
  test fixture; no real credential was found.

Validation ran on macOS/Python 3.14.10 with MCP SDK 2.4.1. The wheel smoke
used the already-installed MCP SDK through a temporary test environment; it
did not test clean network dependency resolution.

## CI, gh-aw, and learning

GitHub Python CI passed across Python 3.11–3.14, and CodeQL passed. The gh-aw
extension is not installed; no workflow source or generated lock file was
added, and gh-aw compilation or execution was not tested. The deterministic
role adapter and approval provider are test/demo fixtures; native agent
execution remains **NOT TESTED**.

The learner assessment and practical challenge remain **PENDING**. No
knowledge-check answers or learner demonstration were submitted, so this
technical report does not claim learning completion.

## Lesson 16 readiness

Lesson 15 is **not yet integrated into `main`**. Do not start Lesson 16 until
the PR is merged and post-merge tests and both validators pass. This report
does not authorize merging or closing Issue #24; those actions require separate
explicit authorization.
