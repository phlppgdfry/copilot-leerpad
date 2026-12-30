"""Deterministic workflow graph validation and topological planning."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .contracts import ContractError, TOOL_OPERATIONS, Workflow


class PlanningError(ValueError):
    """A workflow graph is invalid or cannot be scheduled."""


@dataclass(frozen=True)
class WorkflowPlan:
    workflow_id: str
    plan_version: int
    ordered_step_ids: tuple[str, ...]
    definition_digest: str


def _references(value: object) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        if "$ref" in value and set(value) != {"$ref"}:
            raise PlanningError("a step reference object cannot contain other keys.")
        if set(value) == {"$ref"}:
            found.append(value["$ref"])
        else:
            for item in value.values():
                found.extend(_references(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_references(item))
    return found


def build_plan(workflow: Workflow) -> WorkflowPlan:
    """Validate workflow contracts and produce an immutable deterministic plan."""
    try:
        Workflow.from_dict(workflow.to_dict())
    except (ContractError, TypeError) as error:
        raise PlanningError(str(error)) from error

    steps = {step.id: step for step in workflow.steps}
    tasks = {task.id: task for task in workflow.tasks}
    if len(steps) != len(workflow.steps) or len(tasks) != len(workflow.tasks):
        raise PlanningError("workflow contains duplicate step or task IDs.")
    if len({handoff.id for handoff in workflow.handoffs}) != len(workflow.handoffs):
        raise PlanningError("workflow contains duplicate handoff IDs.")

    membership: dict[str, str] = {}
    for task in workflow.tasks:
        for step_id in task.step_ids:
            if step_id not in steps:
                raise PlanningError(f"task {task.id} references unknown step {step_id}.")
            if step_id in membership:
                raise PlanningError(f"step {step_id} belongs to multiple tasks.")
            membership[step_id] = task.id
    if set(membership) != set(steps):
        raise PlanningError("every step must belong to exactly one task.")

    for step in workflow.steps:
        if step.task_id not in tasks or membership.get(step.id) != step.task_id:
            raise PlanningError(f"step {step.id} has inconsistent task membership.")
        if step.action.name not in workflow.allowed_tools:
            raise PlanningError(
                f"step {step.id} action is outside the fixed allowlist or workflow scope."
            )
        if step.success_criteria.expected_operation != TOOL_OPERATIONS.get(
            step.action.name
        ):
            raise PlanningError(
                f"step {step.id} success criteria do not match its action."
            )
        for dependency in step.depends_on:
            if dependency not in steps:
                raise PlanningError(
                    f"step {step.id} depends on unknown step {dependency}."
                )
            if dependency == step.id:
                raise PlanningError(f"step {step.id} cannot depend on itself.")
        for reference in _references(step.action.arguments):
            source, output = reference.rsplit(".", 1)
            if source not in step.depends_on:
                raise PlanningError(
                    f"step {step.id} reference {reference} is not a direct dependency."
                )
            if output != "result":
                raise PlanningError("only the 'result' step output is supported.")
    for handoff in workflow.handoffs:
        if handoff.from_task not in tasks or handoff.to_task not in tasks:
            raise PlanningError(f"handoff {handoff.id} references an unknown task.")

    declaration_order = {step.id: index for index, step in enumerate(workflow.steps)}
    indegree = {step.id: len(step.depends_on) for step in workflow.steps}
    followers: dict[str, list[str]] = {step_id: [] for step_id in steps}
    for step in workflow.steps:
        for dependency in step.depends_on:
            followers[dependency].append(step.id)

    ready = [
        step.id for step in workflow.steps if indegree[step.id] == 0
    ]
    ordered: list[str] = []
    while ready:
        current = min(ready, key=declaration_order.__getitem__)
        ready.remove(current)
        ordered.append(current)
        for follower in followers[current]:
            indegree[follower] -= 1
            if indegree[follower] == 0:
                ready.append(follower)
    if len(ordered) != len(workflow.steps):
        raise PlanningError("workflow dependency graph contains a cycle.")
    digest = hashlib.sha256(workflow.to_json().encode("utf-8")).hexdigest()
    return WorkflowPlan(
        workflow.id, workflow.plan_version, tuple(ordered), digest
    )


def plan(workflow: Workflow) -> tuple[str, ...]:
    """Compatibility helper returning only the deterministic step order."""
    return build_plan(workflow).ordered_step_ids
