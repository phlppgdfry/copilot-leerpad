"""Typed, deterministic multi-agent collaboration primitives."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Awaitable, Callable, Iterable, Mapping

from .contracts import ContractError, RetryPolicy, Workflow, validate_json
from .engine import RetryableError


CONTRACT_VERSION = 1


class AgentRole(str, Enum):
    ORCHESTRATOR = "orchestrator"
    RESEARCHER = "researcher"
    DEVELOPER = "developer"
    TESTER = "tester"
    REVIEWER = "reviewer"


class ExecutionStatus(str, Enum):
    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    BLOCKED = "BLOCKED"


class ApprovalState(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    BLOCKED = "BLOCKED"


class ConflictKind(str, Enum):
    SAME_FILE_EDIT = "same_file_edit"
    CONTRADICTORY_RESEARCH = "contradictory_research"
    STALE_EVIDENCE = "stale_evidence"
    MISSING_HANDOFF = "missing_handoff"
    PERMISSION_VIOLATION = "permission_violation"
    INCOMPATIBLE_OUTPUT = "incompatible_output"
    LATE_RESULT = "late_result"
    DUPLICATE_EXECUTION = "duplicate_execution"


ALLOWED_CAPABILITIES = frozenset({
    "read_repository",
    "write_repository",
    "run_tests",
    "review_changes",
    "calculator_add",
    "calculator_subtract",
    "calculator_multiply",
    "calculator_divide",
    "calculator_power",
    "calculator_percentage",
    "calculator_classify_number",
})


class OrchestrationError(ValueError):
    """An orchestration contract or graph is invalid."""


def _validate_task_output(
    task: AgentTask, output: Mapping[str, object]
) -> dict[str, object]:
    """Validate bounded output plus every declared output and evidence key."""
    if not isinstance(output, Mapping):
        raise OrchestrationError("task output must be a mapping.")
    normalized = dict(output)
    try:
        validate_json(normalized)
    except ContractError as error:
        raise OrchestrationError(
            f"task {task.id} output is not valid bounded JSON."
        ) from error
    missing_outputs = set(task.expected_outputs) - set(normalized)
    if missing_outputs:
        raise OrchestrationError(
            "task output is missing expected keys: "
            + ", ".join(sorted(missing_outputs))
        )
    missing_evidence = set(task.evidence_requirements) - set(normalized)
    if missing_evidence:
        raise OrchestrationError(
            "task output is missing required evidence labels: "
            + ", ".join(sorted(missing_evidence))
        )
    return normalized


@dataclass(frozen=True)
class AgentIdentity:
    agent_id: str
    role: AgentRole
    capabilities: tuple[str, ...] = ()
    execution_mode: str = "DETERMINISTIC_SIMULATION"

    def __post_init__(self) -> None:
        if not isinstance(self.agent_id, str) or not 1 <= len(self.agent_id) <= 64:
            raise OrchestrationError("agent_id must contain 1-64 characters.")
        if not isinstance(self.role, AgentRole):
            raise OrchestrationError("role must be an AgentRole.")
        if not isinstance(self.capabilities, tuple):
            raise OrchestrationError("capabilities must be a tuple.")
        if len(set(self.capabilities)) != len(self.capabilities):
            raise OrchestrationError("capabilities must not contain duplicates.")
        unknown = set(self.capabilities) - ALLOWED_CAPABILITIES
        if unknown:
            raise OrchestrationError(
                f"unsupported capabilities: {', '.join(sorted(unknown))}"
            )
        if self.execution_mode not in {
            "REAL_NATIVE",
            "MANUAL",
            "DETERMINISTIC_SIMULATION",
            "NOT_TESTED",
        }:
            raise OrchestrationError("unsupported execution mode.")


@dataclass(frozen=True)
class AgentTask:
    id: str
    objective: str
    role: AgentRole
    allowed_capabilities: tuple[str, ...]
    dependencies: tuple[str, ...] = ()
    required_inputs: Mapping[str, object] = field(default_factory=dict)
    expected_outputs: Mapping[str, object] = field(default_factory=dict)
    acceptance_criteria: tuple[str, ...] = ()
    evidence_requirements: tuple[str, ...] = ()
    approval_state: ApprovalState = ApprovalState.PENDING
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    timeout_seconds: float = 10.0

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not 1 <= len(self.id) <= 64:
            raise OrchestrationError("task id must contain 1-64 characters.")
        if not isinstance(self.objective, str) or not self.objective.strip():
            raise OrchestrationError("task objective is required.")
        if not isinstance(self.role, AgentRole):
            raise OrchestrationError("task role must be an AgentRole.")
        if not isinstance(self.allowed_capabilities, tuple):
            raise OrchestrationError("allowed_capabilities must be a tuple.")
        unknown = set(self.allowed_capabilities) - ALLOWED_CAPABILITIES
        if unknown:
            raise OrchestrationError(
                f"unsupported task capabilities: {', '.join(sorted(unknown))}"
            )
        if not isinstance(self.dependencies, tuple):
            raise OrchestrationError("dependencies must be a tuple.")
        if len(set(self.dependencies)) != len(self.dependencies):
            raise OrchestrationError("dependencies must not contain duplicates.")
        if not isinstance(self.required_inputs, Mapping):
            raise OrchestrationError("required_inputs must be a mapping.")
        if not isinstance(self.expected_outputs, Mapping):
            raise OrchestrationError("expected_outputs must be a mapping.")
        validate_json(dict(self.required_inputs))
        validate_json(dict(self.expected_outputs))
        if not isinstance(self.acceptance_criteria, tuple) or not self.acceptance_criteria:
            raise OrchestrationError("acceptance_criteria are required.")
        if not isinstance(self.evidence_requirements, tuple):
            raise OrchestrationError("evidence_requirements must be a tuple.")
        if not isinstance(self.approval_state, ApprovalState):
            raise OrchestrationError("approval_state must be an ApprovalState.")
        if not isinstance(self.retry_policy, RetryPolicy):
            raise OrchestrationError("retry_policy must be a RetryPolicy.")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not 0 < self.timeout_seconds <= 60
        ):
            raise OrchestrationError("timeout_seconds must be greater than 0 and at most 60.")


@dataclass(frozen=True)
class HandoffEnvelope:
    source_agent: str
    destination_agent: str
    task_id: str
    source_task_id: str
    objective: str
    scope: str
    context: Mapping[str, object] = field(default_factory=dict)
    evidence_references: tuple[str, ...] = ()
    decisions: tuple[str, ...] = ()
    remaining_risks: tuple[str, ...] = ()
    approval_state: ApprovalState = ApprovalState.PENDING
    acceptance_criteria: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name, value in (
            ("source_agent", self.source_agent),
            ("destination_agent", self.destination_agent),
            ("task_id", self.task_id),
            ("source_task_id", self.source_task_id),
        ):
            if not isinstance(value, str) or not 1 <= len(value) <= 64:
                raise OrchestrationError(f"{name} must contain 1-64 characters.")
        if not isinstance(self.objective, str) or not self.objective.strip():
            raise OrchestrationError("handoff objective is required.")
        if not isinstance(self.scope, str) or not self.scope.strip():
            raise OrchestrationError("handoff scope is required.")
        if not isinstance(self.context, Mapping):
            raise OrchestrationError("handoff context must be a mapping.")
        validate_json(dict(self.context))
        for name, value in (
            ("evidence_references", self.evidence_references),
            ("decisions", self.decisions),
            ("remaining_risks", self.remaining_risks),
            ("acceptance_criteria", self.acceptance_criteria),
        ):
            if not isinstance(value, tuple) or any(
                not isinstance(item, str) or not item.strip() for item in value
            ):
                raise OrchestrationError(f"{name} must contain non-empty strings.")
        if not self.evidence_references:
            raise OrchestrationError("handoff evidence references are required.")
        if not self.acceptance_criteria:
            raise OrchestrationError("handoff acceptance criteria are required.")
        if not isinstance(self.approval_state, ApprovalState):
            raise OrchestrationError("approval_state must be an ApprovalState.")


@dataclass(frozen=True)
class ConflictRecord:
    kind: ConflictKind
    task_ids: tuple[str, ...]
    detail: str
    unresolved: bool = True
    resolution: str | None = None


@dataclass(frozen=True)
class TaskExecution:
    task_id: str
    status: ExecutionStatus
    output: Mapping[str, object] = field(default_factory=dict)
    error: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    attempts: int = 0


@dataclass(frozen=True)
class OrchestrationResult:
    contract_version: int
    executions: tuple[TaskExecution, ...]
    handoffs: tuple[HandoffEnvelope, ...]
    conflicts: tuple[ConflictRecord, ...]
    elapsed_seconds: float
    cancelled_task_ids: tuple[str, ...] = ()
    delivered_handoffs: tuple[HandoffEnvelope, ...] = ()


def validate_task_dependencies(tasks: Iterable[AgentTask]) -> tuple[AgentTask, ...]:
    """Validate IDs, dependencies, and cycles; return tasks in declaration order."""
    items = tuple(tasks)
    by_id: dict[str, AgentTask] = {}
    for task in items:
        if not isinstance(task, AgentTask):
            raise OrchestrationError("all tasks must be AgentTask models.")
        if task.id in by_id:
            raise OrchestrationError(f"duplicate task id: {task.id}")
        by_id[task.id] = task
    for task in items:
        for dependency in task.dependencies:
            if dependency == task.id:
                raise OrchestrationError(f"task {task.id} cannot depend on itself")
            if dependency not in by_id:
                raise OrchestrationError(
                    f"task {task.id} depends on missing task {dependency}"
                )

    indegree = {task.id: len(task.dependencies) for task in items}
    followers = {task.id: [] for task in items}
    for task in items:
        for dependency in task.dependencies:
            followers[dependency].append(task.id)
    ready = [task.id for task in items if indegree[task.id] == 0]
    order: list[str] = []
    declaration = {task.id: index for index, task in enumerate(items)}
    while ready:
        current = min(ready, key=declaration.__getitem__)
        ready.remove(current)
        order.append(current)
        for follower in followers[current]:
            indegree[follower] -= 1
            if indegree[follower] == 0:
                ready.append(follower)
    if len(order) != len(items):
        raise OrchestrationError("task dependency graph contains a cycle")
    return tuple(by_id[item] for item in order)


def build_ready_batches(
    tasks: Iterable[AgentTask],
) -> tuple[tuple[str, ...], ...]:
    """Return deterministic dependency layers for a DAG."""
    items = validate_task_dependencies(tasks)
    remaining = {task.id: task for task in items}
    completed: set[str] = set()
    batches: list[tuple[str, ...]] = []
    declaration = {task.id: index for index, task in enumerate(items)}
    while remaining:
        ready = tuple(
            task.id
            for task in remaining.values()
            if set(task.dependencies) <= completed
        )
        if not ready:
            raise OrchestrationError("dependency graph cannot be scheduled")
        ready = tuple(sorted(ready, key=declaration.__getitem__))
        batches.append(ready)
        completed.update(ready)
        for task_id in ready:
            del remaining[task_id]
    return tuple(batches)


class CapabilityPolicy:
    """Least-privilege checks for agent identities and tasks."""

    @staticmethod
    def validate_assignment(agent: AgentIdentity, task: AgentTask) -> None:
        if agent.role != task.role:
            raise OrchestrationError(
                f"agent role {agent.role.value} cannot execute role {task.role.value}"
            )
        missing = set(task.allowed_capabilities) - set(agent.capabilities)
        if missing:
            raise OrchestrationError(
                f"agent {agent.agent_id} lacks capabilities: {', '.join(sorted(missing))}"
            )

    @staticmethod
    def validate_tool(agent: AgentIdentity, tool_name: str) -> None:
        if tool_name not in agent.capabilities:
            raise OrchestrationError(
                f"agent {agent.agent_id} cannot access tool {tool_name}"
            )


class HandoffValidator:
    """Validate handoffs against identities and task contracts."""

    @staticmethod
    def validate(
        handoff: HandoffEnvelope,
        agents: Mapping[str, AgentIdentity],
        tasks: Mapping[str, AgentTask],
        *,
        task_agents: Mapping[str, AgentIdentity] | None = None,
        source_outputs: Mapping[str, Mapping[str, object]] | None = None,
    ) -> None:
        if handoff.source_agent not in agents:
            raise OrchestrationError("handoff source agent is unknown")
        if handoff.destination_agent not in agents:
            raise OrchestrationError("handoff destination agent is unknown")
        if handoff.task_id not in tasks:
            raise OrchestrationError("handoff task is unknown")
        if handoff.source_task_id not in tasks:
            raise OrchestrationError("handoff source task is unknown")
        task = tasks[handoff.task_id]
        source_task = tasks[handoff.source_task_id]
        if handoff.approval_state != ApprovalState.APPROVED:
            raise OrchestrationError("handoff requires approved status")
        if task.approval_state != ApprovalState.APPROVED:
            raise OrchestrationError("handoff task requires approved status")
        if handoff.source_task_id not in task.dependencies:
            raise OrchestrationError(
                "handoff source task must be a direct dependency"
            )
        if handoff.objective != task.objective:
            raise OrchestrationError("handoff objective does not match recipient task")
        if handoff.acceptance_criteria != task.acceptance_criteria:
            raise OrchestrationError(
                "handoff acceptance criteria do not match recipient task"
            )
        source = agents[handoff.source_agent]
        if source.role != source_task.role:
            raise OrchestrationError("handoff source role does not match source task")
        CapabilityPolicy.validate_assignment(source, source_task)
        destination = agents[handoff.destination_agent]
        CapabilityPolicy.validate_assignment(destination, task)
        if task_agents is not None and (
            task_agents.get(source_task.id) != source
            or task_agents.get(task.id) != destination
        ):
            raise OrchestrationError(
                "handoff identities must match the source and recipient assignments"
            )
        if source_outputs is not None:
            completed_output = source_outputs.get(source_task.id)
            if completed_output is None or any(
                reference not in completed_output
                for reference in handoff.evidence_references
            ):
                raise OrchestrationError(
                    "handoff evidence must reference completed source output keys"
                )
            referenced_context = {
                reference: completed_output[reference]
                for reference in handoff.evidence_references
            }
            if json.dumps(
                dict(handoff.context), sort_keys=True, separators=(",", ":")
            ) != json.dumps(
                referenced_context, sort_keys=True, separators=(",", ":")
            ):
                raise OrchestrationError(
                    "handoff context must exactly match referenced source output fields"
                )


class ConflictDetector:
    """Detect common resource and evidence conflicts before scheduling."""

    @staticmethod
    def detect_resource_conflicts(
        tasks: Iterable[AgentTask],
    ) -> tuple[ConflictRecord, ...]:
        owners: dict[str, list[str]] = {}
        conflicts: list[ConflictRecord] = []
        for task in tasks:
            for file_name in task.required_inputs.get("owned_files", ()) or ():
                if not isinstance(file_name, str):
                    continue
                owners.setdefault(file_name, []).append(task.id)
        for file_name, task_ids in owners.items():
            unique = tuple(dict.fromkeys(task_ids))
            if len(unique) > 1:
                conflicts.append(
                    ConflictRecord(
                        ConflictKind.SAME_FILE_EDIT,
                        unique,
                        f"multiple tasks reference exclusive file: {file_name}",
                    )
                )
        return tuple(conflicts)

    @staticmethod
    def detect_duplicate(tasks: Iterable[AgentTask]) -> tuple[ConflictRecord, ...]:
        seen: dict[str, list[str]] = {}
        for task in tasks:
            seen.setdefault(task.objective, []).append(task.id)
        return tuple(
            ConflictRecord(
                ConflictKind.DUPLICATE_EXECUTION,
                tuple(task_ids),
                "tasks have duplicate objectives",
            )
            for task_ids in seen.values()
            if len(task_ids) > 1
        )


class ConflictResolver:
    """Require explicit escalation for unresolved orchestration conflicts."""

    @staticmethod
    def unresolved(conflicts: Iterable[ConflictRecord]) -> tuple[ConflictRecord, ...]:
        return tuple(conflict for conflict in conflicts if conflict.unresolved)

    @staticmethod
    def resolve(conflict: ConflictRecord, decision: str) -> ConflictRecord:
        if not isinstance(decision, str) or not decision.strip():
            raise OrchestrationError("a conflict resolution decision is required")
        allowed_decisions = {
            ConflictKind.SAME_FILE_EDIT: {"serialize_by_task_order"},
            ConflictKind.DUPLICATE_EXECUTION: {"confirm_distinct"},
        }
        if decision not in allowed_decisions.get(conflict.kind, set()):
            raise OrchestrationError(
                f"unrecognized or ambiguous decision for {conflict.kind.value}"
            )
        return ConflictRecord(
            kind=conflict.kind,
            task_ids=conflict.task_ids,
            detail=f"{conflict.detail}; resolution={decision}",
            unresolved=False,
            resolution=decision,
        )


class TaskExecutionContext:
    """Trusted in-process adapter context; not an OS or Python sandbox."""

    def __init__(
        self,
        task: AgentTask,
        agent: AgentIdentity,
        *,
        source_outputs: Mapping[str, Mapping[str, object]] | None = None,
        handoffs: tuple[HandoffEnvelope, ...] = (),
    ) -> None:
        self.task = task
        self.agent = agent
        self.source_outputs = dict(source_outputs or {})
        self.handoffs = handoffs

    def require_capability(self, capability: str) -> None:
        if capability not in self.task.allowed_capabilities:
            raise OrchestrationError(
                f"task {self.task.id} does not allow capability {capability}"
            )
        CapabilityPolicy.validate_tool(self.agent, capability)

    async def calculator_tool(
        self, tool_name: str, arguments: Mapping[str, object]
    ) -> Mapping[str, object]:
        """Call only an assigned, allowlisted Calculator MCP tool."""
        self.require_capability(tool_name)
        if tool_name not in {
            f"calculator_{operation}"
            for operation in (
                "add", "subtract", "multiply", "divide", "power",
                "percentage", "classify_number",
            )
        }:
            raise OrchestrationError("tool is not in the fixed Calculator allowlist")
        from .mcp import call_calculator_tool

        return await call_calculator_tool(tool_name, dict(arguments))

    async def run_calculator_workflow(
        self, workflow: Workflow, database_path: str | Path
    ) -> Mapping[str, object]:
        """Run an existing fixed Calculator workflow with capability checks."""
        self.require_capability("run_tests")
        from .engine import WorkflowEngine
        from .state import WorkflowState
        from .store import SQLiteStore

        for step in workflow.steps:
            self.require_capability(step.action.name)
        store = SQLiteStore(database_path)
        try:
            result = await WorkflowEngine(store).run(workflow)
        finally:
            store.close()
        if result.state != WorkflowState.SUCCEEDED:
            raise OrchestrationError(
                f"Calculator workflow did not succeed: {result.state.value}"
            )
        return {
            "workflow_id": result.workflow_id,
            "workflow_state": result.state.value,
            "outputs": result.outputs,
            "tool_invocation_count": result.metrics["tool_invocation_count"],
            "failure_count": len(result.failures),
        }


TaskRunner = Callable[
    [AgentTask, TaskExecutionContext], Awaitable[Mapping[str, object]]
]


def deterministic_simulation_assignments(
    tasks: Iterable[AgentTask],
) -> dict[str, AgentIdentity]:
    """Build explicit per-task identities for deterministic local simulations."""
    return {
        task.id: AgentIdentity(
            f"deterministic-{task.id}",
            task.role,
            task.allowed_capabilities,
            "DETERMINISTIC_SIMULATION",
        )
        for task in validate_task_dependencies(tasks)
    }


class BoundedParallelScheduler:
    """Execute ready independent tasks with a bounded semaphore."""

    def __init__(
        self,
        max_concurrency: int = 4,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if (
            isinstance(max_concurrency, bool)
            or not isinstance(max_concurrency, int)
            or not 1 <= max_concurrency <= 16
        ):
            raise OrchestrationError("max_concurrency must be an integer from 1 to 16")
        self.max_concurrency = max_concurrency
        self.clock = clock

    async def run(
        self,
        tasks: Iterable[AgentTask],
        runner: TaskRunner,
        *,
        cancel_pending: bool = False,
        agent_assignments: Mapping[str, AgentIdentity] | None = None,
        handoffs: Iterable[HandoffEnvelope] | None = None,
        conflict_resolutions: Iterable[ConflictRecord] = (),
    ) -> OrchestrationResult:
        items = validate_task_dependencies(tasks)
        if agent_assignments is None:
            raise OrchestrationError(
                "explicit agent assignments are required for every task"
            )
        effective_assignments = dict(agent_assignments)
        task_ids = {task.id for task in items}
        if set(effective_assignments) - task_ids:
            raise OrchestrationError("agent assignment references an unknown task")
        missing_assignments = task_ids - set(effective_assignments)
        if missing_assignments:
            raise OrchestrationError(
                "agent assignments are missing tasks: "
                + ", ".join(sorted(missing_assignments))
            )
        for task in items:
            if task.approval_state != ApprovalState.APPROVED:
                raise OrchestrationError(
                    f"task {task.id} requires approved status"
                )
            CapabilityPolicy.validate_assignment(effective_assignments[task.id], task)
        ordered = {task.id: task for task in items}
        task_agents = dict(effective_assignments)
        handoff_items = tuple(handoffs or ())
        by_id = {task.id: task for task in items}
        by_agent = {agent.agent_id: agent for agent in task_agents.values()}
        handoff_pairs: dict[tuple[str, str], HandoffEnvelope] = {}
        for handoff in handoff_items:
            HandoffValidator.validate(
                handoff, by_agent, by_id, task_agents=task_agents
            )
            if (
                handoff.source_agent
                != task_agents[handoff.source_task_id].agent_id
                or handoff.destination_agent
                != task_agents[handoff.task_id].agent_id
            ):
                raise OrchestrationError(
                    "handoff identities must match the source and recipient assignments"
                )
            pair = (handoff.source_task_id, handoff.task_id)
            if pair in handoff_pairs:
                raise OrchestrationError("duplicate handoff for a dependency")
            handoff_pairs[pair] = handoff
        if handoffs is not None:
            required_pairs = {
                (dependency, task.id)
                for task in items
                for dependency in task.dependencies
            }
            if set(handoff_pairs) != required_pairs:
                raise OrchestrationError(
                    "a valid handoff is required for every declared dependency"
                )
        started = self.clock()
        statuses: dict[str, ExecutionStatus] = {
            task.id: ExecutionStatus.PENDING for task in items
        }
        outputs: dict[str, Mapping[str, object]] = {}
        errors: dict[str, str] = {}
        attempts: dict[str, int] = {task.id: 0 for task in items}
        timestamps: dict[str, tuple[float | None, float | None]] = {
            task.id: (None, None) for task in items
        }
        detected_conflicts = (
            ConflictDetector.detect_resource_conflicts(items)
            + ConflictDetector.detect_duplicate(items)
        )
        resolutions = tuple(conflict_resolutions)
        applied_resolutions: dict[tuple[ConflictKind, tuple[str, ...]], ConflictRecord] = {}
        detected_keys = {
            (conflict.kind, conflict.task_ids): conflict
            for conflict in detected_conflicts
        }
        for resolution in resolutions:
            key = (resolution.kind, resolution.task_ids)
            if (
                resolution.unresolved
                or not isinstance(resolution.resolution, str)
                or not resolution.resolution.strip()
                or key not in detected_keys
                or key in applied_resolutions
            ):
                raise OrchestrationError("invalid or unmatched conflict resolution")
            expected_decision = {
                ConflictKind.SAME_FILE_EDIT: "serialize_by_task_order",
                ConflictKind.DUPLICATE_EXECUTION: "confirm_distinct",
            }.get(resolution.kind)
            if resolution.resolution != expected_decision:
                raise OrchestrationError(
                    f"conflict requires the explicit decision {expected_decision}"
                )
            applied_resolutions[key] = resolution
        conflicts = [
            applied_resolutions.get(
                (conflict.kind, conflict.task_ids), conflict
            )
            for conflict in detected_conflicts
        ]
        for conflict in ConflictResolver.unresolved(conflicts):
            for task_id in conflict.task_ids:
                if task_id in statuses:
                    statuses[task_id] = ExecutionStatus.BLOCKED
        scheduling_dependencies = {
            task.id: list(task.dependencies) for task in items
        }
        declaration = {task.id: index for index, task in enumerate(items)}
        serialized_ids: set[str] = set()
        for conflict in conflicts:
            if (
                conflict.kind == ConflictKind.SAME_FILE_EDIT
                and not conflict.unresolved
            ):
                task_ids = sorted(conflict.task_ids, key=declaration.__getitem__)
                serialized_ids.update(task_ids)
                for previous, following in zip(task_ids, task_ids[1:]):
                    scheduling_dependencies[following].append(previous)
        scheduling_items = tuple(
            replace(
                task,
                dependencies=tuple(dict.fromkeys(scheduling_dependencies[task.id])),
            )
            for task in items
        )
        changed = True
        while changed:
            changed = False
            for dependent in items:
                if statuses[dependent.id] not in {
                    ExecutionStatus.BLOCKED,
                    ExecutionStatus.CANCELLED,
                    ExecutionStatus.FAILED,
                    ExecutionStatus.SUCCEEDED,
                }:
                    if any(
                        statuses[dependency] in {
                            ExecutionStatus.BLOCKED,
                            ExecutionStatus.FAILED,
                            ExecutionStatus.CANCELLED,
                        }
                        for dependency in scheduling_dependencies[dependent.id]
                    ):
                        statuses[dependent.id] = ExecutionStatus.BLOCKED
                        changed = True
        cancelled: set[str] = set()
        delivered_pairs: set[tuple[str, str]] = set()

        batches = build_ready_batches(scheduling_items)
        semaphore = asyncio.Semaphore(self.max_concurrency)
        cancellation_requested = False
        active_tasks: dict[asyncio.Task, str] = {}

        async def execute(task: AgentTask) -> TaskExecution:
            nonlocal cancellation_requested
            async with semaphore:
                statuses[task.id] = ExecutionStatus.RUNNING
                timestamps[task.id] = (self.clock(), timestamps[task.id][1])
                if cancellation_requested and cancel_pending:
                    statuses[task.id] = ExecutionStatus.CANCELLED
                    cancelled.add(task.id)
                    timestamps[task.id] = (
                        timestamps[task.id][0],
                        self.clock(),
                    )
                    return TaskExecution(
                        task.id,
                        ExecutionStatus.CANCELLED,
                        started_at=timestamps[task.id][0],
                        finished_at=timestamps[task.id][1],
                        attempts=attempts[task.id],
                    )
                policy = task.retry_policy
                for attempt_number in range(1, policy.max_attempts + 1):
                    attempts[task.id] = attempt_number
                    try:
                        received_handoffs = tuple(
                            handoff_pairs[(dependency, task.id)]
                            for dependency in task.dependencies
                            if (dependency, task.id) in handoff_pairs
                        )
                        source_outputs = {
                            dependency: outputs[dependency]
                            for dependency in task.dependencies
                            if dependency in outputs
                        }
                        for handoff in received_handoffs:
                            HandoffValidator.validate(
                                handoff,
                                by_agent,
                                by_id,
                                task_agents=task_agents,
                                source_outputs=source_outputs,
                            )
                        context = TaskExecutionContext(
                            task,
                            task_agents[task.id],
                            source_outputs=source_outputs,
                            handoffs=received_handoffs,
                        )
                        output = await asyncio.wait_for(
                            runner(task, context),
                            timeout=task.timeout_seconds,
                        )
                        delivered_pairs.update(
                            (handoff.source_task_id, handoff.task_id)
                            for handoff in received_handoffs
                        )
                        output = _validate_task_output(task, output)
                        statuses[task.id] = ExecutionStatus.SUCCEEDED
                        outputs[task.id] = output
                        timestamps[task.id] = (
                            timestamps[task.id][0],
                            self.clock(),
                        )
                        return TaskExecution(
                            task.id,
                            ExecutionStatus.SUCCEEDED,
                            output,
                            started_at=timestamps[task.id][0],
                            finished_at=timestamps[task.id][1],
                            attempts=attempts[task.id],
                        )
                    except asyncio.CancelledError:
                        statuses[task.id] = ExecutionStatus.CANCELLED
                        cancelled.add(task.id)
                        timestamps[task.id] = (
                            timestamps[task.id][0],
                            self.clock(),
                        )
                        return TaskExecution(
                            task.id,
                            ExecutionStatus.CANCELLED,
                            started_at=timestamps[task.id][0],
                            finished_at=timestamps[task.id][1],
                            attempts=attempts[task.id],
                        )
                    except TimeoutError:
                        retryable = "timeout" in policy.retryable_errors
                        if retryable and attempt_number < policy.max_attempts:
                            if policy.backoff_seconds:
                                await asyncio.sleep(
                                    min(
                                        30.0,
                                        policy.backoff_seconds
                                        * (2 ** (attempt_number - 1)),
                                    )
                                )
                            continue
                        statuses[task.id] = ExecutionStatus.FAILED
                        errors[task.id] = "timeout"
                        if cancel_pending:
                            cancellation_requested = True
                        timestamps[task.id] = (
                            timestamps[task.id][0],
                            self.clock(),
                        )
                        return TaskExecution(
                            task.id,
                            ExecutionStatus.FAILED,
                            error="timeout",
                            started_at=timestamps[task.id][0],
                            finished_at=timestamps[task.id][1],
                            attempts=attempts[task.id],
                        )
                    except RetryableError:
                        retryable = "transient_error" in policy.retryable_errors
                        if retryable and attempt_number < policy.max_attempts:
                            if policy.backoff_seconds:
                                await asyncio.sleep(
                                    min(
                                        30.0,
                                        policy.backoff_seconds
                                        * (2 ** (attempt_number - 1)),
                                    )
                                )
                            continue
                        statuses[task.id] = ExecutionStatus.FAILED
                        errors[task.id] = "transient_error"
                        if cancel_pending:
                            cancellation_requested = True
                        return TaskExecution(
                            task.id,
                            ExecutionStatus.FAILED,
                            error="transient_error",
                            started_at=timestamps[task.id][0],
                            finished_at=self.clock(),
                            attempts=attempts[task.id],
                        )
                    except OrchestrationError as error:
                        statuses[task.id] = ExecutionStatus.FAILED
                        errors[task.id] = str(error)
                        if cancel_pending:
                            cancellation_requested = True
                        return TaskExecution(
                            task.id,
                            ExecutionStatus.FAILED,
                            error=f"orchestration_error:{error}",
                            started_at=timestamps[task.id][0],
                            finished_at=self.clock(),
                            attempts=attempts[task.id],
                        )
                    except Exception as error:
                        statuses[task.id] = ExecutionStatus.FAILED
                        errors[task.id] = "tool_failure"
                        if cancel_pending:
                            cancellation_requested = True
                        return TaskExecution(
                            task.id,
                            ExecutionStatus.FAILED,
                            error=f"tool_failure:{type(error).__name__}",
                            started_at=timestamps[task.id][0],
                            finished_at=self.clock(),
                            attempts=attempts[task.id],
                        )

        completed: set[str] = set()
        execution_results: dict[str, TaskExecution] = {}
        try:
            for batch in batches:
                runnable = [
                    ordered[task_id]
                    for task_id in batch
                    if set(scheduling_dependencies[task_id]) <= completed
                    and statuses[task_id] not in {
                        ExecutionStatus.BLOCKED,
                        ExecutionStatus.CANCELLED,
                        ExecutionStatus.FAILED,
                        ExecutionStatus.SUCCEEDED,
                    }
                ]
                if not runnable:
                    continue
                if serialized_ids:
                    groups: list[list[AgentTask]] = []
                    group: list[AgentTask] = []
                    group_serialized = False
                    for task in runnable:
                        is_serialized = task.id in serialized_ids
                        if group and (is_serialized or group_serialized):
                            groups.append(group)
                            group = []
                            group_serialized = False
                        group.append(task)
                        group_serialized = is_serialized
                    if group:
                        groups.append(group)
                else:
                    groups = [runnable]
                for group in groups:
                    running = [asyncio.create_task(execute(task)) for task in group]
                    active_tasks.update(
                        (task_future, task.id)
                        for task_future, task in zip(running, group)
                    )
                    if cancel_pending:
                        batch_results = []
                        remaining = set(running)
                        cancelled_siblings: list[asyncio.Task] = []
                        while remaining:
                            finished, remaining = await asyncio.wait(
                                remaining,
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            for task_future in finished:
                                result = task_future.result()
                                batch_results.append(result)
                                if result.status in {
                                    ExecutionStatus.FAILED,
                                    ExecutionStatus.CANCELLED,
                                }:
                                    for sibling in remaining:
                                        sibling.cancel()
                                        cancelled_siblings.append(sibling)
                                    remaining = set()
                                    break
                        if cancelled_siblings:
                            cancelled_results = await asyncio.gather(
                                *cancelled_siblings,
                                return_exceptions=True,
                            )
                            batch_results.extend(
                                item
                                for item in cancelled_results
                                if isinstance(item, TaskExecution)
                            )
                    else:
                        batch_results = await asyncio.gather(*running)
                    for result in batch_results:
                        execution_results[result.task_id] = result
                        if result.status == ExecutionStatus.SUCCEEDED:
                            completed.add(result.task_id)
                        elif result.status in {
                            ExecutionStatus.FAILED,
                            ExecutionStatus.CANCELLED,
                        }:
                            if result.status == ExecutionStatus.CANCELLED:
                                cancelled.add(result.task_id)
                            if cancel_pending:
                                for later_task in items:
                                    if statuses[later_task.id] == ExecutionStatus.PENDING:
                                        statuses[later_task.id] = ExecutionStatus.CANCELLED
                                        cancelled.add(later_task.id)
                            else:
                                changed = True
                                while changed:
                                    changed = False
                                    for dependent in items:
                                        if statuses[dependent.id] not in {
                                            ExecutionStatus.BLOCKED,
                                            ExecutionStatus.CANCELLED,
                                            ExecutionStatus.FAILED,
                                            ExecutionStatus.SUCCEEDED,
                                        } and any(
                                            statuses[dependency] in {
                                                ExecutionStatus.FAILED,
                                                ExecutionStatus.CANCELLED,
                                                ExecutionStatus.BLOCKED,
                                            }
                                            for dependency in scheduling_dependencies[dependent.id]
                                        ):
                                            statuses[dependent.id] = ExecutionStatus.BLOCKED
                                            changed = True
        except asyncio.CancelledError:
            unfinished = [
                task_future
                for task_future in active_tasks
                if not task_future.done()
            ]
            for task_future in unfinished:
                task_future.cancel()
            if active_tasks:
                await asyncio.gather(*active_tasks, return_exceptions=True)
            for task_future in unfinished:
                task_id = active_tasks[task_future]
                if statuses[task_id] in {
                    ExecutionStatus.PENDING,
                    ExecutionStatus.RUNNING,
                }:
                    cancelled.add(task_id)
                    statuses[task_id] = ExecutionStatus.CANCELLED
                    timestamps[task_id] = (
                        timestamps[task_id][0],
                        self.clock(),
                    )
            raise

        executions = tuple(
            execution_results.get(
                task.id,
                TaskExecution(
                    task.id,
                    statuses[task.id],
                    started_at=timestamps[task.id][0],
                    finished_at=timestamps[task.id][1],
                    attempts=attempts[task.id],
                ),
            )
            for task in items
        )
        delivered_handoffs = tuple(
            handoff
            for handoff in handoff_items
            if (handoff.source_task_id, handoff.task_id) in delivered_pairs
        )
        return OrchestrationResult(
            contract_version=CONTRACT_VERSION,
            executions=executions,
            handoffs=delivered_handoffs,
            conflicts=tuple(conflicts),
            elapsed_seconds=max(0.0, self.clock() - started),
            cancelled_task_ids=tuple(sorted(cancelled)),
            delivered_handoffs=delivered_handoffs,
        )


def calculator_mcp_improvement_pipeline() -> tuple[
    tuple[AgentIdentity, ...],
    tuple[AgentTask, ...],
    tuple[HandoffEnvelope, ...],
]:
    """Create a deterministic model of the Lesson 16 representative workflow."""
    agents = (
        AgentIdentity(
            "orchestrator-1",
            AgentRole.ORCHESTRATOR,
            ("read_repository", "review_changes"),
            "DETERMINISTIC_SIMULATION",
        ),
        AgentIdentity(
            "researcher-1",
            AgentRole.RESEARCHER,
            ("read_repository",),
            "DETERMINISTIC_SIMULATION",
        ),
        AgentIdentity(
            "developer-1",
            AgentRole.DEVELOPER,
            ("read_repository", "write_repository", "run_tests"),
            "DETERMINISTIC_SIMULATION",
        ),
        AgentIdentity(
            "tester-1",
            AgentRole.TESTER,
            (
                "read_repository", "run_tests", "calculator_add",
                "calculator_subtract", "calculator_multiply",
                "calculator_divide", "calculator_power",
                "calculator_percentage", "calculator_classify_number",
            ),
            "DETERMINISTIC_SIMULATION",
        ),
        AgentIdentity(
            "reviewer-1",
            AgentRole.REVIEWER,
            (),
            "DETERMINISTIC_SIMULATION",
        ),
    )
    tasks = (
        AgentTask(
            "research-tests",
            "Investigate Calculator MCP regression coverage.",
            AgentRole.RESEARCHER,
            ("read_repository",),
            required_inputs={
                "source": "workflow_engine/examples.py:regression_analysis"
            },
            expected_outputs={
                "finding": "structured test-gap report",
                "source_reference": "repository source location",
            },
            acceptance_criteria=(
                "The coverage finding points to the existing regression workflow.",
            ),
            evidence_requirements=("source_reference",),
            approval_state=ApprovalState.APPROVED,
        ),
        AgentTask(
            "implement-tests",
            "Prepare a test-only validation plan for Calculator MCP regression.",
            AgentRole.DEVELOPER,
            (),
            dependencies=("research-tests",),
            required_inputs={
                "source": "workflow_engine/examples.py:regression_analysis"
            },
            expected_outputs={
                "implementation_plan": "test-only plan",
                "plan_scope": "declared test-only scope",
            },
            acceptance_criteria=("A test-only plan is scoped and evidence-backed.",),
            evidence_requirements=("plan_scope",),
            approval_state=ApprovalState.APPROVED,
        ),
        AgentTask(
            "independent-test",
            "Run the seven-case Calculator MCP regression workflow.",
            AgentRole.TESTER,
            (
                "read_repository", "run_tests", "calculator_add",
                "calculator_subtract", "calculator_multiply",
                "calculator_divide", "calculator_power",
                "calculator_percentage", "calculator_classify_number",
            ),
            dependencies=("implement-tests",),
            required_inputs={"source": "tests"},
            expected_outputs={
                "workflow_state": "Calculator workflow result",
                "tool_invocation_count": "number of MCP calls",
                "outputs": "seven regression case outputs",
            },
            acceptance_criteria=(
                "The seven-case Calculator MCP regression workflow succeeds.",
            ),
            evidence_requirements=("workflow_state", "tool_invocation_count"),
            approval_state=ApprovalState.APPROVED,
        ),
        AgentTask(
            "independent-review",
            "Verify regression evidence and declared simulation scope.",
            AgentRole.REVIEWER,
            (),
            dependencies=("independent-test",),
            required_inputs={"source": "independent-test output"},
            expected_outputs={
                "review": "evidence-based simulation review",
                "tests_passed": "regression success indicator",
                "scope_verified": "known simulation scope indicator",
                "test_report_verified": "returned evidence indicator",
            },
            acceptance_criteria=(
                "Returned regression evidence and simulation scope are verified.",
            ),
            evidence_requirements=("scope_verified", "test_report_verified"),
            approval_state=ApprovalState.APPROVED,
        ),
    )
    handoffs = (
        HandoffEnvelope(
            source_agent="researcher-1",
            destination_agent="developer-1",
            task_id="implement-tests",
            source_task_id="research-tests",
            objective="Prepare a test-only validation plan for Calculator MCP regression.",
            scope="existing Calculator MCP regression workflow",
            context={
                "finding": "Existing Calculator MCP regression workflow covers seven fixed operations.",
                "source_reference": "workflow_engine/examples.py:regression_analysis",
            },
            evidence_references=("finding", "source_reference"),
            decisions=("Keep production behavior unchanged.",),
            remaining_risks=("Patch-level SDK differences need revalidation.",),
            approval_state=ApprovalState.APPROVED,
            acceptance_criteria=(
                "A test-only plan is scoped and evidence-backed.",
            ),
        ),
        HandoffEnvelope(
            source_agent="developer-1",
            destination_agent="tester-1",
            task_id="independent-test",
            source_task_id="implement-tests",
            objective="Run the seven-case Calculator MCP regression workflow.",
            scope="existing Calculator MCP regression workflow",
            context={
                "implementation_plan": (
                    "Keep Calculator and MCP production code unchanged; "
                    "validate the existing cases identified by "
                    "workflow_engine/examples.py:regression_analysis."
                ),
                "plan_scope": "test-only; no code changes",
            },
            evidence_references=("implementation_plan", "plan_scope"),
            decisions=("Execute the existing seven-case Calculator MCP regression.",),
            remaining_risks=("No production behavior change is intended.",),
            approval_state=ApprovalState.APPROVED,
            acceptance_criteria=(
                "The seven-case Calculator MCP regression workflow succeeds.",
            ),
        ),
        HandoffEnvelope(
            source_agent="tester-1",
            destination_agent="reviewer-1",
            task_id="independent-review",
            source_task_id="independent-test",
            objective="Verify regression evidence and declared simulation scope.",
            scope="returned regression evidence and deterministic simulation scope",
            context={
                "workflow_state": "SUCCEEDED",
                "tool_invocation_count": 7,
            },
            evidence_references=("workflow_state", "tool_invocation_count"),
            decisions=("Review returned regression output, not a repository diff.",),
            remaining_risks=(
                "The deterministic adapter chain is not native agent execution or a repository-diff review.",
            ),
            approval_state=ApprovalState.APPROVED,
            acceptance_criteria=(
                "Returned regression evidence and simulation scope are verified.",
            ),
        ),
    )
    return agents, tasks, handoffs


async def run_calculator_mcp_improvement_pipeline(
    database_path: str | Path,
) -> OrchestrationResult:
    """Run four deterministic role adapters and the local MCP regression workflow."""
    from .examples import regression_analysis

    agents, tasks, handoffs = calculator_mcp_improvement_pipeline()
    assignments = {
        task.id: next(
            agent for agent in agents if agent.role == task.role
        )
        for task in tasks
    }

    async def role_adapter(
        task: AgentTask, context: TaskExecutionContext
    ) -> Mapping[str, object]:
        if task.role == AgentRole.RESEARCHER:
            return {
                "finding": "Existing Calculator MCP regression workflow covers seven fixed operations.",
                "source_reference": "workflow_engine/examples.py:regression_analysis",
            }
        if task.role == AgentRole.DEVELOPER:
            research = context.source_outputs["research-tests"]
            return {
                "implementation_plan": (
                    "Keep Calculator and MCP production code unchanged; "
                    f"validate the existing cases identified by {research['source_reference']}."
                ),
                "plan_scope": "test-only; no code changes",
            }
        if task.role == AgentRole.TESTER:
            workflow = regression_analysis()
            workflow = replace(
                workflow,
                id=f"{workflow.id}-{uuid.uuid4().hex}",
            )
            return await context.run_calculator_workflow(
                workflow, database_path
            )
        if task.role == AgentRole.REVIEWER:
            test_report = context.source_outputs["independent-test"]
            return {
                "review": (
                    "The seven-case regression evidence succeeded; review is limited "
                    "to the returned evidence and deterministic simulation scope."
                ),
                "tests_passed": (
                    test_report["workflow_state"] == "SUCCEEDED"
                    and test_report["tool_invocation_count"] == 7
                ),
                "scope_verified": (
                    context.agent.execution_mode == "DETERMINISTIC_SIMULATION"
                    and test_report["tool_invocation_count"] == 7
                ),
                "test_report_verified": (
                    test_report["workflow_state"] == "SUCCEEDED"
                    and test_report["tool_invocation_count"] == 7
                ),
                "tool_invocation_count": test_report["tool_invocation_count"],
            }
        raise OrchestrationError(f"no deterministic adapter for role {task.role.value}")

    return await BoundedParallelScheduler(max_concurrency=1).run(
        tasks,
        role_adapter,
        agent_assignments=assignments,
        handoffs=handoffs,
    )


async def compare_sequential_parallel(
    tasks: Iterable[AgentTask],
    runner: TaskRunner,
    *,
    agent_assignments: Mapping[str, AgentIdentity],
    max_concurrency: int = 4,
) -> tuple[float, float]:
    """Benchmark approved, independent simulation tasks.

    The runner is deliberately called twice, so it must be repeatable and
    side-effect-free. Every task must have an explicit deterministic-simulation
    identity in ``agent_assignments``.
    """
    items = validate_task_dependencies(tasks)
    if any(task.dependencies for task in items):
        raise OrchestrationError(
            "sequential/parallel comparison requires independent tasks"
        )
    assignments = dict(agent_assignments)
    task_ids = {task.id for task in items}
    if set(assignments) != task_ids:
        raise OrchestrationError(
            "agent assignments must contain exactly one identity per task"
        )
    for task in items:
        if task.approval_state != ApprovalState.APPROVED:
            raise OrchestrationError(
                f"task {task.id} requires approved status"
            )
        agent = assignments[task.id]
        CapabilityPolicy.validate_assignment(agent, task)
        if agent.execution_mode != "DETERMINISTIC_SIMULATION":
            raise OrchestrationError(
                "sequential/parallel comparison requires "
                "DETERMINISTIC_SIMULATION assignments"
            )

    conflicts = (
        ConflictDetector.detect_resource_conflicts(items)
        + ConflictDetector.detect_duplicate(items)
    )
    if conflicts:
        details = "; ".join(conflict.detail for conflict in conflicts)
        raise OrchestrationError(
            f"sequential/parallel comparison rejects detected conflicts: {details}"
        )

    started = time.monotonic()
    for task in items:
        output = await asyncio.wait_for(
            runner(task, TaskExecutionContext(task, assignments[task.id])),
            timeout=task.timeout_seconds,
        )
        _validate_task_output(task, output)
    sequential = time.monotonic() - started

    scheduler = BoundedParallelScheduler(max_concurrency=max_concurrency)
    result = await scheduler.run(
        items,
        runner,
        agent_assignments=assignments,
    )
    unsuccessful = tuple(
        execution
        for execution in result.executions
        if execution.status != ExecutionStatus.SUCCEEDED
    )
    if unsuccessful:
        statuses = ", ".join(
            f"{execution.task_id}={execution.status.value}"
            for execution in unsuccessful
        )
        raise OrchestrationError(
            "parallel comparison did not succeed for every task: " + statuses
        )
    return sequential, result.elapsed_seconds
