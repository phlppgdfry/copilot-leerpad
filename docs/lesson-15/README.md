# Lesson 15 — Deterministic Workflow Execution

This lesson introduces a local workflow engine whose actions are validated
before execution. It builds a deterministic plan, uses a fixed Calculator MCP
tool allowlist, and records workflow state and audit evidence in SQLite.

## Reading path

1. [Architecture and contracts](architecture.md)
2. [Execution and state machine](engine-and-state-machine.md)
3. [SQLite and recovery](persistence-and-recovery.md)
4. [Calculator MCP integration](mcp-integration.md)
5. [Security boundaries and limitations](security-boundaries.md)
6. [Learner assessment](learner-assessment.md)

The machine-readable contract is
[`docs/workflow-contract.schema.json`](../workflow-contract.schema.json).
The Calculator API and Lesson 14 MCP server are compatibility boundaries.

## Run locally

Install the existing project and development dependencies as described in the
repository README. The MCP SDK remains pinned to `mcp==2.4.1`. Run a demo with
an explicit database path:

```bash
workflow-engine-demo pipeline --database ./workflow-demo.sqlite
workflow-engine-demo regression --database ./workflow-demo.sqlite
workflow-engine-demo failure-recovery --database ./workflow-demo.sqlite
```

Use a new temporary database for an independent clean run. Reusing a workflow
ID with the same definition resumes or returns its existing result; reusing an
ID with a different definition is rejected.

## Conceptual model

- **Workflow:** versioned objective, scope, tool allowlist, evidence
  declarations, tasks, steps, handoffs, and failure policy.
- **Task:** a role-labelled group of step IDs. A role is descriptive data, not
  a Copilot agent or executable selector.
- **Step:** one action from the fixed Calculator tool allowlist, dependencies,
  retry/timeout policy, and an expected structured result.
- **Handoff:** an objective and typed JSON context between tasks. A
  deterministic test-only role adapter exercises this contract; it does not
  invoke a model or external agent.
- **Evidence:** bounded JSON metadata, treated as data rather than instruction
  or authorization.

The planner does not ask a model to create a plan. It validates the graph and
uses declaration order as the tie-breaker between ready steps.

The lesson and practical challenge remain **PENDING** until the learner
completes and reviews them. gh-aw is unavailable/unverified in this checkout;
see the separate gh-aw research note for its documented status.
