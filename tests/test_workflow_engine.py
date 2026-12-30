import asyncio

import pytest

from workflow_engine import (
    Action,
    PlanningError,
    RetryableError,
    SimulatedApprovalProvider,
    Step,
    SuccessCriteria,
    StepState,
    Task,
    Workflow,
    WorkflowEngine,
    WorkflowState,
)
from workflow_engine.mcp import MCPToolError
from workflow_engine.store import RUN_LEASE_SECONDS, SQLiteStore, StoreError


def workflow(
    action=None,
    *,
    attempts=1,
    backoff=0.0,
    timeout=10.0,
    approval_scope=None,
    expected_result=5,
):
    step = Step(
        "step", "task",
        action or Action("calculator_add", {"first": 2, "second": 3}),
        max_attempts=attempts,
        backoff_seconds=backoff,
        timeout_seconds=timeout,
        approval_scope=approval_scope,
        success_criteria=SuccessCriteria("add", expected_result),
    )
    return Workflow(
        "engine-flow",
        (step,),
        (
            Task(
                "task", "one calculation", ("step",),
                role="calculator_operator",
                acceptance_criteria=("The expected result is produced.",),
            ),
        ),
        objective="Test a single Calculator operation.",
        scope="Local Calculator add tool only.",
        allowed_tools=("calculator_add",),
        evidence_requirements=(
            "workflow_transitions", "step_transitions", "tool_attempts",
            "tool_invocations", "step_outputs", "failure_records",
        ),
    )


async def calculator_runner(name, arguments):
    operations = {
        "calculator_add": ("add", lambda a, b: a + b),
        "calculator_subtract": ("subtract", lambda a, b: a - b),
        "calculator_multiply": ("multiply", lambda a, b: a * b),
        "calculator_divide": ("divide", lambda a, b: a / b),
    }
    operation, function = operations[name]
    keys = list(arguments)
    return {
        "operation": operation,
        "result": function(arguments[keys[0]], arguments[keys[1]]),
    }


def test_engine_runs_fixed_tool_and_completed_workflow_is_not_reinvoked(tmp_path):
    calls = []

    async def runner(name, arguments):
        calls.append((name, arguments))
        return await calculator_runner(name, arguments)

    store = SQLiteStore(tmp_path / "run.sqlite")
    engine = WorkflowEngine(store, tool_runner=runner, clock=lambda: 10.0)
    first = asyncio.run(engine.run(workflow(), correlation_id="trace-1"))
    second = asyncio.run(engine.run(workflow(), correlation_id="trace-2"))

    assert first.state == WorkflowState.SUCCEEDED
    assert first.outputs["step"]["result"] == 5
    assert first.correlation_id == "trace-1"
    assert second.state == WorkflowState.SUCCEEDED
    assert len(calls) == 1
    assert first.metrics["attempts_total"] == 1
    store.close()


def test_engine_resolves_references_when_step_ids_contain_dots(tmp_path):
    flow = Workflow(
        "dotted-steps",
        (
            Step(
                "phase.one",
                "task",
                Action("calculator_add", {"first": 2, "second": 3}),
                success_criteria=SuccessCriteria("add", 5),
            ),
            Step(
                "phase.two",
                "task",
                Action(
                    "calculator_add",
                    {"first": {"$ref": "phase.one.result"}, "second": 1},
                ),
                depends_on=("phase.one",),
                success_criteria=SuccessCriteria("add", 6),
            ),
        ),
        (
            Task(
                "task", "dotted reference", ("phase.one", "phase.two"),
                acceptance_criteria=("Both sums match.",),
            ),
        ),
        objective="Verify references preserve dotted step IDs.",
        scope="Two local Calculator additions.",
        allowed_tools=("calculator_add",),
        evidence_requirements=("step_outputs",),
    )
    store = SQLiteStore(tmp_path / "dotted-steps.sqlite")
    result = asyncio.run(
        WorkflowEngine(store, tool_runner=calculator_runner).run(flow)
    )
    assert result.state == WorkflowState.SUCCEEDED
    assert result.outputs["phase.two"]["result"] == 6
    store.close()


def test_engine_bounds_retries_and_injects_backoff(tmp_path):
    calls = 0
    delays = []

    async def runner(name, arguments):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RetryableError("fixture")
        return {"operation": "add", "result": 5}

    async def sleep(delay):
        delays.append(delay)

    store = SQLiteStore(tmp_path / "retry.sqlite")
    result = asyncio.run(
        WorkflowEngine(
            store,
            tool_runner=runner,
            clock=lambda: 50.0,
            sleep=sleep,
        ).run(workflow(attempts=2, backoff=0.25))
    )
    assert result.state == WorkflowState.SUCCEEDED
    assert calls == 2
    assert delays == [0.25]
    attempts = store.attempts("engine-flow", "step")
    assert [item["outcome"] for item in attempts] == [
        "retryable_failure", "succeeded"
    ]
    assert len({item["idempotency_key"] for item in attempts}) == 1
    assert result.metrics["tool_invocation_count"] == 2
    assert result.metrics["retries_total"] == 1
    assert result.metrics["retry_rate"] == 0.5
    assert result.metrics["tool_calls_by_identifier"] == {"calculator_add": 2}
    store.close()


def test_engine_retries_injected_timeout_then_fails_without_broad_retry(tmp_path):
    calls = 0
    waits = 0

    async def runner(name, arguments):
        nonlocal calls
        calls += 1
        return {"operation": "add", "result": 5}

    async def timed_wait(awaitable, timeout):
        nonlocal waits
        waits += 1
        if waits == 1:
            awaitable.close()
            raise TimeoutError()
        return await awaitable

    store = SQLiteStore(tmp_path / "timeout.sqlite")
    result = asyncio.run(
        WorkflowEngine(
            store,
            tool_runner=runner,
            clock=lambda: 2.0,
            wait_for=timed_wait,
        ).run(workflow(attempts=2))
    )
    assert result.state == WorkflowState.SUCCEEDED
    assert calls == 1
    assert [row["outcome"] for row in store.attempts("engine-flow", "step")] == [
        "retryable_failure", "succeeded"
    ]
    store.close()


def test_engine_permanent_error_and_invalid_tool_result_fail_closed(tmp_path):
    async def permanent(name, arguments):
        raise ValueError("do not store arbitrary details")

    store = SQLiteStore(tmp_path / "permanent.sqlite")
    result = asyncio.run(
        WorkflowEngine(store, tool_runner=permanent, clock=lambda: 1.0).run(
            workflow(attempts=5)
        )
    )
    assert result.state == WorkflowState.FAILED
    assert len(store.attempts("engine-flow", "step")) == 1
    assert store.attempts("engine-flow", "step")[0]["error"] == "tool_failure"
    store.close()


def test_oversized_expected_result_records_failure_and_terminates_workflow(tmp_path):
    async def runner(name, arguments):
        return {"operation": "add", "result": 999}

    store = SQLiteStore(tmp_path / "oversized-expected.sqlite")
    result = asyncio.run(
        WorkflowEngine(store, tool_runner=runner, clock=lambda: 1.0).run(
            workflow(expected_result=10**1000)
        )
    )

    assert result.state == WorkflowState.FAILED
    assert [failure.code for failure in result.failures] == [
        "expected_output_mismatch"
    ]
    assert store.step("engine-flow", "step")["state"] == StepState.FAILED.value
    assert store.attempts("engine-flow", "step")[0]["outcome"] == "failure"
    assert store.tool_invocations("engine-flow")[0].outcome == "succeeded"
    store.close()

    async def forged(name, arguments):
        return {"operation": "subtract", "result": 5}

    store = SQLiteStore(tmp_path / "forged.sqlite")
    result = asyncio.run(
        WorkflowEngine(store, tool_runner=forged, clock=lambda: 1.0).run(workflow())
    )
    assert result.state == WorkflowState.FAILED
    store.close()


def test_well_formed_wrong_numeric_result_is_failure_evidence_not_success(tmp_path):
    async def wrong_but_well_formed(name, arguments):
        return {"operation": "add", "result": 999}

    store = SQLiteStore(tmp_path / "wrong-result.sqlite")
    result = asyncio.run(
        WorkflowEngine(
            store,
            tool_runner=wrong_but_well_formed,
            clock=lambda: 10.0,
            duration_clock=iter((2.0, 2.5)).__next__,
        ).run(workflow())
    )

    assert result.state == WorkflowState.FAILED
    assert "step" not in result.outputs
    assert result.failures[0].code == "expected_output_mismatch"
    assert result.failures[0].details == {
        "expected": {
            "expected_operation": "add",
            "expected_result": 5,
            "absolute_tolerance": 0.0,
        },
        "actual": {"operation": "add", "result": 999},
    }
    assert result.invocations[0].tool_id == "calculator_add"
    assert result.invocations[0].duration_seconds == 0.5
    assert result.metrics["tool_invocation_count"] == 1
    assert result.metrics["failure_rate"] == 1.0
    assert store.step("engine-flow", "step")["state"] == "FAILED"
    store.close()


def test_engine_rejects_arbitrary_command_and_malformed_argument_shapes(tmp_path):
    arbitrary = workflow(Action("python_exec", {"command": "print(1)"}))
    store = SQLiteStore(tmp_path / "deny.sqlite")
    with pytest.raises(PlanningError, match="allowlist"):
        asyncio.run(WorkflowEngine(store).run(arbitrary))
    assert store.connection.execute("SELECT COUNT(*) FROM workflows").fetchone()[0] == 0
    store.close()

    with pytest.raises(MCPToolError):
        from workflow_engine.mcp import validate_tool_call

        validate_tool_call("calculator_add", {"first": True, "second": 1})

    invalid = workflow(Action("calculator_add", {"first": True, "second": 1}))
    store = SQLiteStore(tmp_path / "invalid-input.sqlite")
    with pytest.raises(MCPToolError):
        asyncio.run(WorkflowEngine(store).run(invalid))
    assert store.connection.execute("SELECT COUNT(*) FROM workflows").fetchone()[0] == 0
    store.close()


def test_engine_approval_gate_requires_bound_receipt_and_resumes(tmp_path):
    calls = []

    async def runner(name, arguments):
        calls.append(name)
        return {"operation": "add", "result": 5}

    flow = workflow(approval_scope="arithmetic-only")
    path = tmp_path / "approval.sqlite"
    first_store = SQLiteStore(path)
    pending = asyncio.run(
        WorkflowEngine(first_store, tool_runner=runner, clock=lambda: 1.0).run(flow)
    )
    assert pending.state == WorkflowState.WAITING_APPROVAL
    assert first_store.step(flow.id, "step")["state"] == "WAITING_APPROVAL"
    assert calls == []
    first_store.close()

    second_store = SQLiteStore(path)
    result = asyncio.run(
        WorkflowEngine(
            second_store,
            tool_runner=runner,
            approval_provider=SimulatedApprovalProvider("approved"),
            clock=lambda: 2.0,
        ).run(flow)
    )
    assert result.state == WorkflowState.SUCCEEDED
    assert len(calls) == 1
    assert second_store.approval(flow.id, "step")["simulated"] is True
    second_store.close()


def test_engine_rejected_approval_never_dispatches_action(tmp_path):
    calls = []

    async def runner(name, arguments):
        calls.append(name)
        return {"operation": "add", "result": 5}

    store = SQLiteStore(tmp_path / "rejected.sqlite")
    result = asyncio.run(
        WorkflowEngine(
            store,
            tool_runner=runner,
            approval_provider=SimulatedApprovalProvider("rejected"),
            clock=lambda: 3.0,
        ).run(workflow(approval_scope="arithmetic-only"))
    )
    assert result.state == WorkflowState.FAILED
    assert store.step("engine-flow", "step")["state"] == "FAILED"
    assert calls == []
    store.close()


def test_recovered_approval_step_waits_for_provider_instead_of_dispatching(tmp_path):
    import hashlib

    flow = workflow(approval_scope="arithmetic-only")
    path = tmp_path / "recovered-approval.sqlite"
    store = SQLiteStore(path)
    digest = hashlib.sha256(flow.to_json().encode()).hexdigest()
    store.create_or_recover(flow, digest, "corr", 1.0)
    store.set_workflow_state(flow.id, WorkflowState.RUNNING, 2.0)
    assert store.claim_step(flow.id, "step", 3.0)
    store.close()

    recovered = SQLiteStore(path)
    calls = []

    async def runner(name, arguments):
        calls.append(name)
        return {"operation": "add", "result": 5}

    result = asyncio.run(
        WorkflowEngine(
            recovered,
            tool_runner=runner,
            clock=lambda: 3.0 + RUN_LEASE_SECONDS + 1,
        ).run(flow)
    )
    assert result.state == WorkflowState.WAITING_APPROVAL
    assert recovered.step(flow.id, "step")["state"] == "WAITING_APPROVAL"
    assert calls == []
    recovered.close()


def test_engine_rejects_changed_workflow_id_and_safely_recovers_saved_output(tmp_path):
    path = tmp_path / "resume.sqlite"
    flow = workflow()
    store = SQLiteStore(path)
    definition = flow.to_json()
    import hashlib

    digest = hashlib.sha256(definition.encode()).hexdigest()
    store.create_or_recover(flow, digest, "corr", 1.0)
    store.set_workflow_state(flow.id, WorkflowState.RUNNING, 2.0)
    assert store.claim_step(flow.id, "step", 3.0)
    store.save_output(flow.id, "step", {"operation": "add", "result": 5}, 4.0)
    store.close()

    reopened = SQLiteStore(path)
    calls = []

    async def never(name, arguments):
        calls.append(name)
        return {"operation": "add", "result": 0}

    result = asyncio.run(
        WorkflowEngine(reopened, tool_runner=never, clock=lambda: 3.0 + RUN_LEASE_SECONDS + 1).run(flow)
    )
    assert result.state == WorkflowState.SUCCEEDED
    assert result.outputs["step"]["result"] == 5
    assert calls == []
    reopened.close()


def test_engine_replays_missing_output_after_attempt_commit_with_same_key(tmp_path):
    path = tmp_path / "attempt-without-output.sqlite"
    flow = workflow(attempts=1)
    store = SQLiteStore(path)
    import hashlib

    definition_digest = hashlib.sha256(flow.to_json().encode()).hexdigest()
    store.create_or_recover(flow, definition_digest, "corr", 1.0)
    store.set_workflow_state(flow.id, WorkflowState.RUNNING, 2.0)
    assert store.claim_step(flow.id, "step", 3.0)
    key = hashlib.sha256(
        f"{flow.id}:{definition_digest}:step".encode()
    ).hexdigest()
    invocation_id = store.begin_attempt(
        flow.id, "step", 1, "calculator_add", key, 4.0
    )
    store.finish_attempt(
        flow.id, "step", 1, "succeeded", 5.0, invocation_id=invocation_id,
        duration_seconds=0.25,
    )
    store.close()

    recovered = SQLiteStore(path)
    calls = []

    async def replay(name, arguments):
        calls.append(name)
        return {"operation": "add", "result": 5}

    result = asyncio.run(
        WorkflowEngine(
            recovered,
            tool_runner=replay,
            clock=lambda: 3.0 + RUN_LEASE_SECONDS + 1,
        ).run(flow)
    )
    assert result.state == WorkflowState.SUCCEEDED
    assert calls == ["calculator_add"]
    assert any(
        event["kind"] == "attempt_replayed_for_missing_output"
        for event in result.timeline
    )
    recovered.close()


def test_engine_cancellation_persists_terminal_state(tmp_path):
    started = asyncio.Event()

    async def waiting_runner(name, arguments):
        started.set()
        await asyncio.Event().wait()

    store = SQLiteStore(tmp_path / "cancel.sqlite")
    engine = WorkflowEngine(store, tool_runner=waiting_runner, clock=lambda: 1.0)

    async def cancel_run():
        task = asyncio.create_task(engine.run(workflow()))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_run())
    assert store.workflow("engine-flow")["state"] == "CANCELLED"
    assert store.step("engine-flow", "step")["state"] == "CANCELLED"
    store.close()
