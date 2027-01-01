import asyncio
import time

import pytest

from workflow_engine import (
    AgentIdentity,
    AgentRole,
    AgentTask,
    ApprovalState,
    BoundedParallelScheduler,
    CapabilityPolicy,
    ConflictDetector,
    ConflictKind,
    ExecutionStatus,
    ConflictResolver,
    HandoffEnvelope,
    HandoffValidator,
    OrchestrationError,
    RetryPolicy,
    build_ready_batches,
    calculator_mcp_improvement_pipeline,
    compare_sequential_parallel,
    deterministic_simulation_assignments,
    run_calculator_mcp_improvement_pipeline,
    validate_task_dependencies,
)
from workflow_engine.engine import RetryableError
from workflow_engine.store import SQLiteStore


def task(
    task_id,
    *,
    role=AgentRole.RESEARCHER,
    dependencies=(),
    objective=None,
    capabilities=("read_repository",),
    expected_outputs=None,
    evidence_requirements=(),
):
    if objective is None:
        objective = f"Investigate Calculator MCP regression tests: {task_id}"
    return AgentTask(
        id=task_id,
        objective=objective,
        role=role,
        allowed_capabilities=capabilities,
        dependencies=dependencies,
        required_inputs={"source": "tests/test_mcp_server.py"},
        expected_outputs=expected_outputs or {},
        acceptance_criteria=("A concrete evidence report is returned.",),
        evidence_requirements=evidence_requirements,
        approval_state=ApprovalState.APPROVED,
    )


def run_deterministic_scheduler(
    tasks, runner, *, max_concurrency=4, **options
):
    assignments = options.pop("agent_assignments", None)
    if assignments is None:
        assignments = deterministic_simulation_assignments(tasks)
    return asyncio.run(
        BoundedParallelScheduler(max_concurrency=max_concurrency).run(
            tasks, runner, agent_assignments=assignments, **options
        )
    )


def test_dependency_validation_rejects_cycles_and_missing_dependencies():
    cycle_a = task("a", dependencies=("b",))
    cycle_b = task("b", dependencies=("a",))

    with pytest.raises(OrchestrationError, match="cycle"):
        validate_task_dependencies((cycle_a, cycle_b))

    missing = task("missing", dependencies=("not-present",))
    with pytest.raises(OrchestrationError, match="missing task"):
        validate_task_dependencies((missing,))


def test_ready_batches_are_dependency_aware():
    root = task("research-a")
    parallel = task("research-b")
    developer = task(
        "implement",
        role=AgentRole.DEVELOPER,
        dependencies=("research-a", "research-b"),
        capabilities=("read_repository", "write_repository"),
    )

    assert build_ready_batches((root, developer, parallel)) == (
        ("research-a", "research-b"),
        ("implement",),
    )


def test_parallel_scheduler_runs_independent_tasks_with_overlap():
    first = task("research-a")
    second = task("research-b")
    active = 0
    peak = 0

    async def runner(current_task, context):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.03)
        active -= 1
        return {"task": current_task.id}

    result = run_deterministic_scheduler(
        (first, second), runner, max_concurrency=2
    )

    assert peak == 2
    assert [item.status for item in result.executions] == [
        ExecutionStatus.SUCCEEDED,
        ExecutionStatus.SUCCEEDED,
    ]
    assert result.elapsed_seconds < 0.1


def test_parallel_scheduler_respects_max_concurrency():
    items = tuple(task(f"research-{index}") for index in range(5))
    active = 0
    peak = 0

    async def runner(current_task, context):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return {"task": current_task.id}

    result = run_deterministic_scheduler(items, runner, max_concurrency=2)

    assert peak == 2
    assert all(item.status == ExecutionStatus.SUCCEEDED for item in result.executions)


def test_parallel_scheduler_timeout_and_dependency_blocking():
    timed = AgentTask(
        id="timeout",
        objective="Timeout fixture",
        role=AgentRole.RESEARCHER,
        allowed_capabilities=("read_repository",),
        acceptance_criteria=("Result is returned.",),
        timeout_seconds=0.01,
        approval_state=ApprovalState.APPROVED,
    )
    dependent = task("dependent", dependencies=("timeout",))

    async def runner(current_task, context):
        await asyncio.sleep(0.05)
        return {"task": current_task.id}

    result = run_deterministic_scheduler((timed, dependent), runner)

    by_id = {item.task_id: item.status for item in result.executions}
    assert by_id["timeout"] == ExecutionStatus.FAILED
    assert by_id["dependent"] == ExecutionStatus.BLOCKED


def test_capability_policy_rejects_role_and_permission_escalation():
    researcher = AgentIdentity(
        "researcher-1",
        AgentRole.RESEARCHER,
        ("read_repository",),
    )
    developer_task = task(
        "implement",
        role=AgentRole.DEVELOPER,
        capabilities=("read_repository", "write_repository"),
    )

    with pytest.raises(OrchestrationError, match="role"):
        CapabilityPolicy.validate_assignment(researcher, developer_task)

    with pytest.raises(OrchestrationError, match="cannot access"):
        CapabilityPolicy.validate_tool(researcher, "write_repository")


def test_handoff_requires_complete_evidence_and_matching_destination():
    researcher = AgentIdentity("researcher-1", AgentRole.RESEARCHER, ("read_repository",))
    developer = AgentIdentity(
        "developer-1",
        AgentRole.DEVELOPER,
        ("read_repository", "write_repository"),
    )
    implement = task(
        "implement",
        role=AgentRole.DEVELOPER,
        capabilities=("read_repository", "write_repository"),
        dependencies=("research",),
        objective="Implement approved MCP regression improvements",
    )
    research = task("research")
    handoff = HandoffEnvelope(
        source_agent="researcher-1",
        destination_agent="developer-1",
        task_id="implement",
        source_task_id="research",
        objective=implement.objective,
        scope="tests/test_mcp_server.py",
        context={"finding": "missing invalid-tool test"},
        evidence_references=("evidence",),
        decisions=("add a focused invalid-output test",),
        remaining_risks=("SDK behavior may differ by Python patch release",),
        approval_state=ApprovalState.APPROVED,
        acceptance_criteria=implement.acceptance_criteria,
    )

    HandoffValidator.validate(
        handoff,
        {"researcher-1": researcher, "developer-1": developer},
        {"research": research, "implement": implement},
    )

    incomplete = HandoffEnvelope(
        source_agent="researcher-1",
        destination_agent="developer-1",
        task_id="implement",
        source_task_id="research",
        objective="Incomplete handoff",
        scope="tests/test_mcp_server.py",
        evidence_references=("tests/test_mcp_server.py:1",),
        acceptance_criteria=("Evidence is present.",),
        approval_state=ApprovalState.PENDING,
    )
    with pytest.raises(OrchestrationError, match="approved status"):
        HandoffValidator.validate(
            incomplete,
            {"researcher-1": researcher, "developer-1": developer},
            {"research": research, "implement": implement},
        )


def test_conflict_detection_finds_shared_file_and_duplicate_objective():
    first = AgentTask(
        id="first",
        objective="Improve one MCP test",
        role=AgentRole.DEVELOPER,
        allowed_capabilities=("read_repository", "write_repository"),
        required_inputs={"owned_files": ["calculator_mcp.py"]},
        expected_outputs={"change": "test"},
        acceptance_criteria=("Test passes.",),
        approval_state=ApprovalState.APPROVED,
    )
    second = AgentTask(
        id="second",
        objective="Improve one MCP test",
        role=AgentRole.DEVELOPER,
        allowed_capabilities=("read_repository", "write_repository"),
        required_inputs={"owned_files": ["calculator_mcp.py"]},
        expected_outputs={"change": "test"},
        acceptance_criteria=("Test passes.",),
        approval_state=ApprovalState.APPROVED,
    )

    conflicts = (
        ConflictDetector.detect_resource_conflicts((first, second))
        + ConflictDetector.detect_duplicate((first, second))
    )

    assert any(item.kind == ConflictKind.SAME_FILE_EDIT for item in conflicts)
    assert any(item.kind == ConflictKind.DUPLICATE_EXECUTION for item in conflicts)


def test_duplicate_task_id_is_rejected():
    duplicate = task("same")
    with pytest.raises(OrchestrationError, match="duplicate task id"):
        validate_task_dependencies((duplicate, duplicate))


def test_scheduler_retries_classified_transient_failure():
    retrying = AgentTask(
        id="retrying",
        objective="Retry a transient fixture",
        role=AgentRole.RESEARCHER,
        allowed_capabilities=("read_repository",),
        acceptance_criteria=("Result is returned.",),
        approval_state=ApprovalState.APPROVED,
        retry_policy=RetryPolicy(
            max_attempts=2,
            backoff_seconds=0.0,
            retryable_errors=("transient_error",),
        ),
    )
    calls = 0

    async def runner(current_task, context):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RetryableError("fixture transient failure")
        return {"task": current_task.id}

    result = run_deterministic_scheduler((retrying,), runner)

    assert calls == 2
    assert result.executions[0].status == ExecutionStatus.SUCCEEDED
    assert result.executions[0].attempts == 2


def test_calculator_mcp_pipeline_is_dependency_valid_and_has_handoffs():
    agents, tasks, handoffs = calculator_mcp_improvement_pipeline()

    validate_task_dependencies(tasks)

    assert [agent.role for agent in agents] == [
        AgentRole.ORCHESTRATOR,
        AgentRole.RESEARCHER,
        AgentRole.DEVELOPER,
        AgentRole.TESTER,
        AgentRole.REVIEWER,
    ]
    assert all(
        agent.execution_mode == "DETERMINISTIC_SIMULATION"
        for agent in agents
    )
    assert len(handoffs) == 3
    HandoffValidator.validate(
        handoffs[0],
        {agent.agent_id: agent for agent in agents},
        {item.id: item for item in tasks},
    )


def test_conflict_resolution_requires_explicit_decision():
    conflict = ConflictKind.SAME_FILE_EDIT
    record = ConflictDetector.detect_resource_conflicts(())
    from workflow_engine import ConflictRecord

    unresolved = ConflictRecord(conflict, ("one", "two"), "shared file")
    resolved = ConflictResolver.resolve(unresolved, "serialize_by_task_order")

    assert resolved.unresolved is False
    assert record == ()


def test_scheduler_rejects_invalid_output_and_permanent_failure():
    invalid = task("invalid-output")
    permanent = task("permanent-failure")

    async def invalid_runner(current_task, context):
        if current_task.id == "invalid-output":
            return {"unsupported": object()}
        raise ValueError("permanent")

    invalid_result = run_deterministic_scheduler((invalid,), invalid_runner)
    permanent_result = run_deterministic_scheduler((permanent,), invalid_runner)

    assert invalid_result.executions[0].status == ExecutionStatus.FAILED
    assert permanent_result.executions[0].status == ExecutionStatus.FAILED


def test_scheduler_requires_expected_output_keys_and_evidence_labels():
    missing_output = AgentTask(
        id="missing-output",
        objective="Return the required report",
        role=AgentRole.RESEARCHER,
        allowed_capabilities=("read_repository",),
        expected_outputs={"report": "structured result"},
        acceptance_criteria=("The report is returned.",),
        approval_state=ApprovalState.APPROVED,
    )
    missing_evidence = AgentTask(
        id="missing-evidence",
        objective="Return required evidence",
        role=AgentRole.RESEARCHER,
        allowed_capabilities=("read_repository",),
        expected_outputs={"report": "structured result"},
        acceptance_criteria=("The report and evidence are returned.",),
        evidence_requirements=("test_output",),
        approval_state=ApprovalState.APPROVED,
    )

    async def runner(current_task, context):
        if current_task.id == "missing-output":
            return {}
        return {"report": "returned"}

    output_result = run_deterministic_scheduler((missing_output,), runner)
    evidence_result = run_deterministic_scheduler((missing_evidence,), runner)

    assert output_result.executions[0].status == ExecutionStatus.FAILED
    assert "missing expected keys: report" in output_result.executions[0].error
    assert evidence_result.executions[0].status == ExecutionStatus.FAILED
    assert (
        "missing required evidence labels: test_output"
        in evidence_result.executions[0].error
    )


def test_cancel_pending_cancels_not_started_downstream_tasks():
    root = task("root")
    downstream = task("downstream", dependencies=("root",))

    async def runner(current_task, context):
        raise ValueError("permanent")

    result = run_deterministic_scheduler(
        (root, downstream), runner, cancel_pending=True
    )

    by_id = {item.task_id: item.status for item in result.executions}
    assert by_id["root"] == ExecutionStatus.FAILED
    assert by_id["downstream"] == ExecutionStatus.CANCELLED


def test_external_cancellation_awaits_running_children_before_propagating():
    items = (task("cancel-a"), task("cancel-b"))
    assignments = deterministic_simulation_assignments(items)
    all_started = asyncio.Event()
    blocked = asyncio.Event()
    started = []
    cancellation_finished = []
    late_work = []

    async def runner(current_task, context):
        started.append(current_task.id)
        if len(started) == len(items):
            all_started.set()
        try:
            await blocked.wait()
        except asyncio.CancelledError:
            await asyncio.sleep(0.01)
            cancellation_finished.append(current_task.id)
            raise
        late_work.append(current_task.id)
        return {"task": current_task.id}

    async def scenario():
        scheduler_task = asyncio.create_task(
            BoundedParallelScheduler(max_concurrency=2).run(
                items,
                runner,
                agent_assignments=assignments,
            )
        )
        await asyncio.wait_for(all_started.wait(), timeout=1)
        scheduler_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await scheduler_task

    asyncio.run(scenario())

    assert set(started) == {"cancel-a", "cancel-b"}
    assert set(cancellation_finished) == {"cancel-a", "cancel-b"}
    assert late_work == []


def test_scheduler_rejects_unapproved_task_and_requires_agent_assignment():
    unapproved = AgentTask(
        id="unapproved",
        objective="Do not execute",
        role=AgentRole.RESEARCHER,
        allowed_capabilities=("read_repository",),
        acceptance_criteria=("Approved work is required.",),
        approval_state=ApprovalState.PENDING,
    )

    async def runner(current_task, context):
        return {"task": current_task.id}

    with pytest.raises(OrchestrationError, match="explicit agent assignments"):
        asyncio.run(BoundedParallelScheduler().run((unapproved,), runner))
    with pytest.raises(OrchestrationError, match="approved status"):
        run_deterministic_scheduler((unapproved,), runner)

    approved = task("assigned")
    wrong_agent = AgentIdentity(
        "developer-1",
        AgentRole.DEVELOPER,
        ("read_repository", "write_repository"),
    )
    with pytest.raises(OrchestrationError, match="cannot execute"):
        asyncio.run(
            BoundedParallelScheduler().run(
                (approved,),
                runner,
                agent_assignments={"assigned": wrong_agent},
            )
        )


def test_rejected_handoff_is_not_valid():
    agent = AgentIdentity(
        "researcher-1",
        AgentRole.RESEARCHER,
        ("read_repository",),
    )
    implement = task(
        "implement",
        role=AgentRole.DEVELOPER,
        capabilities=("read_repository", "write_repository"),
    )
    rejected = HandoffEnvelope(
        source_agent="researcher-1",
        destination_agent="developer-1",
        task_id="implement",
        source_task_id="research",
        objective="Rejected handoff",
        scope="tests",
        evidence_references=("test output",),
        acceptance_criteria=("No work begins.",),
        approval_state=ApprovalState.REJECTED,
    )
    developer = AgentIdentity(
        "developer-1",
        AgentRole.DEVELOPER,
        ("read_repository", "write_repository"),
    )

    with pytest.raises(OrchestrationError, match="approved status"):
        HandoffValidator.validate(
            rejected,
            {"researcher-1": agent, "developer-1": developer},
            {"research": task("research"), "implement": implement},
        )


def test_shared_file_conflict_blocks_execution():
    first = AgentTask(
        id="first",
        objective="Edit shared file",
        role=AgentRole.DEVELOPER,
        allowed_capabilities=("read_repository", "write_repository"),
        required_inputs={"owned_files": ["calculator.py"]},
        expected_outputs={"changed": True},
        acceptance_criteria=("Change is complete.",),
        approval_state=ApprovalState.APPROVED,
    )
    second = AgentTask(
        id="second",
        objective="Edit shared file differently",
        role=AgentRole.DEVELOPER,
        allowed_capabilities=("read_repository", "write_repository"),
        required_inputs={"owned_files": ["calculator.py"]},
        expected_outputs={"changed": True},
        acceptance_criteria=("Change is complete.",),
        approval_state=ApprovalState.APPROVED,
    )
    calls = 0

    async def runner(current_task, context):
        nonlocal calls
        calls += 1
        return {"task": current_task.id}

    result = run_deterministic_scheduler((first, second), runner)

    assert calls == 0
    assert all(
        item.status == ExecutionStatus.BLOCKED
        for item in result.executions
    )
    assert any(
        conflict.kind == ConflictKind.SAME_FILE_EDIT
        for conflict in result.conflicts
    )


def test_failure_propagates_to_transitive_dependents():
    root = task("root")
    middle = task("middle", dependencies=("root",))
    final = task("final", dependencies=("middle",))

    async def runner(current_task, context):
        raise ValueError("permanent")

    result = run_deterministic_scheduler((root, middle, final), runner)

    assert {item.task_id: item.status for item in result.executions} == {
        "root": ExecutionStatus.FAILED,
        "middle": ExecutionStatus.BLOCKED,
        "final": ExecutionStatus.BLOCKED,
    }


def test_duplicate_objective_conflict_blocks_execution():
    first = task("duplicate-a", objective="Use the same objective")
    second = task("duplicate-b", objective="Use the same objective")
    calls = 0

    async def runner(current_task, context):
        nonlocal calls
        calls += 1
        return {"task": current_task.id}

    result = run_deterministic_scheduler((first, second), runner)

    assert calls == 0
    assert all(
        item.status == ExecutionStatus.BLOCKED
        for item in result.executions
    )


def test_cancel_pending_cancels_tasks_waiting_for_semaphore():
    first = task("first")
    second = task("second")
    calls = []

    async def runner(current_task, context):
        calls.append(current_task.id)
        if current_task.id == "first":
            raise ValueError("permanent")
        await asyncio.sleep(0.01)
        return {"task": current_task.id}

    result = run_deterministic_scheduler(
        (first, second), runner, max_concurrency=1, cancel_pending=True
    )

    assert calls == ["first"]
    assert "second" not in calls
    assert result.executions[1].status == ExecutionStatus.CANCELLED


def test_handoff_rejects_pending_task_and_under_capable_recipient():
    researcher = AgentIdentity(
        "researcher-1",
        AgentRole.RESEARCHER,
        ("read_repository",),
    )
    under_capable = AgentIdentity(
        "developer-1",
        AgentRole.DEVELOPER,
        ("read_repository",),
    )
    pending_task = task(
        "implement",
        role=AgentRole.DEVELOPER,
        capabilities=("read_repository", "write_repository"),
        dependencies=("research",),
    )
    pending_task = AgentTask(
        id=pending_task.id,
        objective=pending_task.objective,
        role=pending_task.role,
        allowed_capabilities=pending_task.allowed_capabilities,
        dependencies=pending_task.dependencies,
        required_inputs=pending_task.required_inputs,
        expected_outputs=pending_task.expected_outputs,
        acceptance_criteria=pending_task.acceptance_criteria,
        evidence_requirements=pending_task.evidence_requirements,
        approval_state=ApprovalState.PENDING,
    )
    handoff = HandoffEnvelope(
        source_agent="researcher-1",
        destination_agent="developer-1",
        task_id="implement",
        source_task_id="research",
        objective=pending_task.objective,
        scope="tests",
        evidence_references=("test output",),
        acceptance_criteria=pending_task.acceptance_criteria,
        approval_state=ApprovalState.APPROVED,
    )

    with pytest.raises(OrchestrationError, match="task requires approved"):
        HandoffValidator.validate(
            handoff,
            {"researcher-1": researcher, "developer-1": under_capable},
            {"research": task("research"), "implement": pending_task},
        )

    approved_task = AgentTask(
        id=pending_task.id,
        objective=pending_task.objective,
        role=pending_task.role,
        allowed_capabilities=pending_task.allowed_capabilities,
        dependencies=pending_task.dependencies,
        required_inputs=pending_task.required_inputs,
        expected_outputs=pending_task.expected_outputs,
        acceptance_criteria=pending_task.acceptance_criteria,
        evidence_requirements=pending_task.evidence_requirements,
        approval_state=ApprovalState.APPROVED,
    )
    with pytest.raises(OrchestrationError, match="lacks"):
        HandoffValidator.validate(
            handoff,
            {"researcher-1": researcher, "developer-1": under_capable},
            {"research": task("research"), "implement": approved_task},
        )


def test_pipeline_runs_all_deterministic_roles_and_local_mcp_regression(tmp_path):
    database_path = tmp_path / "orchestration.sqlite3"

    result = asyncio.run(
        run_calculator_mcp_improvement_pipeline(database_path)
    )

    assert [execution.status for execution in result.executions] == [
        ExecutionStatus.SUCCEEDED,
        ExecutionStatus.SUCCEEDED,
        ExecutionStatus.SUCCEEDED,
        ExecutionStatus.SUCCEEDED,
    ]
    assert len(result.delivered_handoffs) == 3
    by_id = {execution.task_id: execution for execution in result.executions}
    tester_output = by_id["independent-test"].output
    assert tester_output["workflow_state"] == "SUCCEEDED"
    assert tester_output["tool_invocation_count"] == 7
    assert set(tester_output["outputs"]) == {
        "case_add", "case_subtract", "case_multiply", "case_divide",
        "case_power", "case_percentage", "case_classify",
    }
    assert by_id["independent-review"].output["tests_passed"] is True
    assert by_id["independent-review"].output["scope_verified"] is True
    assert by_id["independent-review"].output["tool_invocation_count"] == 7
    assert database_path.exists()


def test_pipeline_uses_fresh_workflow_ids_and_persists_each_mcp_run(tmp_path):
    database_path = tmp_path / "repeated-orchestration.sqlite3"

    first_result = asyncio.run(
        run_calculator_mcp_improvement_pipeline(database_path)
    )
    store = SQLiteStore(database_path)
    try:
        first_count = store.connection.execute(
            "SELECT COUNT(*) FROM tool_invocations"
        ).fetchone()[0]
    finally:
        store.close()

    second_result = asyncio.run(
        run_calculator_mcp_improvement_pipeline(database_path)
    )
    store = SQLiteStore(database_path)
    try:
        total_count = store.connection.execute(
            "SELECT COUNT(*) FROM tool_invocations"
        ).fetchone()[0]
    finally:
        store.close()

    by_id_first = {
        execution.task_id: execution for execution in first_result.executions
    }
    by_id_second = {
        execution.task_id: execution for execution in second_result.executions
    }
    first_workflow_id = by_id_first["independent-test"].output["workflow_id"]
    second_workflow_id = by_id_second["independent-test"].output["workflow_id"]

    assert first_workflow_id != second_workflow_id
    assert first_count == 7
    assert total_count == 14


def test_handoffs_require_provenance_and_each_dependency():
    source = task("source")
    destination = task("destination", dependencies=("source",))
    source_agent = AgentIdentity(
        "research-source", AgentRole.RESEARCHER, ("read_repository",)
    )
    destination_agent = AgentIdentity(
        "research-destination", AgentRole.RESEARCHER, ("read_repository",)
    )
    assignment = {
        "source": source_agent,
        "destination": destination_agent,
    }
    valid = HandoffEnvelope(
        source_agent="research-source",
        destination_agent="research-destination",
        task_id="destination",
        source_task_id="source",
        objective=destination.objective,
        scope="tests",
        context={"finding": "evidence"},
        evidence_references=("finding",),
        approval_state=ApprovalState.APPROVED,
        acceptance_criteria=destination.acceptance_criteria,
    )

    seen_contexts = {}

    async def runner(current_task, context):
        seen_contexts[current_task.id] = context
        return {"finding": "evidence"}

    with pytest.raises(OrchestrationError, match="every declared dependency"):
        asyncio.run(
            BoundedParallelScheduler().run(
                (source, destination), runner, agent_assignments=assignment,
                handoffs=(),
            )
        )

    forged = HandoffEnvelope(
        source_agent=valid.source_agent,
        destination_agent=valid.destination_agent,
        task_id=valid.task_id,
        source_task_id=valid.source_task_id,
        objective=valid.objective,
        scope=valid.scope,
        context={"finding": "forged evidence"},
        evidence_references=("finding",),
        approval_state=valid.approval_state,
        acceptance_criteria=valid.acceptance_criteria,
    )
    result = asyncio.run(
        BoundedParallelScheduler().run(
            (source, destination), runner, agent_assignments=assignment,
            handoffs=(forged,),
        )
    )
    assert result.executions[0].status == ExecutionStatus.SUCCEEDED
    assert result.executions[1].status == ExecutionStatus.FAILED
    assert result.delivered_handoffs == ()

    delivered = asyncio.run(
        BoundedParallelScheduler().run(
            (source, destination), runner, agent_assignments=assignment,
            handoffs=(valid,),
        )
    )
    assert delivered.executions[1].status == ExecutionStatus.SUCCEEDED
    assert delivered.delivered_handoffs == (valid,)
    assert delivered.handoffs == (valid,)
    assert seen_contexts["destination"].source_outputs == {
        "source": {"finding": "evidence"}
    }
    assert seen_contexts["destination"].handoffs[0].context == {
        "finding": "evidence"
    }
    assert seen_contexts["destination"].handoffs == (valid,)


def test_task_execution_context_enforces_calculator_capabilities():
    current = task("no-calculator")

    async def runner(current_task, context):
        await context.calculator_tool(
            "calculator_add", {"first": 1, "second": 2}
        )
        return {"unused": True}

    result = run_deterministic_scheduler((current,), runner)
    assert result.executions[0].status == ExecutionStatus.FAILED


def test_resolved_shared_file_conflict_serializes_tasks():
    first = task(
        "first-edit",
        capabilities=("read_repository", "write_repository"),
    )
    second = task(
        "second-edit",
        capabilities=("read_repository", "write_repository"),
    )
    first = AgentTask(
        **{
            **first.__dict__,
            "required_inputs": {"owned_files": ["shared.py"]},
        }
    )
    second = AgentTask(
        **{
            **second.__dict__,
            "required_inputs": {"owned_files": ["shared.py"]},
        }
    )
    conflict = ConflictDetector.detect_resource_conflicts((first, second))[0]
    resolution = ConflictResolver.resolve(conflict, "serialize_by_task_order")
    active = 0
    peak = 0

    async def runner(current_task, context):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return {"task": current_task.id}

    result = run_deterministic_scheduler(
        (first, second), runner, max_concurrency=2,
        conflict_resolutions=(resolution,),
    )
    assert peak == 1
    assert all(
        execution.status == ExecutionStatus.SUCCEEDED
        for execution in result.executions
    )


def test_duplicate_objective_requires_distinct_work_resolution():
    first = task("duplicate-a", objective="Same objective")
    second = task("duplicate-b", objective="Same objective")
    conflict = ConflictDetector.detect_duplicate((first, second))[0]
    resolution = ConflictResolver.resolve(
        conflict, "confirm_distinct"
    )

    async def runner(current_task, context):
        return {"task": current_task.id}

    result = run_deterministic_scheduler(
        (first, second), runner, conflict_resolutions=(resolution,)
    )
    assert all(
        execution.status == ExecutionStatus.SUCCEEDED
        for execution in result.executions
    )

    with pytest.raises(OrchestrationError, match="unrecognized or ambiguous"):
        ConflictResolver.resolve(conflict, "not distinct work")


def test_natural_language_acceptance_criteria_are_not_automatically_evaluated():
    current = AgentTask(
        id="natural-language",
        objective="Demonstrate the limits of acceptance checks",
        role=AgentRole.RESEARCHER,
        allowed_capabilities=("read_repository",),
        acceptance_criteria=("The result is genuinely useful to a human.",),
        approval_state=ApprovalState.APPROVED,
    )

    async def runner(current_task, context):
        return {"result": "machine-checkable output"}

    result = run_deterministic_scheduler((current,), runner)

    assert result.executions[0].status == ExecutionStatus.SUCCEEDED


def test_comparison_validates_approval_and_assignments_before_runner_calls():
    pending = AgentTask(
        id="pending-comparison",
        objective="Wait for approval before comparison",
        role=AgentRole.RESEARCHER,
        allowed_capabilities=("read_repository",),
        acceptance_criteria=("Approval is present.",),
        approval_state=ApprovalState.PENDING,
    )
    approved = task("approved-comparison")
    calls = []

    async def runner(current_task, context):
        calls.append(current_task.id)
        return {"task": current_task.id}

    pending_assignment = deterministic_simulation_assignments((pending,))
    with pytest.raises(OrchestrationError, match="approved status"):
        asyncio.run(
            compare_sequential_parallel(
                (pending,),
                runner,
                agent_assignments=pending_assignment,
            )
        )
    with pytest.raises(OrchestrationError, match="exactly one identity"):
        asyncio.run(
            compare_sequential_parallel(
                (approved,),
                runner,
                agent_assignments={},
            )
        )
    assert calls == []


def test_comparison_rejects_dependencies_and_non_simulation_assignments():
    source = task("comparison-source")
    dependent = task("comparison-dependent", dependencies=(source.id,))
    assignments = deterministic_simulation_assignments((source, dependent))
    calls = []

    async def runner(current_task, context):
        calls.append(current_task.id)
        return {"task": current_task.id}

    with pytest.raises(OrchestrationError, match="independent tasks"):
        asyncio.run(
            compare_sequential_parallel(
                (source, dependent),
                runner,
                agent_assignments=assignments,
            )
        )

    simulation_task = task("manual-comparison")
    manual_assignment = {
        simulation_task.id: AgentIdentity(
            "manual-researcher",
            AgentRole.RESEARCHER,
            ("read_repository",),
            "MANUAL",
        )
    }
    with pytest.raises(OrchestrationError, match="DETERMINISTIC_SIMULATION"):
        asyncio.run(
            compare_sequential_parallel(
                (simulation_task,),
                runner,
                agent_assignments=manual_assignment,
            )
        )
    assert calls == []


def test_comparison_uses_explicit_deterministic_simulation_identities():
    items = (
        task("comparison-a"),
        task("comparison-b", role=AgentRole.REVIEWER, capabilities=()),
    )
    assignments = {
        items[0].id: AgentIdentity(
            "explicit-researcher",
            AgentRole.RESEARCHER,
            ("read_repository",),
            "DETERMINISTIC_SIMULATION",
        ),
        items[1].id: AgentIdentity(
            "explicit-reviewer",
            AgentRole.REVIEWER,
            (),
            "DETERMINISTIC_SIMULATION",
        ),
    }
    seen_agents = {item.id: [] for item in items}

    async def runner(current_task, context):
        seen_agents[current_task.id].append(context.agent)
        return {"task": current_task.id}

    sequential, parallel = asyncio.run(
        compare_sequential_parallel(
            items,
            runner,
            agent_assignments=assignments,
            max_concurrency=2,
        )
    )

    assert sequential >= 0
    assert parallel >= 0
    for item in items:
        assert seen_agents[item.id] == [assignments[item.id]] * 2


def test_comparison_rejects_invalid_sequential_output_before_parallel_run():
    current = task(
        "invalid-sequential-output",
        expected_outputs={"result": "expected"},
        evidence_requirements=("evidence",),
    )
    calls = []

    async def runner(current_task, context):
        calls.append(current_task.id)
        return {"result": "returned"}

    with pytest.raises(OrchestrationError, match="required evidence labels"):
        asyncio.run(
            compare_sequential_parallel(
                (current,),
                runner,
                agent_assignments=deterministic_simulation_assignments((current,)),
            )
        )

    assert calls == [current.id]


def test_comparison_rejects_failed_parallel_execution_instead_of_returning_timings():
    current = task(
        "failed-parallel-output",
        expected_outputs={"result": "expected"},
        evidence_requirements=("evidence",),
    )
    calls = 0

    async def runner(current_task, context):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"result": "returned", "evidence": "sequential proof"}
        raise RuntimeError("parallel fixture failure")

    with pytest.raises(
        OrchestrationError, match="did not succeed for every task: .*FAILED"
    ):
        asyncio.run(
            compare_sequential_parallel(
                (current,),
                runner,
                agent_assignments=deterministic_simulation_assignments((current,)),
            )
        )

    assert calls == 2


def test_comparison_rejects_conflicts_before_sequential_runner_calls():
    first = task("conflict-first", objective="Duplicate work")
    second = task("conflict-second", objective="Duplicate work")
    calls = []

    async def runner(current_task, context):
        calls.append(current_task.id)
        return {"task": current_task.id}

    with pytest.raises(OrchestrationError, match="rejects detected conflicts"):
        asyncio.run(
            compare_sequential_parallel(
                (first, second),
                runner,
                agent_assignments=deterministic_simulation_assignments(
                    (first, second)
                ),
            )
        )

    assert calls == []
