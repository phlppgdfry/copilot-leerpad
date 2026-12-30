"""Strict JSON-only, versioned workflow contracts."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

CONTRACT_VERSION = 3
MAX_DOCUMENT_BYTES = 64 * 1024
CALCULATOR_TOOL_NAMES = (
    "calculator_add",
    "calculator_subtract",
    "calculator_multiply",
    "calculator_divide",
    "calculator_power",
    "calculator_percentage",
    "calculator_classify_number",
)
TOOL_OPERATIONS = {
    "calculator_add": "add",
    "calculator_subtract": "subtract",
    "calculator_multiply": "multiply",
    "calculator_divide": "divide",
    "calculator_power": "power",
    "calculator_percentage": "percentage",
    "calculator_classify_number": "classify_number",
}
EVIDENCE_REQUIREMENTS = {
    "workflow_transitions",
    "step_transitions",
    "tool_attempts",
    "tool_invocations",
    "step_outputs",
    "failure_records",
}
APPROVAL_STATUSES = {"PENDING", "APPROVED", "REJECTED", "BLOCKED"}
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_SECRET_SHAPED = re.compile(
    r"(?i)(?:\b(?:api[_-]?key|access[_-]?token|password|client[_-]?secret)"
    r"\s*[:=]\s*\S{8,}|"
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})|"
    r"\bAKIA[0-9A-Z]{16}\b|"
    r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,})"
)


class ContractError(ValueError):
    """A workflow document is malformed or outside the supported bounds."""


@dataclass(frozen=True)
class RetryPolicy:
    """Typed, bounded retry rules; only these named transient classes are retried."""

    max_attempts: int = 1
    backoff_seconds: float = 0.0
    retryable_errors: tuple[str, ...] = ("transient_error", "timeout")

    def __post_init__(self) -> None:
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 5:
            raise ContractError("retry max_attempts must be an integer from 1 to 5.")
        if (
            type(self.backoff_seconds) not in (int, float)
            or not math.isfinite(self.backoff_seconds)
            or not 0 <= self.backoff_seconds <= 30
        ):
            raise ContractError("retry backoff_seconds must be from 0 to 30.")
        if (
            not isinstance(self.retryable_errors, tuple)
            or not self.retryable_errors
            or any(not isinstance(value, str) for value in self.retryable_errors)
            or not set(self.retryable_errors) <= {"transient_error", "timeout"}
            or len(set(self.retryable_errors)) != len(self.retryable_errors)
        ):
            raise ContractError("retryable_errors contains an unsupported class.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_attempts": self.max_attempts,
            "backoff_seconds": self.backoff_seconds,
            "retryable_errors": list(self.retryable_errors),
        }


@dataclass(frozen=True)
class SuccessCriteria:
    """Expected Calculator structured result and optional absolute float tolerance."""

    expected_operation: str
    expected_result: int | float | str
    absolute_tolerance: float = 0.0

    def __post_init__(self) -> None:
        if (
            not isinstance(self.expected_operation, str)
            or self.expected_operation not in set(TOOL_OPERATIONS.values())
        ):
            raise ContractError("success criteria operation is not supported.")
        if type(self.expected_result) not in (int, float, str):
            raise ContractError("expected_result must be a strict number or string.")
        validate_json(self.expected_result)
        if (
            type(self.absolute_tolerance) not in (int, float)
            or not math.isfinite(self.absolute_tolerance)
            or not 0 <= self.absolute_tolerance <= 1e-6
        ):
            raise ContractError("absolute_tolerance must be between 0 and 1e-6.")
        if self.expected_operation == "classify_number":
            if (
                type(self.expected_result) is not str
                or self.expected_result not in {"positive", "negative", "zero"}
                or self.absolute_tolerance != 0
            ):
                raise ContractError("classifier success criteria are invalid.")
        elif type(self.expected_result) not in (int, float):
            raise ContractError("arithmetic success criteria must be numeric.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "expected_operation": self.expected_operation,
            "expected_result": self.expected_result,
            "absolute_tolerance": self.absolute_tolerance,
        }

    def matches(self, actual: object) -> bool:
        if not isinstance(actual, dict) or set(actual) != {"operation", "result"}:
            return False
        if actual["operation"] != self.expected_operation:
            return False
        value = actual["result"]
        if type(self.expected_result) is str:
            return type(value) is str and value == self.expected_result
        if type(value) not in (int, float):
            return False
        if value == self.expected_result:
            return True
        try:
            return math.isclose(
                value,
                self.expected_result,
                rel_tol=0.0,
                abs_tol=float(self.absolute_tolerance),
            )
        except OverflowError:
            return False


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ContractError(f"{label} must be a 1-64 character identifier.")
    return value


def _criteria(values: object, label: str, *, required: bool) -> None:
    if not isinstance(values, tuple) or len(values) > 50:
        raise ContractError(f"{label} must be a bounded tuple of strings.")
    if required and not values:
        raise ContractError(f"{label} must contain at least one criterion.")
    for value in values:
        if not isinstance(value, str) or not 1 <= len(value) <= 512:
            raise ContractError(f"{label} items must contain 1-512 characters.")
        validate_json(value)


def _json_value(value: Any, *, depth: int = 0) -> Any:
    if depth > 16:
        raise ContractError("JSON values may be at most 16 levels deep.")
    if value is None or type(value) in (str, bool, int):
        if isinstance(value, str):
            if len(value) > 4096:
                raise ContractError("JSON strings may be at most 4096 characters.")
            if _SECRET_SHAPED.search(value):
                raise ContractError("secret-shaped values are not accepted.")
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise ContractError("JSON numbers must be finite.")
        return value
    if type(value) is list:
        if len(value) > 100:
            raise ContractError("JSON arrays may contain at most 100 values.")
        return [_json_value(item, depth=depth + 1) for item in value]
    if type(value) is dict:
        if len(value) > 100 or any(type(key) is not str for key in value):
            raise ContractError("JSON objects require at most 100 string keys.")
        if "$ref" in value and set(value) != {"$ref"}:
            raise ContractError("a step reference object cannot contain other keys.")
        if set(value) == {"$ref"}:
            reference = value["$ref"]
            if not isinstance(reference, str) or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.result",
                reference,
            ):
                raise ContractError("Step references must use 'step_id.result'.")
        return {
            key: _json_value(item, depth=depth + 1)
            for key, item in value.items()
        }
    raise ContractError(f"Value of type {type(value).__name__} is not JSON.")


def validate_json(value: Any) -> Any:
    """Validate and copy a bounded JSON value (references remain inert data)."""
    result = _json_value(value)
    encoded = json.dumps(result, allow_nan=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise ContractError("JSON document exceeds 64 KiB.")
    return result


@dataclass(frozen=True)
class Action:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _identifier(self.name, "action name")
        if not isinstance(self.arguments, dict):
            raise ContractError("action arguments must be a JSON object.")
        validate_json(self.arguments)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "arguments": validate_json(self.arguments)}


@dataclass(frozen=True)
class FailureEvidence:
    workflow_id: str
    step_id: str
    code: str
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _identifier(self.workflow_id, "failure workflow id")
        _identifier(self.step_id, "failure step id")
        _identifier(self.code, "failure code")
        validate_json(self.details)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "step_id": self.step_id,
            "code": self.code,
            "details": validate_json(self.details),
        }


@dataclass(frozen=True)
class ToolInvocationEvidence:
    workflow_id: str
    invocation_id: int
    step_id: str
    attempt: int
    tool_id: str
    idempotency_key: str
    started_at: float
    finished_at: float | None
    duration_seconds: float | None
    outcome: str

    def __post_init__(self) -> None:
        _identifier(self.workflow_id, "invocation workflow id")
        _identifier(self.step_id, "invocation step id")
        if self.tool_id not in CALCULATOR_TOOL_NAMES:
            raise ContractError("tool invocation is not allowlisted.")
        if type(self.invocation_id) is not int or self.invocation_id < 1:
            raise ContractError("invocation_id must be positive.")
        if type(self.attempt) is not int or not 1 <= self.attempt <= 5:
            raise ContractError("invocation attempt must be from 1 to 5.")
        if not re.fullmatch(r"[a-f0-9]{64}", self.idempotency_key):
            raise ContractError("invocation idempotency key must be a SHA-256 digest.")
        if type(self.started_at) not in (int, float) or not math.isfinite(self.started_at):
            raise ContractError("invocation start time must be finite.")
        if self.finished_at is not None and (
            type(self.finished_at) not in (int, float)
            or not math.isfinite(self.finished_at)
        ):
            raise ContractError("invocation finish time must be finite.")
        if self.duration_seconds is not None and (
            type(self.duration_seconds) not in (int, float)
            or not math.isfinite(self.duration_seconds)
            or self.duration_seconds < 0
        ):
            raise ContractError("invocation duration must be finite and nonnegative.")
        if self.outcome not in {
            "running", "succeeded", "failure", "retryable_failure", "cancelled"
        }:
            raise ContractError("invocation outcome is not recognized.")
        if (self.outcome == "running") != (self.finished_at is None):
            raise ContractError("invocation completion data is inconsistent.")
        if (self.outcome == "running") != (self.duration_seconds is None):
            raise ContractError("invocation duration data is inconsistent.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "invocation_id": self.invocation_id,
            "step_id": self.step_id,
            "attempt": self.attempt,
            "tool_id": self.tool_id,
            "idempotency_key": self.idempotency_key,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": self.duration_seconds,
            "outcome": self.outcome,
        }


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    step_ids: tuple[str, ...]
    role: str = "worker"
    acceptance_criteria: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _identifier(self.id, "task id")
        if not isinstance(self.title, str) or not self.title or len(self.title) > 256:
            raise ContractError("task title must contain 1-256 characters.")
        validate_json(self.title)
        if not isinstance(self.role, str) or not 1 <= len(self.role) <= 64:
            raise ContractError("task role must contain 1-64 characters.")
        validate_json(self.role)
        if not isinstance(self.step_ids, tuple) or not self.step_ids or len(self.step_ids) > 100:
            raise ContractError("task step_ids must contain 1-100 identifiers.")
        _criteria(self.acceptance_criteria, "task acceptance_criteria", required=True)
        for step_id in self.step_ids:
            _identifier(step_id, "step id")
        if len(set(self.step_ids)) != len(self.step_ids):
            raise ContractError("task step_ids must be unique.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "step_ids": list(self.step_ids),
            "role": self.role,
            "acceptance_criteria": list(self.acceptance_criteria),
        }


@dataclass(frozen=True)
class Step:
    id: str
    task_id: str
    action: Action
    depends_on: tuple[str, ...] = ()
    max_attempts: int = 1
    backoff_seconds: float = 0.0
    timeout_seconds: float = 10.0
    approval_scope: str | None = None
    success_criteria: SuccessCriteria | None = None
    retryable_errors: tuple[str, ...] = ("transient_error", "timeout")

    def __post_init__(self) -> None:
        _identifier(self.id, "step id")
        _identifier(self.task_id, "task id")
        if not isinstance(self.action, Action):
            raise ContractError("step action must be an Action model.")
        if not isinstance(self.depends_on, tuple):
            raise ContractError("step dependencies must be a tuple of identifiers.")
        for dependency in self.depends_on:
            _identifier(dependency, "dependency id")
        if len(self.depends_on) > 100 or len(set(self.depends_on)) != len(
            self.depends_on
        ):
            raise ContractError("step dependencies must be unique and bounded.")
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 5:
            raise ContractError("max_attempts must be an integer from 1 to 5.")
        if (
            type(self.backoff_seconds) not in (float, int)
            or not math.isfinite(self.backoff_seconds)
            or not 0 <= self.backoff_seconds <= 30
        ):
            raise ContractError("backoff_seconds must be from 0 to 30.")
        if (
            type(self.timeout_seconds) not in (float, int)
            or not math.isfinite(self.timeout_seconds)
            or not 0 < self.timeout_seconds <= 60
        ):
            raise ContractError("timeout_seconds must be greater than 0 to 60.")
        if self.approval_scope is not None and (
            not isinstance(self.approval_scope, str)
            or not 1 <= len(self.approval_scope) <= 128
        ):
            raise ContractError("approval_scope must contain 1-128 characters.")
        if self.approval_scope is not None:
            validate_json(self.approval_scope)
        if not isinstance(self.success_criteria, SuccessCriteria):
            raise ContractError("each step requires explicit success_criteria.")

    @property
    def retry_policy(self) -> RetryPolicy:
        return RetryPolicy(
            self.max_attempts, self.backoff_seconds, self.retryable_errors
        )

    def to_dict(self) -> dict[str, Any]:
        result = {
            "id": self.id,
            "task_id": self.task_id,
            "action": self.action.to_dict(),
            "depends_on": list(self.depends_on),
            "retry_policy": self.retry_policy.to_dict(),
            "timeout_seconds": self.timeout_seconds,
            "success_criteria": self.success_criteria.to_dict(),
        }
        if self.approval_scope is not None:
            result["approval_scope"] = self.approval_scope
        return result


@dataclass(frozen=True)
class Handoff:
    id: str
    from_task: str
    to_task: str
    objective: str
    context: dict[str, Any] = field(default_factory=dict)
    inputs: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    evidence: tuple[Evidence, ...] = ()
    allowed_capabilities: tuple[str, ...] = ()
    acceptance_criteria: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    approval_status: str = "PENDING"

    def __post_init__(self) -> None:
        _identifier(self.id, "handoff id")
        _identifier(self.from_task, "from_task")
        _identifier(self.to_task, "to_task")
        if self.from_task == self.to_task:
            raise ContractError("a handoff must connect different tasks.")
        if (
            not isinstance(self.objective, str)
            or not self.objective.strip()
            or len(self.objective) > 512
        ):
            raise ContractError("handoff objective must contain 1-512 characters.")
        if not isinstance(self.context, dict):
            raise ContractError("handoff context must be a JSON object.")
        if not isinstance(self.inputs, dict) or not isinstance(self.outputs, dict):
            raise ContractError("handoff inputs and outputs must be JSON objects.")
        validate_json(self.context)
        validate_json(self.inputs)
        validate_json(self.outputs)
        if (
            not isinstance(self.evidence, tuple)
            or len(self.evidence) > 100
            or any(not isinstance(item, Evidence) for item in self.evidence)
        ):
            raise ContractError("handoff evidence must contain Evidence models.")
        if (
            not isinstance(self.allowed_capabilities, tuple)
            or len(self.allowed_capabilities) > len(CALCULATOR_TOOL_NAMES)
            or any(not isinstance(value, str) for value in self.allowed_capabilities)
            or not set(self.allowed_capabilities) <= set(CALCULATOR_TOOL_NAMES)
            or len(set(self.allowed_capabilities)) != len(self.allowed_capabilities)
        ):
            raise ContractError("handoff capabilities must use the fixed tool allowlist.")
        _criteria(self.acceptance_criteria, "handoff acceptance_criteria", required=True)
        _criteria(self.blockers, "handoff blockers", required=False)
        if not isinstance(self.approval_status, str) or self.approval_status not in APPROVAL_STATUSES:
            raise ContractError("handoff approval_status is not recognized.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "from_task": self.from_task,
            "to_task": self.to_task,
            "objective": self.objective,
            "context": validate_json(self.context),
            "inputs": validate_json(self.inputs),
            "outputs": validate_json(self.outputs),
            "evidence": [item.to_dict() for item in self.evidence],
            "allowed_capabilities": list(self.allowed_capabilities),
            "acceptance_criteria": list(self.acceptance_criteria),
            "blockers": list(self.blockers),
            "approval_status": self.approval_status,
        }


@dataclass(frozen=True)
class Evidence:
    kind: str
    subject: str
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or not 1 <= len(self.kind) <= 64:
            raise ContractError("evidence kind must contain 1-64 characters.")
        _identifier(self.subject, "evidence subject")
        if not isinstance(self.details, dict):
            raise ContractError("evidence details must be a JSON object.")
        validate_json(self.details)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "subject": self.subject,
            "details": validate_json(self.details),
        }


@dataclass(frozen=True)
class Workflow:
    id: str
    steps: tuple[Step, ...]
    tasks: tuple[Task, ...] = ()
    handoffs: tuple[Handoff, ...] = ()
    contract_version: int = CONTRACT_VERSION
    plan_version: int = 1
    objective: str = ""
    scope: str = ""
    allowed_tools: tuple[str, ...] = ()
    evidence_requirements: tuple[str, ...] = ()
    failure_policy: str = "fail_fast"

    def __post_init__(self) -> None:
        _identifier(self.id, "workflow id")
        if type(self.contract_version) is not int or self.contract_version != CONTRACT_VERSION:
            raise ContractError(f"unsupported contract_version {self.contract_version}.")
        if type(self.plan_version) is not int or self.plan_version < 1:
            raise ContractError("plan_version must be a positive integer.")
        if (
            not isinstance(self.objective, str)
            or not self.objective.strip()
            or len(self.objective) > 512
        ):
            raise ContractError("workflow objective must contain 1-512 characters.")
        if not isinstance(self.scope, str) or not 1 <= len(self.scope) <= 256:
            raise ContractError("workflow scope must contain 1-256 characters.")
        validate_json(self.objective)
        validate_json(self.scope)
        if (
            not isinstance(self.allowed_tools, tuple)
            or not self.allowed_tools
            or any(not isinstance(value, str) for value in self.allowed_tools)
            or not set(self.allowed_tools) <= set(CALCULATOR_TOOL_NAMES)
            or len(set(self.allowed_tools)) != len(self.allowed_tools)
        ):
            raise ContractError("allowed_tools must be a unique fixed Calculator subset.")
        if (
            not isinstance(self.evidence_requirements, tuple)
            or not self.evidence_requirements
            or any(not isinstance(value, str) for value in self.evidence_requirements)
            or not set(self.evidence_requirements) <= EVIDENCE_REQUIREMENTS
            or len(set(self.evidence_requirements)) != len(self.evidence_requirements)
        ):
            raise ContractError("evidence_requirements contains an unsupported value.")
        if not isinstance(self.failure_policy, str) or self.failure_policy not in {
            "fail_fast", "continue_independent"
        }:
            raise ContractError("failure_policy is not recognized.")
        if not isinstance(self.steps, tuple) or not self.steps or len(self.steps) > 100:
            raise ContractError("workflow must contain 1-100 steps.")
        if not isinstance(self.tasks, tuple) or not self.tasks:
            raise ContractError("workflow must contain at least one task.")
        if not isinstance(self.handoffs, tuple) or len(self.handoffs) > 100:
            raise ContractError("workflow handoffs must be a bounded array.")
        if any(not isinstance(step, Step) for step in self.steps):
            raise ContractError("workflow steps must be Step models.")
        if any(not isinstance(task, Task) for task in self.tasks):
            raise ContractError("workflow tasks must be Task models.")
        if any(not isinstance(handoff, Handoff) for handoff in self.handoffs):
            raise ContractError("workflow handoffs must be Handoff models.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract_version": self.contract_version,
            "plan_version": self.plan_version,
            "id": self.id,
            "objective": self.objective,
            "scope": self.scope,
            "allowed_tools": list(self.allowed_tools),
            "evidence_requirements": list(self.evidence_requirements),
            "failure_policy": self.failure_policy,
            "tasks": [task.to_dict() for task in self.tasks],
            "steps": [step.to_dict() for step in self.steps],
            "handoffs": [handoff.to_dict() for handoff in self.handoffs],
        }

    def to_json(self) -> str:
        document = self.to_dict()
        validate_json(document)
        return json.dumps(
            document, sort_keys=True, separators=(",", ":"), allow_nan=False
        )

    @classmethod
    def from_dict(cls, data: object) -> Workflow:
        if not isinstance(data, dict):
            raise ContractError("workflow must be a JSON object.")
        expected = {
            "contract_version",
            "plan_version",
            "id",
            "objective",
            "scope",
            "allowed_tools",
            "evidence_requirements",
            "failure_policy",
            "tasks",
            "steps",
            "handoffs",
        }
        if set(data) != expected:
            raise ContractError("workflow has missing or unknown fields.")
        for collection in (
            "tasks", "steps", "handoffs", "allowed_tools", "evidence_requirements"
        ):
            if not isinstance(data[collection], list):
                raise ContractError(f"workflow {collection} must be an array.")

        def exact_fields(
            value: object, keys: set[str], label: str, optional: set[str] | None = None
        ) -> dict[str, Any]:
            optional = optional or set()
            if not isinstance(value, dict) or set(value) - keys:
                raise ContractError(f"{label} has unknown fields or is not an object.")
            if (keys - optional) - value.keys():
                raise ContractError(f"{label} is missing required fields.")
            return value

        tasks = []
        for raw in data["tasks"]:
            item = exact_fields(
                raw,
                {"id", "title", "step_ids", "role", "acceptance_criteria"},
                "task",
            )
            if not isinstance(item["step_ids"], list):
                raise ContractError("task step_ids must be an array.")
            if not isinstance(item["acceptance_criteria"], list):
                raise ContractError("task acceptance_criteria must be an array.")
            tasks.append(
                Task(
                    item["id"], item["title"], tuple(item["step_ids"]),
                    item["role"], tuple(item["acceptance_criteria"]),
                )
            )
        steps = []
        for raw in data["steps"]:
            item = exact_fields(
                raw,
                {
                    "id", "task_id", "action", "depends_on", "timeout_seconds",
                    "approval_scope", "retry_policy", "success_criteria",
                },
                "step",
                optional={"approval_scope"},
            )
            action_raw = exact_fields(
                item["action"], {"name", "arguments"}, "action"
            )
            if not isinstance(item["depends_on"], list):
                raise ContractError("step depends_on must be an array.")
            retry_raw = exact_fields(
                item["retry_policy"],
                {"max_attempts", "backoff_seconds", "retryable_errors"},
                "retry_policy",
            )
            if not isinstance(retry_raw["retryable_errors"], list):
                raise ContractError("retryable_errors must be an array.")
            criteria_raw = exact_fields(
                item["success_criteria"],
                {"expected_operation", "expected_result", "absolute_tolerance"},
                "success_criteria",
            )
            if "approval_scope" in item and not isinstance(
                item["approval_scope"], str
            ):
                raise ContractError("approval_scope must be a string when provided.")
            # approval_scope is optional, but unknown keys remain forbidden.
            steps.append(
                Step(
                    item["id"],
                    item["task_id"],
                    Action(action_raw["name"], item["action"]["arguments"]),
                    tuple(item["depends_on"]),
                    retry_raw["max_attempts"],
                    retry_raw["backoff_seconds"],
                    item["timeout_seconds"],
                    item.get("approval_scope"),
                    SuccessCriteria(
                        criteria_raw["expected_operation"],
                        criteria_raw["expected_result"],
                        criteria_raw["absolute_tolerance"],
                    ),
                    tuple(retry_raw["retryable_errors"]),
                )
            )
        handoffs = []
        for raw in data["handoffs"]:
            item = exact_fields(
                raw,
                {
                    "id", "from_task", "to_task", "objective", "context", "inputs", "outputs",
                    "evidence", "allowed_capabilities", "acceptance_criteria",
                    "blockers", "approval_status",
                },
                "handoff",
            )
            for field_name in (
                "evidence", "allowed_capabilities", "acceptance_criteria", "blockers"
            ):
                if not isinstance(item[field_name], list):
                    raise ContractError(f"handoff {field_name} must be an array.")
            evidence = []
            for raw_evidence in item["evidence"]:
                evidence_item = exact_fields(
                    raw_evidence, {"kind", "subject", "details"}, "evidence"
                )
                evidence.append(
                    Evidence(
                        evidence_item["kind"],
                        evidence_item["subject"],
                        evidence_item["details"],
                    )
                )
            handoffs.append(
                Handoff(
                    item["id"], item["from_task"], item["to_task"], item["objective"],
                    item["context"], item["inputs"], item["outputs"], tuple(evidence),
                    tuple(item["allowed_capabilities"]),
                    tuple(item["acceptance_criteria"]), tuple(item["blockers"]),
                    item["approval_status"],
                )
            )
        result = cls(
            data["id"],
            tuple(steps),
            tuple(tasks),
            tuple(handoffs),
            data["contract_version"],
            data["plan_version"],
            data["objective"],
            data["scope"],
            tuple(data["allowed_tools"]),
            tuple(data["evidence_requirements"]),
            data["failure_policy"],
        )
        validate_json(result.to_dict())
        return result

    @classmethod
    def from_json(cls, document: str) -> Workflow:
        if not isinstance(document, str):
            raise ContractError("workflow JSON must be at most 64 KiB.")
        try:
            document_size = len(document.encode("utf-8"))
        except UnicodeEncodeError as error:
            raise ContractError("workflow JSON must be valid UTF-8 text.") from error
        if document_size > MAX_DOCUMENT_BYTES:
            raise ContractError("workflow JSON must be at most 64 KiB.")
        try:
            def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
                result: dict[str, Any] = {}
                for key, value in pairs:
                    if key in result:
                        raise ContractError(f"duplicate JSON object key: {key}")
                    result[key] = value
                return result

            def reject_constant(token: str) -> None:
                raise ContractError(f"invalid JSON numeric constant {token}.")

            value = json.loads(
                document,
                parse_constant=reject_constant,
                object_pairs_hook=unique_object,
            )
        except json.JSONDecodeError as error:
            raise ContractError("workflow is not valid JSON.") from error
        return cls.from_dict(value)
