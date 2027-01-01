# Lesson 16 Architecture

The orchestration layer is additive. It reuses the Lesson 15 JSON validation,
retry policy, approval concepts, MCP tool allowlist, and SQLite workflow engine.

## Domain types

- `AgentIdentity` identifies an agent, role, capabilities, and execution mode.
- `AgentTask` declares objective, role, capabilities, dependencies, inputs,
  outputs, acceptance criteria, evidence, approval, retries, and timeout.
- `HandoffEnvelope` carries source/destination provenance, scope, evidence,
  source task, decisions, risks, approval, and acceptance criteria.
- `TaskExecution` records status, output, error, timestamps, and attempts.
- `TaskExecutionContext` supplies validated dependency outputs and enforces
  capability checks for the trusted in-process adapters.
- `ConflictRecord` represents an unresolved or resolved orchestration conflict.

Execution modes are explicit: `REAL_NATIVE`, `MANUAL`,
`DETERMINISTIC_SIMULATION`, and `NOT_TESTED`.

## Scheduling

`validate_task_dependencies` rejects duplicate IDs, missing dependencies,
self-dependencies, and cycles. `build_ready_batches` produces deterministic
dependency layers. `BoundedParallelScheduler` executes each layer with an
asyncio semaphore, dependency gates, timeout handling, bounded retries,
timestamped results, and deterministic result collection.

The scheduler is an in-process deterministic adapter. A successful task call
does not prove that a live AI agent performed it.
Each run requires an explicit identity assignment for every task. Local tests
and simulations can opt in to identities created by
`deterministic_simulation_assignments`; missing assignments do not trigger
automatic identity creation in the scheduler. `expected_outputs` and
`evidence_requirements` are enforced as returned-output key-presence gates.
Free-form acceptance criteria are not automatically evaluated.

## Representative pipeline

`calculator_mcp_improvement_pipeline` defines the approved four-task chain:

1. Researcher evidence collection.
2. Developer proposal based on the Researcher output.
3. Tester execution of the existing local Calculator MCP regression workflow.
4. Reviewer summary based on the Tester output.

`run_calculator_mcp_improvement_pipeline` runs these deterministic simulations
and requires an explicit SQLite database path. The Tester really invokes the
seven fixed local Calculator MCP tools through `WorkflowEngine`; this is not
the orchestration module running pytest. The Developer only produces a
test-only plan, and the Reviewer checks returned regression evidence and
simulation scope rather than an actual repository diff. The roles are not
independent or native agents. The pipeline does not modify production
Calculator behavior.
