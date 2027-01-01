# Execution, Security, and Approvals

## Capability enforcement

At scheduler entry, `CapabilityPolicy` verifies that each approved task's role
matches its assigned identity and every task capability is in that identity's
allowlist. `TaskExecutionContext` then gates Calculator MCP calls against both
the task's capabilities and the fixed Calculator tool allowlist. The Tester
uses the `run_tests` capability to invoke the existing `regression_analysis()`
workflow through `WorkflowEngine`; it requires a database path supplied by its
caller.

This is an in-process trusted-adapter boundary, **not an OS sandbox**. A
malicious runner has arbitrary Python execution and can bypass the context;
capability checks constrain only calls made through the context API.
Every scheduler call must provide an identity for every task. Simulations may
explicitly opt in via `deterministic_simulation_assignments(tasks)`; this
helper does not represent live agents or independently granted permissions.

Before a task is marked successful, its returned mapping must contain every
declared `expected_outputs` key and every `evidence_requirements` label. The
gate checks presence, not the meaning or truth of values. Natural-language
`acceptance_criteria` are contract text and are **not automatically evaluated**.

## Handoffs

`HandoffValidator` checks source and destination identities and task roles,
approval, destination capability assignment, direct dependency, and exact
objective/acceptance binding. At delivery time, each evidence reference must
name a key in the completed source task's output. Handoff context must contain
exactly those referenced keys and values, with no additional claims. The
receiver's execution context gets the completed source outputs and validated
handoff records. Supplying handoffs to the scheduler requires one valid
handoff for every declared dependency. Handoff data is strict JSON; it is data,
never authority to elevate privileges.

## Approvals

Approval state is a typed contract field. It is not inferred from text,
workflow data, or model output. The existing Lesson 15 approval provider
continues to bind exact workflow, digest, step, action, arguments, and scope.
The simulated provider is test-only and does not prove human authorization.

## Conflicts and recovery

Unresolved shared-file and duplicate-objective conflicts block affected tasks.
Only exact decisions are accepted: `serialize_by_task_order` for shared-file
conflicts and `confirm_distinct` for duplicate objectives. A resolved
shared-file conflict serializes affected tasks. Natural-language or ambiguous
decisions, including negated variants of the duplicate decision, are rejected.
The scheduler does not silently merge or overwrite incompatible work.

Timeout and transient task failures are bounded by the task retry policy.
Permanent errors, invalid output, and exhausted retries fail closed.
When the caller cancels `BoundedParallelScheduler.run`, the scheduler cancels
every unfinished task it launched, awaits their completion, marks launched
pending/running work cancelled, and only then propagates `CancelledError`.
Cancelled or interrupted tasks are recorded as cancelled or blocked.
The orchestration module does not claim exactly-once execution.

## Sequential/parallel comparison

`compare_sequential_parallel` requires an explicit identity assignment for
every task, approved tasks, matching roles and capabilities, and
`DETERMINISTIC_SIMULATION` execution mode. Tasks must be independent and have
no declared dependencies. The benchmark intentionally calls the same runner
once sequentially and once through the scheduler, so the runner must be
repeatable and side-effect-free. This comparison is a local timing aid, not a
valid benchmark for real agents or runners whose repeated calls have effects.

## Native subagent status

The four named roles in the example are deterministic in-process simulations,
not independent/native agents or manual delegation. The Tester does execute
the existing seven-case Calculator MCP regression locally through
`WorkflowEngine` and reports seven MCP tool invocations. The Reviewer checks
that returned evidence and the declared simulation scope; it does not inspect
an actual repository diff. The Developer returns a test-only plan and does
not edit files. No native Copilot subagent execution is claimed; that status
remains `NOT TESTED`. The pipeline does not run pytest or claim full-suite
validation.
