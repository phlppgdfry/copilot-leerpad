"""Three bounded local workflows for the Lesson 15 guide."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

from .engine import RetryableError, WorkflowEngine
from .mcp import call_calculator_tool
from .store import SQLiteStore
from .contracts import Action, Step, SuccessCriteria, Task, Workflow


def calculator_pipeline() -> Workflow:
    task = Task(
        "pipeline",
        "Add, then scale the result",
        ("sum", "scale"),
        role="calculator_operator",
        acceptance_criteria=("The scale step equals 20.",),
    )
    return Workflow(
        id="calculator-pipeline-v1",
        tasks=(task,),
        steps=(
            Step(
                "sum",
                "pipeline",
                Action("calculator_add", {"first": 2, "second": 3}),
                success_criteria=SuccessCriteria("add", 5),
            ),
            Step(
                "scale",
                "pipeline",
                Action(
                    "calculator_multiply",
                    {"first": {"$ref": "sum.result"}, "second": 4},
                ),
                depends_on=("sum",),
                success_criteria=SuccessCriteria("multiply", 20),
            ),
        ),
        objective="Demonstrate a validated calculator pipeline.",
        scope="Two local side-effect-free Calculator operations.",
        allowed_tools=("calculator_add", "calculator_multiply"),
        evidence_requirements=(
            "workflow_transitions", "step_transitions", "tool_attempts",
            "tool_invocations", "step_outputs", "failure_records",
        ),
    )


def regression_analysis() -> Workflow:
    """Run a bounded fixed-case Calculator regression suite."""
    cases = (
        ("case_add", "calculator_add", {"first": -2, "second": 5}, "add", 3),
        ("case_subtract", "calculator_subtract", {"first": 8, "second": 3}, "subtract", 5),
        ("case_multiply", "calculator_multiply", {"first": -2, "second": 4}, "multiply", -8),
        ("case_divide", "calculator_divide", {"first": 9, "second": 3}, "divide", 3.0),
        ("case_power", "calculator_power", {"base": 2, "exponent": 3}, "power", 8),
        (
            "case_percentage", "calculator_percentage",
            {"value": 25, "total": 200}, "percentage", 12.5,
        ),
        (
            "case_classify", "calculator_classify_number",
            {"value": -4}, "classify_number", "negative",
        ),
    )
    step_ids = tuple(case[0] for case in cases)
    task = Task(
        "regression",
        "Run fixed Calculator regression cases",
        step_ids,
        role="calculator_test_runner",
        acceptance_criteria=(
            "Run every declared operation case.",
            "Report each expected-output discrepancy as a failure.",
        ),
    )
    return Workflow(
        id="regression-analysis-v1",
        tasks=(task,),
        steps=tuple(
            Step(
                case_id,
                "regression",
                Action(tool_name, arguments),
                success_criteria=SuccessCriteria(operation, expected),
            )
            for case_id, tool_name, arguments, operation, expected in cases
        ),
        objective="Run a bounded regression suite across fixed Calculator cases.",
        scope="Seven local Calculator MCP operations with static test inputs.",
        allowed_tools=(
            "calculator_add", "calculator_subtract", "calculator_multiply",
            "calculator_divide", "calculator_power", "calculator_percentage",
            "calculator_classify_number",
        ),
        evidence_requirements=(
            "workflow_transitions", "step_transitions", "tool_attempts",
            "tool_invocations", "step_outputs", "failure_records",
        ),
        failure_policy="continue_independent",
    )


def failure_recovery_demo() -> Workflow:
    task = Task(
        "retry",
        "Retry one classified transient failure",
        ("retry_add",),
        role="calculator_operator",
        acceptance_criteria=("The retried addition returns 42.",),
    )
    return Workflow(
        id="failure-recovery-v1",
        tasks=(task,),
        steps=(
            Step(
                "retry_add",
                "retry",
                Action("calculator_add", {"first": 20, "second": 22}),
                max_attempts=2,
                backoff_seconds=0.01,
                success_criteria=SuccessCriteria("add", 42),
            ),
        ),
        objective="Demonstrate a bounded transient failure and retry.",
        scope="One local, side-effect-free Calculator addition.",
        allowed_tools=("calculator_add",),
        evidence_requirements=(
            "workflow_transitions", "step_transitions", "tool_attempts",
            "tool_invocations", "step_outputs", "failure_records",
        ),
    )


async def run_example(name: str, database_path: str | Path) -> Any:
    """Run a named demo using only the supplied SQLite path."""
    factories = {
        "pipeline": calculator_pipeline,
        "regression": regression_analysis,
        "failure-recovery": failure_recovery_demo,
    }
    if name not in factories:
        raise ValueError(f"unknown example: {name}")
    store = SQLiteStore(database_path)
    try:
        if name == "failure-recovery":
            first_call = True

            async def flaky_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
                nonlocal first_call
                if first_call:
                    first_call = False
                    raise RetryableError("fixture transient failure")
                return await call_calculator_tool(name, arguments)

            engine = WorkflowEngine(store, tool_runner=flaky_tool)
        else:
            engine = WorkflowEngine(store)
        return await engine.run(factories[name]())
    finally:
        store.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "example", choices=("pipeline", "regression", "failure-recovery")
    )
    parser.add_argument(
        "--database", required=True,
        help="explicit path for the local SQLite workflow database",
    )
    arguments = parser.parse_args(argv)
    result = asyncio.run(run_example(arguments.example, arguments.database))
    print(
        f"{result.workflow_id}: {result.state.value}; "
        f"steps={result.metrics['steps_total']}, "
        f"attempts={result.metrics['attempts_total']}, "
        f"tool_invocations={result.metrics['tool_invocation_count']}, "
        f"discrepancies={len(result.failures)}"
    )
    for failure in result.failures:
        print(f"failure {failure.step_id}: {failure.code}")
    return 0 if result.state.value == "SUCCEEDED" else 1
