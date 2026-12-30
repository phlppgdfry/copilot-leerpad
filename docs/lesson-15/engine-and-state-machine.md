# Execution and State Machine

## Deterministic execution

The planner returns a fixed topological order. Ready steps retain declaration
order; no LLM plans the workflow. References resolve only from completed
direct dependencies. The engine validates an MCP result's shape, operation,
and value type, then compares it with the step's expected structured result.
Only a matching result is persisted as successful. A valid-but-wrong result
creates sanitized `expected_output_mismatch` evidence and fails the step.

The asynchronous public API is:

```python
import asyncio
from workflow_engine import SQLiteStore, WorkflowEngine

store = SQLiteStore("./workflow.sqlite")
result = asyncio.run(WorkflowEngine(store).run(workflow))
print(result.state, result.outputs, result.failures, result.metrics)
store.close()
```

Tests can inject the clock, duration clock, sleep function, timeout wait
function, tool runner, and local SQLite path. This makes retries and failures
repeatable without network access or real backoff delays.

## State machines

The central transition table is in `workflow_engine/state.py`.

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> RUNNING
    RUNNING --> WAITING_APPROVAL
    WAITING_APPROVAL --> RUNNING
    RUNNING --> RECOVERY_REQUIRED
    RECOVERY_REQUIRED --> RUNNING
    RUNNING --> SUCCEEDED
    RUNNING --> FAILED
    RUNNING --> CANCELLED
    WAITING_APPROVAL --> FAILED
    WAITING_APPROVAL --> CANCELLED
    RECOVERY_REQUIRED --> WAITING_APPROVAL
    RECOVERY_REQUIRED --> FAILED
    RECOVERY_REQUIRED --> CANCELLED
```

Steps have corresponding states plus `PENDING`. `SUCCEEDED`, `FAILED`, and
`CANCELLED` are terminal. Illegal transitions raise errors rather than
silently changing the state.

## Retry, timeout, and cancellation

A step's typed retry policy allows 1–5 attempts, backoff up to 30 seconds, and
only the named transient classes `transient_error` and `timeout`. A step
timeout is greater than zero and at most 60 seconds. Other tool failures are
not retried. Attempt records store sanitized error codes, not arbitrary
exception messages.

Cancellation is cooperative. An `asyncio` cancellation is propagated to the
MCP client so its context managers can close. The attempt, running step, and
workflow record are updated before cancellation is re-raised.

## Approval gate

A step with `approval_scope` runs only after a receipt from a configured
`ApprovalProvider`. The receipt binds the workflow digest, plan version, step,
exact action/arguments, and scope. Without a provider, the workflow waits in
`WAITING_APPROVAL`; a Boolean in workflow input is not authorization.

`SimulatedApprovalProvider` is test/demo-only. It does not prove that a human
reviewed an action and is not production authentication.

## Failure and recovery trace

The recovery example injects a transient error on the first call, then returns
the expected sum on the second call. This is a deterministic local fixture,
not an external agent or service:

```mermaid
sequenceDiagram
    participant E as Workflow engine
    participant S as SQLite store
    participant T as Fixed Calculator tool adapter
    E->>S: Persist RUNNING and attempt 1
    E->>T: calculator_add(20, 22)
    T-->>E: transient_error (fixture)
    E->>S: Record retryable failure and invocation duration
    E->>S: Persist bounded backoff and attempt 2
    E->>T: calculator_add(20, 22)
    T-->>E: {operation: add, result: 42}
    E->>E: Compare with expected result 42
    E->>S: Persist output and SUCCEEDED transitions
```

A regression mismatch takes the failure branch: its structured `expected` and
`actual` values are recorded, the step fails, independent cases continue, and
the overall workflow finishes `FAILED`. A wrong result can never be reported
as success.

## Results and metrics

`ExecutionResult` includes workflow ID/state, correlation ID, validated
outputs, sanitized failures, typed tool-invocation evidence, timeline, and
metrics. Metrics cover tool ID and invocation counts, per-invocation duration,
total/average attempt duration, execution duration, completion/failure rates,
and retry rate. These are audit/summary data, not exactly-once guarantees.
