"""Bounded, resumable executor for validated Calculator MCP workflows."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .approvals import (
    ApprovalProvider,
    ApprovalReceipt,
    ApprovalRequest,
)
from .contracts import (
    Action,
    ContractError,
    FailureEvidence,
    ToolInvocationEvidence,
    Workflow,
    validate_json,
)
from .mcp import (
    MCPToolError,
    TOOL_ARGUMENTS,
    call_calculator_tool,
    validate_tool_call,
    validate_tool_result,
)
from .planner import PlanningError, build_plan
from .state import StepState, WorkflowState
from .store import SQLiteStore, StoreError


class RetryableError(RuntimeError):
    """An adapter may raise this only for a classified transient failure."""


ToolRunner = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
WaitFor = Callable[[Awaitable[Any], float], Awaitable[Any]]


@dataclass(frozen=True)
class ExecutionResult:
    workflow_id: str
    state: WorkflowState
    correlation_id: str
    outputs: dict[str, Any]
    error: str | None
    timeline: tuple[dict[str, Any], ...]
    metrics: dict[str, Any]
    failures: tuple[FailureEvidence, ...]
    invocations: tuple[ToolInvocationEvidence, ...]


def _receipt_dict(receipt: ApprovalReceipt) -> dict[str, Any]:
    return {
        "binding": receipt.binding,
        "decision": receipt.decision,
        "provider": receipt.provider,
        "receipt_id": receipt.receipt_id,
        "binding_digest": receipt.binding_digest,
        "simulated": receipt.simulated,
    }


def _receipt_from_dict(value: dict[str, Any]) -> ApprovalReceipt:
    expected = {
        "binding", "decision", "provider", "receipt_id", "binding_digest",
        "simulated",
    }
    if set(value) != expected:
        raise StoreError("persisted approval receipt has an invalid shape.")
    return ApprovalReceipt(**value)


def _resolve(value: Any, outputs: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        if set(value) == {"$ref"}:
            step_id, field = value["$ref"].rsplit(".", 1)
            if step_id not in outputs:
                raise StoreError(f"referenced output is unavailable: {step_id}")
            if field not in outputs[step_id]:
                raise StoreError(f"referenced output field is unavailable: {field}")
            return outputs[step_id][field]
        return {key: _resolve(item, outputs) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve(item, outputs) for item in value]
    return value


class WorkflowEngine:
    """Execute only the fixed tool registry, with injected timing for tests."""

    def __init__(
        self,
        store: SQLiteStore,
        *,
        tool_runner: ToolRunner = call_calculator_tool,
        approval_provider: ApprovalProvider | None = None,
        clock: Callable[[], float] = time.time,
        duration_clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        wait_for: WaitFor = asyncio.wait_for,
    ) -> None:
        self.store = store
        self.tool_runner = tool_runner
        self.approval_provider = approval_provider
        self.clock = clock
        self.duration_clock = duration_clock
        self.sleep = sleep
        self.wait_for = wait_for

    async def run(
        self, workflow: Workflow, *, correlation_id: str | None = None
    ) -> ExecutionResult:
        # Detach the run from caller-owned mutable dictionaries before hashing
        # or awaiting adapters.
        workflow = Workflow.from_json(workflow.to_json())
        workflow_plan = build_plan(workflow)
        order = workflow_plan.ordered_step_ids
        for step in workflow.steps:
            if step.action.name not in TOOL_ARGUMENTS:
                raise PlanningError(f"action is not in the fixed allowlist: {step.action.name}")
            probe = {
                name: (
                    1 if isinstance(value, dict) and set(value) == {"$ref"}
                    else value
                )
                for name, value in step.action.arguments.items()
            }
            validate_tool_call(step.action.name, probe)
        digest = workflow_plan.definition_digest
        correlation = correlation_id or hashlib.sha256(
            f"{workflow.id}:{digest}".encode()
        ).hexdigest()[:24]
        state, _ = self.store.create_or_recover(
            workflow, digest, correlation, self.clock()
        )
        if state in {
            WorkflowState.SUCCEEDED, WorkflowState.FAILED, WorkflowState.CANCELLED,
        }:
            return self._result(workflow.id, correlation, None)
        if state == WorkflowState.RUNNING:
            return self._result(workflow.id, correlation, "workflow is already active")
        if state == WorkflowState.WAITING_APPROVAL and self.approval_provider is None:
            return self._result(workflow.id, correlation, None)
        if state in {
            WorkflowState.PENDING, WorkflowState.RECOVERY_REQUIRED,
            WorkflowState.WAITING_APPROVAL,
        }:
            self.store.set_workflow_state(
                workflow.id, WorkflowState.RUNNING, self.clock()
            )

        outputs: dict[str, Any] = {}
        for step in workflow.steps:
            row = self.store.step(workflow.id, step.id)
            step_state = StepState(row["state"])
            if step_state == StepState.SUCCEEDED:
                outputs[step.id] = json.loads(row["output"])
        failed = bool(self.store.failures(workflow.id))
        try:
            for step_id in order:
                self.store.heartbeat(workflow.id, self.clock())
                step = next(item for item in workflow.steps if item.id == step_id)
                row = self.store.step(workflow.id, step.id)
                step_state = StepState(row["state"])
                if step_state == StepState.SUCCEEDED:
                    continue
                if step_state in {StepState.FAILED, StepState.CANCELLED}:
                    failed = True
                    if workflow.failure_policy == "fail_fast":
                        self.store.set_workflow_state(
                            workflow.id, WorkflowState.FAILED, self.clock()
                        )
                        return self._result(
                            workflow.id, correlation, "step previously failed"
                        )
                    continue
                failed_dependencies = [
                    dependency
                    for dependency in step.depends_on
                    if StepState(self.store.step(workflow.id, dependency)["state"])
                    != StepState.SUCCEEDED
                ]
                if failed_dependencies:
                    self.store.fail_step(
                        FailureEvidence(
                            workflow.id,
                            step.id,
                            "dependency_failed",
                            {"blocked_by": failed_dependencies},
                        ),
                        self.clock(),
                    )
                    failed = True
                    if workflow.failure_policy == "fail_fast":
                        self.store.set_workflow_state(
                            workflow.id, WorkflowState.FAILED, self.clock()
                        )
                        return self._result(
                            workflow.id, correlation, "dependency_failed"
                        )
                    continue

                arguments = _resolve(step.action.arguments, outputs)
                action = Action(step.action.name, arguments)
                validate_tool_call(action.name, action.arguments)
                if step.approval_scope is not None:
                    gate = await self._approval_gate(
                        workflow, step, action, digest, correlation, step_state
                    )
                    if gate == "pending":
                        return self._result(workflow.id, correlation, None)
                    if gate == "rejected":
                        self.store.fail_step(
                            FailureEvidence(
                                workflow.id, step.id, "approval_rejected"
                            ),
                            self.clock(),
                        )
                        failed = True
                        if workflow.failure_policy == "fail_fast":
                            self.store.set_workflow_state(
                                workflow.id, WorkflowState.FAILED, self.clock()
                            )
                            return self._result(
                                workflow.id, correlation, "approval_rejected"
                            )
                        continue
                    if StepState(self.store.step(workflow.id, step.id)["state"]) == (
                        StepState.WAITING_APPROVAL
                    ):
                        self.store.set_step_state(
                            workflow.id, step.id, StepState.RUNNING, self.clock(),
                            {"reason": "approval_verified"},
                        )
                    elif StepState(
                        self.store.step(workflow.id, step.id)["state"]
                    ) in {StepState.PENDING, StepState.RECOVERY_REQUIRED}:
                        if not self.store.claim_step(
                            workflow.id, step.id, self.clock()
                        ):
                            raise StoreError(f"could not claim step {step.id}.")
                else:
                    claimed = self.store.claim_step(
                        workflow.id, step.id, self.clock()
                    )
                    if not claimed:
                        continue

                current = self.store.step(workflow.id, step.id)
                if current["output"] is not None:
                    recovered_output = json.loads(current["output"])
                    if not step.success_criteria.matches(recovered_output):
                        self.store.fail_step(
                            FailureEvidence(
                                workflow.id,
                                step.id,
                                "expected_output_mismatch",
                                {
                                    "expected": step.success_criteria.to_dict(),
                                    "actual": recovered_output,
                                    "recovered": True,
                                },
                            ),
                            self.clock(),
                        )
                        failed = True
                        if workflow.failure_policy == "fail_fast":
                            self.store.set_workflow_state(
                                workflow.id, WorkflowState.FAILED, self.clock()
                            )
                            return self._result(
                                workflow.id,
                                correlation,
                                "expected_output_mismatch",
                            )
                        continue
                    outputs[step.id] = recovered_output
                    self.store.set_step_state(
                        workflow.id, step.id, StepState.SUCCEEDED, self.clock(),
                        {"recovered_output": True},
                    )
                    continue
                if StepState(current["state"]) != StepState.RUNNING:
                    claimed = self.store.claim_step(
                        workflow.id, step.id, self.clock()
                    )
                    if not claimed:
                        raise StoreError(f"could not claim step {step.id}.")

                result, failure_code = await self._execute_step(
                    workflow, step, arguments, digest
                )
                if result is None:
                    failed = True
                    if workflow.failure_policy == "fail_fast":
                        self.store.set_workflow_state(
                            workflow.id, WorkflowState.FAILED, self.clock()
                        )
                        return self._result(workflow.id, correlation, failure_code)
                    continue
                self.store.save_output(workflow.id, step.id, result, self.clock())
                self.store.set_step_state(
                    workflow.id, step.id, StepState.SUCCEEDED, self.clock(),
                    {"output_checksum": hashlib.sha256(
                        json.dumps(result, sort_keys=True).encode()
                    ).hexdigest()},
                )
                outputs[step.id] = result
        except asyncio.CancelledError:
            for step in workflow.steps:
                if StepState(self.store.step(workflow.id, step.id)["state"]) == (
                    StepState.RUNNING
                ):
                    self.store.set_step_state(
                        workflow.id, step.id, StepState.CANCELLED, self.clock(),
                        {"reason": "cooperative_cancellation"},
                    )
                    break
            current = WorkflowState(self.store.workflow(workflow.id)["state"])
            if current == WorkflowState.RUNNING:
                self.store.set_workflow_state(
                    workflow.id, WorkflowState.CANCELLED, self.clock()
                )
            raise
        final_state = WorkflowState.FAILED if failed else WorkflowState.SUCCEEDED
        self.store.set_workflow_state(workflow.id, final_state, self.clock())
        return self._result(
            workflow.id,
            correlation,
            "one_or_more_steps_failed" if failed else None,
        )

    async def _approval_gate(
        self, workflow: Workflow, step: Any, action: Action, digest: str,
        correlation_id: str, state: StepState,
    ) -> str:
        provider = self.approval_provider
        if provider is None:
            if state != StepState.WAITING_APPROVAL:
                self.store.set_step_state(
                    workflow.id, step.id, StepState.WAITING_APPROVAL, self.clock(),
                    {"reason": "approval_provider_unconfigured"},
                )
                current = WorkflowState(self.store.workflow(workflow.id)["state"])
                if current == WorkflowState.RUNNING:
                    self.store.set_workflow_state(
                        workflow.id, WorkflowState.WAITING_APPROVAL, self.clock()
                    )
            return "pending"

        request = ApprovalRequest(
            workflow.id, digest, workflow.plan_version, step.id, action,
            step.approval_scope or "",
        )
        stored = self.store.approval(workflow.id, step.id)
        if stored is None or stored.get("decision") == "pending":
            receipt = provider.request(request)
            self.store.save_approval(
                workflow.id, step.id, _receipt_dict(receipt), self.clock()
            )
        else:
            receipt = _receipt_from_dict(stored)
        if not provider.verify(request, receipt):
            return "rejected"
        if receipt.decision == "approved":
            return "approved"
        if receipt.decision == "rejected":
            return "rejected"
        current_step = StepState(self.store.step(workflow.id, step.id)["state"])
        if current_step != StepState.WAITING_APPROVAL:
            self.store.set_step_state(
                workflow.id, step.id, StepState.WAITING_APPROVAL, self.clock(),
                {"reason": "approval_pending", "correlation_id": correlation_id},
            )
        current_workflow = WorkflowState(self.store.workflow(workflow.id)["state"])
        if current_workflow == WorkflowState.RUNNING:
            self.store.set_workflow_state(
                workflow.id, WorkflowState.WAITING_APPROVAL, self.clock()
            )
        return "pending"

    async def _execute_step(
        self, workflow: Workflow, step: Any, arguments: dict[str, Any], digest: str
    ) -> tuple[dict[str, Any] | None, str | None]:
        attempts = self.store.attempts(workflow.id, step.id)
        active = next(
            (item for item in reversed(attempts) if item["outcome"] == "running"),
            None,
        )
        persisted_step = self.store.step(workflow.id, step.id)
        replay_success = (
            active is None
            and StepState(persisted_step["state"]) == StepState.RUNNING
            and StepState(self.store.workflow(workflow.id)["state"])
            == WorkflowState.RUNNING
            and attempts
            and attempts[-1]["outcome"] == "succeeded"
            and persisted_step["output"] is None
        )
        idempotency_key = hashlib.sha256(
            f"{workflow.id}:{digest}:{step.id}".encode()
        ).hexdigest()
        next_attempt = (
            active["attempt"]
            if active
            else attempts[-1]["attempt"]
            if replay_success
            else len(attempts) + 1
        )
        while next_attempt <= step.max_attempts:
            self.store.heartbeat(workflow.id, self.clock())
            started = self.duration_clock()
            invocation_id = self.store.begin_attempt(
                workflow.id,
                step.id,
                next_attempt,
                step.action.name,
                idempotency_key,
                self.clock(),
                replay_completed_success=replay_success,
            )
            try:
                raw_result = await self.wait_for(
                    self.tool_runner(step.action.name, arguments),
                    timeout=step.timeout_seconds,
                )
            except asyncio.CancelledError:
                duration = max(0.0, self.duration_clock() - started)
                self.store.finish_attempt(
                    workflow.id,
                    step.id,
                    next_attempt,
                    "interrupted",
                    self.clock(),
                    "Cancelled",
                    invocation_id=invocation_id,
                    duration_seconds=duration,
                    tool_outcome="cancelled",
                )
                raise
            except Exception as error:
                retry_class = (
                    "timeout"
                    if isinstance(error, TimeoutError)
                    else "transient_error"
                    if isinstance(error, RetryableError)
                    else None
                )
                transient = (
                    retry_class is not None
                    and retry_class in step.retry_policy.retryable_errors
                )
                outcome = "retryable_failure" if transient else "failure"
                error_code = (
                    "timeout"
                    if isinstance(error, TimeoutError)
                    else "transient_error"
                    if isinstance(error, RetryableError)
                    else "tool_failure"
                )
                duration = max(0.0, self.duration_clock() - started)
                self.store.finish_attempt(
                    workflow.id,
                    step.id,
                    next_attempt,
                    outcome,
                    self.clock(),
                    error_code,
                    invocation_id=invocation_id,
                    duration_seconds=duration,
                    tool_outcome=outcome,
                )
                if not transient or next_attempt >= step.retry_policy.max_attempts:
                    self.store.fail_step(
                        FailureEvidence(
                            workflow.id,
                            step.id,
                            error_code,
                            {"attempt": next_attempt},
                        ),
                        self.clock(),
                    )
                    return None, error_code
                delay = min(
                    30.0,
                    step.retry_policy.backoff_seconds * (2 ** (next_attempt - 1)),
                )
                if delay:
                    self.store.heartbeat(workflow.id, self.clock())
                    await self.sleep(delay)
                next_attempt += 1
                continue

            try:
                result = validate_json(raw_result)
                if (
                    not isinstance(result, dict)
                    or set(result) != {"operation", "result"}
                    or not isinstance(result["operation"], str)
                    or type(result["result"]) not in (int, float, str)
                ):
                    raise ContractError("tool returned an invalid result shape.")
                result = validate_tool_result(step.action.name, result)
            except (ContractError, MCPToolError):
                duration = max(0.0, self.duration_clock() - started)
                self.store.finish_attempt(
                    workflow.id,
                    step.id,
                    next_attempt,
                    "failure",
                    self.clock(),
                    "invalid_tool_result",
                    invocation_id=invocation_id,
                    duration_seconds=duration,
                    tool_outcome="succeeded",
                )
                self.store.fail_step(
                    FailureEvidence(
                        workflow.id,
                        step.id,
                        "invalid_tool_result",
                        {"attempt": next_attempt},
                    ),
                    self.clock(),
                )
                return None, "invalid_tool_result"

            if not step.success_criteria.matches(result):
                duration = max(0.0, self.duration_clock() - started)
                self.store.finish_attempt(
                    workflow.id,
                    step.id,
                    next_attempt,
                    "failure",
                    self.clock(),
                    "ExpectedOutputMismatch",
                    invocation_id=invocation_id,
                    duration_seconds=duration,
                    tool_outcome="succeeded",
                )
                self.store.fail_step(
                    FailureEvidence(
                        workflow.id,
                        step.id,
                        "expected_output_mismatch",
                        {
                            "expected": step.success_criteria.to_dict(),
                            "actual": result,
                        },
                    ),
                    self.clock(),
                )
                return None, "expected_output_mismatch"

            duration = max(0.0, self.duration_clock() - started)
            self.store.finish_attempt(
                workflow.id,
                step.id,
                next_attempt,
                "succeeded",
                self.clock(),
                invocation_id=invocation_id,
                duration_seconds=duration,
            )
            return result, None
        self.store.fail_step(
            FailureEvidence(
                workflow.id, step.id, "attempt_limit_exhausted",
                {"attempt": step.retry_policy.max_attempts},
            ),
            self.clock(),
        )
        return None, "attempt_limit_exhausted"

    def _result(
        self, workflow_id: str, correlation_id: str, error: str | None
    ) -> ExecutionResult:
        workflow = self.store.workflow(workflow_id)
        outputs = {}
        rows = self.store.connection.execute(
            "SELECT id FROM steps WHERE workflow_id=?", (workflow_id,)
        ).fetchall()
        for row in rows:
            step = self.store.step(workflow_id, row["id"])
            if step["output"] is not None:
                outputs[row["id"]] = json.loads(step["output"])
        return ExecutionResult(
            workflow_id=workflow_id,
            state=WorkflowState(workflow["state"]),
            correlation_id=workflow["correlation_id"] or correlation_id,
            outputs=outputs,
            error=error,
            timeline=tuple(self.store.timeline(workflow_id)),
            metrics=self.store.metrics(workflow_id),
            failures=tuple(self.store.failures(workflow_id)),
            invocations=self.store.tool_invocations(workflow_id),
        )
