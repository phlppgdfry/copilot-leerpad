"""Workflow and step finite-state machines with centralized transition rules."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from .contracts import validate_json


class WorkflowState(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"


class StepState(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"


class InvalidTransition(ValueError):
    """Raised when a requested state change is not allowed."""


@dataclass(frozen=True)
class TransitionEvidence:
    entity_type: str
    entity_id: str
    from_state: str
    to_state: str
    occurred_at: float
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.entity_type, str) or self.entity_type not in {
            "workflow", "step"
        }:
            raise ValueError("transition evidence entity_type must be workflow or step.")
        if not isinstance(self.entity_id, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", self.entity_id
        ):
            raise ValueError("transition evidence entity_id is invalid.")
        enum_type = WorkflowState if self.entity_type == "workflow" else StepState
        try:
            current = enum_type(self.from_state)
            transition(current, self.to_state)
        except (TypeError, ValueError, InvalidTransition) as error:
            raise ValueError("transition evidence states are invalid.") from error
        if (
            type(self.occurred_at) not in (int, float)
            or not math.isfinite(self.occurred_at)
        ):
            raise ValueError("transition evidence timestamp must be finite.")
        if not isinstance(self.details, dict):
            raise ValueError("transition evidence details must be an object.")
        validate_json(self.details)

    def to_dict(self) -> dict[str, Any]:
        return validate_json(
            {
                "entity_type": self.entity_type,
                "entity_id": self.entity_id,
                "from": self.from_state,
                "to": self.to_state,
                "at": self.occurred_at,
                "details": self.details,
            }
        )


WORKFLOW_TRANSITIONS = {
    WorkflowState.PENDING: {WorkflowState.RUNNING, WorkflowState.CANCELLED},
    WorkflowState.RUNNING: {
        WorkflowState.WAITING_APPROVAL,
        WorkflowState.SUCCEEDED,
        WorkflowState.FAILED,
        WorkflowState.CANCELLED,
        WorkflowState.RECOVERY_REQUIRED,
    },
    WorkflowState.WAITING_APPROVAL: {
        WorkflowState.RUNNING,
        WorkflowState.FAILED,
        WorkflowState.CANCELLED,
    },
    WorkflowState.RECOVERY_REQUIRED: {
        WorkflowState.RUNNING,
        WorkflowState.WAITING_APPROVAL,
        WorkflowState.FAILED,
        WorkflowState.CANCELLED,
    },
    WorkflowState.SUCCEEDED: set(),
    WorkflowState.FAILED: set(),
    WorkflowState.CANCELLED: set(),
}

STEP_TRANSITIONS = {
    StepState.PENDING: {
        StepState.RUNNING,
        StepState.WAITING_APPROVAL,
        StepState.FAILED,
        StepState.CANCELLED,
    },
    StepState.RUNNING: {
        StepState.PENDING,
        StepState.SUCCEEDED,
        StepState.FAILED,
        StepState.CANCELLED,
        StepState.RECOVERY_REQUIRED,
    },
    StepState.WAITING_APPROVAL: {
        StepState.RUNNING,
        StepState.FAILED,
        StepState.CANCELLED,
    },
    StepState.RECOVERY_REQUIRED: {
        StepState.RUNNING,
        StepState.WAITING_APPROVAL,
        StepState.FAILED,
        StepState.CANCELLED,
    },
    StepState.SUCCEEDED: set(),
    StepState.FAILED: set(),
    StepState.CANCELLED: set(),
}


def transition(current: WorkflowState | StepState, target: str):
    """Return the target enum only when the centralized FSM permits it."""
    enum_type = type(current)
    try:
        next_state = enum_type(target)
    except ValueError as error:
        raise InvalidTransition(f"unknown {enum_type.__name__}: {target}") from error
    transitions = (
        WORKFLOW_TRANSITIONS
        if enum_type is WorkflowState
        else STEP_TRANSITIONS
    )
    if next_state not in transitions[current]:
        raise InvalidTransition(f"transition {current} -> {next_state} is forbidden.")
    return next_state
