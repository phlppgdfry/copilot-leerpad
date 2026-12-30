import asyncio

from workflow_engine.engine import RetryableError, WorkflowEngine
from workflow_engine.examples import (
    calculator_pipeline,
    failure_recovery_demo,
    regression_analysis,
)
from workflow_engine.store import SQLiteStore


async def fake_calculator(name, arguments):
    functions = {
        "calculator_add": (("first", "second"), "add", lambda a, b: a + b),
        "calculator_subtract": (("first", "second"), "subtract", lambda a, b: a - b),
        "calculator_multiply": (("first", "second"), "multiply", lambda a, b: a * b),
        "calculator_divide": (("first", "second"), "divide", lambda a, b: a / b),
        "calculator_power": (("base", "exponent"), "power", lambda base, exponent: base ** exponent),
        "calculator_percentage": (
            ("value", "total"), "percentage", lambda value, total: value / total * 100
        ),
        "calculator_classify_number": (
            ("value",),
            "classify_number",
            lambda value: "positive" if value > 0 else "negative" if value < 0 else "zero",
        ),
    }
    argument_names, operation, function = functions[name]
    return {
        "operation": operation,
        "result": function(*(arguments[key] for key in argument_names)),
    }


def test_pipeline_and_regression_examples_are_bounded_and_repeatable(tmp_path):
    for definition, expected in (
        (calculator_pipeline(), 20),
        (regression_analysis(), 7),
    ):
        store = SQLiteStore(tmp_path / f"{definition.id}.sqlite")
        result = asyncio.run(
            WorkflowEngine(
                store, tool_runner=fake_calculator, clock=lambda: 100.0
            ).run(definition)
        )
        assert result.state.value == "SUCCEEDED"
        if definition.id.startswith("calculator"):
            assert result.outputs["scale"]["result"] == expected
        else:
            assert len(result.outputs) == expected
            assert result.metrics["tool_invocation_count"] == expected
        assert result.timeline
        assert result.metrics["steps_total"] == len(definition.steps)
        store.close()


def test_transient_failure_example_records_retry_and_recovery(tmp_path):
    definition = failure_recovery_demo()
    store = SQLiteStore(tmp_path / "failure.sqlite")
    calls = 0

    async def flaky(name, arguments):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RetryableError("transient fixture")
        return await fake_calculator(name, arguments)

    result = asyncio.run(
        WorkflowEngine(store, tool_runner=flaky, clock=lambda: 200.0).run(definition)
    )
    assert result.state.value == "SUCCEEDED"
    assert result.outputs["retry_add"]["result"] == 42
    assert [row["outcome"] for row in store.attempts(definition.id, "retry_add")] == [
        "retryable_failure",
        "succeeded",
    ]
    store.close()


def test_regression_suite_collects_discrepancies_while_running_other_cases(tmp_path):
    definition = regression_analysis()
    store = SQLiteStore(tmp_path / "regression-discrepancy.sqlite")
    calls = []

    async def one_incorrect_case(name, arguments):
        calls.append(name)
        result = await fake_calculator(name, arguments)
        if name == "calculator_subtract":
            return {"operation": "subtract", "result": 999}
        return result

    result = asyncio.run(
        WorkflowEngine(
            store, tool_runner=one_incorrect_case, clock=lambda: 300.0
        ).run(definition)
    )

    assert result.state.value == "FAILED"
    assert len(calls) == len(definition.steps) == 7
    assert len(result.failures) == 1
    assert result.failures[0].step_id == "case_subtract"
    assert result.failures[0].code == "expected_output_mismatch"
    assert len(result.outputs) == 6
    assert result.metrics["tool_invocation_count"] == 7
    store.close()
