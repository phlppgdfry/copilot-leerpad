# Lesson 15 Implementation Plan

## Objective and baseline

Build a local, deterministic, resumable workflow engine that executes only
validated, allowlisted actions; records state and evidence durably; and makes
approval, retry, cancellation, and recovery behavior explicit.

The implementation target is
`/Users/philippegodfroy/Developer/copilot-leerpad`, branch
`lesson-15/autonomous-agent-workflows`, based on clean `main` at
`ff195a19cb024e023f5e699200f46255dea0c7b1`. The package supports Python 3.11
and newer, pins MCP SDK 2.4.1, and CI tests Python 3.11–3.14. Baseline evidence
from this checkout is 156 passing tests, passing workflow and MCP research
validators, and one existing AnyIO `CallSpec2` deprecation warning. Calculator
logic and the Lesson 14 stdio MCP server are compatibility boundaries.

## Scope and non-goals

In scope:

- Strict, versioned workflow/task/step/handoff/evidence contracts.
- Deterministic DAG validation and scheduling; no LLM is needed to form a
  basic plan.
- An explicit finite-state machine, bounded retries/timeouts, cooperative
  cancellation, correlation IDs, and structured execution results.
- A SQLite store with schema versioning, transactions, state validation,
  transition history, step attempts, and safe recovery.
- Approval providers that bind a receipt to the workflow, step, action, scope,
  arguments, and plan version. Simulated approval is test/example-only; the
  engine must not treat a Boolean in workflow input as human authorization.
- A fixed, least-capability Calculator tool registry and at least one real
  SDK-managed stdio MCP subprocess workflow.
- Three reproducible examples: calculator pipeline, bounded regression
  analysis, and transient-failure/recovery demonstration.
- Offline security and recovery tests, packaging/CI coverage, usage and
  security documentation, an evidence-backed scorecard, and a pending learner
  assessment.

Out of scope:

- Changing Calculator behavior or the Lesson 14 MCP server.
- Arbitrary shell/Python execution, dynamic imports, plug-in loading, or
  workflow-selected process commands.
- Claiming exactly-once invocation across SQLite and an external MCP server.
- A live model provider, native Copilot subagent invocation, or real human
  approval UI. Role handoffs and approval interfaces will be explicit and
  testable. A deterministic role adapter is test-only and will not be
  represented as a live service.
- Installing gh-aw globally, dispatching workflows, or making GitHub writes.

## Architecture and file-level changes

Add:

- `workflow_engine/__init__.py` — stable, small public API.
- `workflow_engine/contracts.py` — typed/versioned workflow, task, step,
  handoff, action, approval, evidence, failure, retry, and result models;
  strict JSON-only serialization and validation.
- `workflow_engine/planner.py` — deterministic dependency validation and
  topological ordering; reject duplicate/unknown IDs and cycles.
- `workflow_engine/state.py` — workflow/step states and the sole transition
  policy, including terminal-state rules.
- `workflow_engine/approvals.py` — approval-provider protocol, bound receipts,
  verifier, and explicitly simulated test adapter.
- `workflow_engine/store.py` — versioned SQLite schema, transactions,
  compare-and-set state claims, persisted steps/attempts/receipts/events,
  checksum validation, timeline, and simple metrics.
- `workflow_engine/engine.py` — validated planning/execution, allowlisted
  dispatch, dependency resolution, output checks, retries, timeout,
  cancellation, resume, and structured final results.
- `workflow_engine/mcp.py` — fixed Calculator MCP tool schemas and official
  SDK stdio client lifecycle; no workflow-controlled command or tool name.
- `workflow_engine/examples.py` — three bounded workflows and a local
  demonstration entry point using an explicitly supplied database path.
- `docs/workflow-contract.schema.json` — machine-readable versioned contract
  shape aligned with runtime validation.

Add focused tests:

- `tests/test_workflow_contracts.py`
- `tests/test_workflow_planner.py`
- `tests/test_workflow_state.py`
- `tests/test_workflow_approvals.py`
- `tests/test_workflow_store.py`
- `tests/test_workflow_engine.py`
- `tests/test_workflow_mcp.py`
- `tests/test_workflow_examples.py`

Add Lesson 15 documentation under `docs/lesson-15/`: architecture, engine and
state machine, MCP integration, persistence/recovery, security boundaries,
gh-aw research/blocker, test evidence, scorecard, learner assessment, and final
report. Add a short README entry linking to the guide.

Modify `pyproject.toml` to package `workflow_engine` while preserving current
flat modules and console scripts. Extend the existing wheel-install smoke test
to import and exercise the packaged workflow API. No new runtime dependency is
planned beyond the existing MCP SDK pin.

## Contracts, execution, and safety decisions

- Definitions are validated before planning or execution. Only JSON values and
  explicit step-output references are serializable; no pickle, `eval`, `exec`,
  arbitrary module names, paths, or commands.
- `evidence_requirements` is validated metadata. The runtime writes its
  standard evidence channels but does not gate completion on per-run
  category-presence checks.
- The deterministic planner preserves declaration order as the tie-breaker
  among otherwise-ready steps.
- A run persists its definition digest and correlation ID. Reusing an ID with
  a different definition is rejected; completed/cancelled runs are terminal
  and are not silently executed again.
- The engine has one centralized transition table. Illegal transitions fail
  explicitly. Each transition and tool attempt is committed with its
  evidence/audit event in a short SQLite transaction.
- Retry counts and backoff are capped and injected for deterministic tests.
  Only classified transient errors are retried. Timeouts and cancellation
  clean up the MCP client lifecycle.
- Calculator tools are side-effect-free, so recovery may safely replay an
  interrupted in-flight arithmetic call using the same persisted idempotency
  key. Previously completed steps are returned from storage and never
  re-invoked. For a future non-replay-safe adapter, uncertain in-flight
  outcomes must block for reconciliation. A crash can still mean an external
  call happened zero or one times; exactly-once execution is not promised.
- Approval receipts are produced and verified by the configured provider and
  bind the approved plan/step/action/scope/arguments. A changed definition
  invalidates the receipt. The sample provider is simulated and cannot prove
  real human authorization.
- Persist only validated, bounded structured results and sanitized event
  metadata. Validate records on read; checksums detect accidental or
  single-field tampering but are not cryptographic protection against an
  attacker able to rewrite the database and recompute the checksum.
- The tool registry is fixed to known Calculator MCP operations. MCP inputs
  and structured outputs are checked against strict schemas and expected
  results; tool output is treated as data, never as instructions.
- Native multi-agent delegation is not exposed as a Python runtime API in this
  repository. A deterministic test-only role adapter exercises objective-bound
  handoffs; it is not used by the runtime. Document native delegation as NOT
  TESTED.

## gh-aw research decision

Official GitHub Agentic Workflows documentation was checked for architecture,
permissions, engines, compilation, safe outputs, and billing/cost controls.
The supported source format is Markdown with YAML frontmatter, compiled by
`gh aw compile` to a generated lock workflow. Documentation describes
read-only permissions by default, SafeOutputs for gated writes, multiple
engines, and configurable run/credit/time limits. This checkout has no gh-aw
extension installed; `gh aw --help` returns installation guidance. Installing
the extension would change global CLI state and has not been authorized.
Therefore no uncompiled gh-aw workflow or generated lock file will be added.
The exact setup/verification steps and security caveats will be documented;
the local engine remains usable without gh-aw.

## Validation and acceptance criteria

Add deterministic tests for:

- Valid/invalid contract versions, unknown fields/actions, prompt-injection
  content treated as inert data, JSON-only values, and bounded inputs.
- Stable DAG scheduling, duplicate/missing IDs, invalid dependencies, and
  cycles.
- Every allowed/forbidden state transition and terminal-state re-execution.
- Approval pending/rejection, receipt provenance, argument/scope/plan changes,
  and simulated approval explicitly distinguished from human authorization.
- Transaction rollback, reopen/recovery, duplicate IDs, checksum/state
  corruption, completed-step replay prevention, and concurrent claims.
- Transient/permanent errors, bounded attempts/backoff, timeout, cancellation,
  invalid tool output, missing dependency, interrupted execution, and
  idempotency behavior.
- Unauthorized tool/write attempts, forged results, malicious tool text,
  untrusted evidence, secret-shaped content, arbitrary command attempts, and
  resource limits.
- Real Calculator MCP stdio subprocess discovery/calls/lifecycle, plus all
  three repeatable examples and their success/recovery traces.

Run:

```bash
python -m pytest -v
python scripts/validate_agent_workflow.py
python scripts/validate_mcp_research.py docs/agent-evaluations/lesson-13-simulated-report.json
python -m build
git diff --check
```

Also run the repository's wheel-install/CLI smoke test and Calculator CLI
regression checks. Request independent Tester and Reviewer audits against
`main`; resolve BLOCKER/MAJOR findings and rerun affected tests.

Technical PASS requires all mandatory local tests, validators, packaging and
security checks to pass; actual stdio MCP success; verified persistence,
recovery, and approval gates; no unresolved BLOCKER/MAJOR finding; and
evidence-backed reports. gh-aw and native multi-agent integrations remain
explicitly unverified and prevent claims that those external capabilities ran.
Learning remains PENDING until the learner completes the assessment and
practical challenge.

## Estimated complexity and known risks

Estimated complexity: **large**, because this change combines a state machine,
durable recovery, authorization boundaries, an actual MCP subprocess client,
packaging, and a broad failure/security matrix. Keep milestones small and do
not add framework dependencies.

Principal risks are schema drift, concurrent or interrupted state changes,
MCP SDK timeout/cancellation semantics across Python 3.11–3.14, corrupted
SQLite state, misleading simulated approvals, and uncertainty around external
calls during process failure. Tests must exercise failure paths; documentation
must distinguish guarantees from limitations.
