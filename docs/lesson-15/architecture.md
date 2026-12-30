# Architecture and Workflow Contracts

## Separation of responsibilities

`workflow_engine/contracts.py` defines version 3 of the JSON-only contracts.
The runtime rejects unknown fields, malformed identifiers, oversized or
over-deep documents, duplicate JSON keys, and non-finite numbers. There is no
pickle, Python-object serialization, module reference, or workflow-selected
command. A step reference has exactly this form:
`{"$ref": "step_id.result"}`. The planner requires the referenced step to be a
direct dependency. An object containing `$ref` plus any other property is
invalid in both runtime validation and the JSON Schema.

`workflow_engine/planner.py` checks unique IDs, task-to-step membership,
dependencies, references, handoff endpoints, tool scope, expected operation,
and cycles. A deterministic topological sort preserves declaration order as
the tie-breaker.

`workflow_engine/engine.py` dispatches only names present in
`workflow_engine/mcp.py`. A workflow cannot add a tool or command. An action
outside the fixed allowlist is rejected before a run is stored.

## Versioned JSON contract

A step requires an explicit structured-result success criterion. The workflow
also declares its objective, scope, allowed Calculator tools, evidence
requirements, and failure policy. Each task includes a descriptive role and
acceptance criteria. Each handoff records its objective, inputs,
outputs/evidence, allowed capabilities, acceptance criteria, blockers, and an
approval status. The schema constrains arithmetic results to numbers and
classifier results to the fixed categories accepted by the runtime.

These task and handoff fields describe data boundaries only. A role such as
`reviewer` does not execute an agent, and a handoff status of `APPROVED` is not
a provider-verified approval receipt.
Tests use a deterministic role adapter fixture to construct handoffs; the
runtime does not call role adapters.
`evidence_requirements` is validated contract metadata, not a completion gate:
the engine records its standard evidence channels without checking the listed
categories against each run's observed records.

```python
from workflow_engine import Action, Step, SuccessCriteria, Task, Workflow

workflow = Workflow(
    id="small-example",
    objective="Add two values and record the expected result.",
    scope="One local Calculator addition.",
    allowed_tools=("calculator_add",),
    evidence_requirements=("step_outputs", "failure_records"),
    tasks=(
        Task(
            "math",
            "Add two values",
            ("sum",),
            role="calculator_operator",
            acceptance_criteria=("The result is 5.",),
        ),
    ),
    steps=(
        Step(
            "sum",
            "math",
            Action("calculator_add", {"first": 2, "second": 3}),
            success_criteria=SuccessCriteria("add", 5),
        ),
    ),
)
```

`Workflow.to_json()` emits canonical JSON; `Workflow.from_json()` performs
runtime validation. The JSON Schema describes the same public contract. The
runtime additionally enforces semantic rules such as DAG membership and
Calculator argument validation.

## Version and compatibility policy

The runtime accepts only `contract_version: 3`; the SQLite schema has its own
version. Unknown versions are rejected rather than guessed. An empty schema
version 1 database can be migrated to add invocation evidence. A populated
version 1 database is refused because its workflows do not have expected
result criteria, which cannot safely be inferred. Recreate or explicitly
export that data rather than silently treating it as verified.

`calculator.py` and `calculator_mcp.py` remain unchanged compatibility
boundaries. Native Copilot subagent delegation is not part of this local
Python runtime.
