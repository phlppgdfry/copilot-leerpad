import pytest

from workflow_engine.state import (
    InvalidTransition,
    STEP_TRANSITIONS,
    StepState,
    TransitionEvidence,
    WORKFLOW_TRANSITIONS,
    WorkflowState,
    transition,
)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (WorkflowState.PENDING, WorkflowState.RUNNING),
        (WorkflowState.RUNNING, WorkflowState.SUCCEEDED),
        (WorkflowState.RUNNING, WorkflowState.WAITING_APPROVAL),
        (WorkflowState.RECOVERY_REQUIRED, WorkflowState.RUNNING),
        (StepState.PENDING, StepState.RUNNING),
        (StepState.RUNNING, StepState.RECOVERY_REQUIRED),
        (StepState.WAITING_APPROVAL, StepState.FAILED),
    ],
)
def test_allowed_fsm_transitions(current, target):
    assert transition(current, target.value) == target


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (WorkflowState.PENDING, WorkflowState.SUCCEEDED),
        (WorkflowState.SUCCEEDED, WorkflowState.RUNNING),
        (WorkflowState.CANCELLED, WorkflowState.RUNNING),
        (StepState.SUCCEEDED, StepState.RUNNING),
        (StepState.FAILED, StepState.PENDING),
    ],
)
def test_forbidden_fsm_transitions_are_explicit(current, target):
    with pytest.raises(InvalidTransition):
        transition(current, target.value)


def test_every_fsm_edge_is_enforced_by_the_central_table():
    for table, enum in (
        (WORKFLOW_TRANSITIONS, WorkflowState),
        (STEP_TRANSITIONS, StepState),
    ):
        for current, allowed in table.items():
            for target in enum:
                if target in allowed:
                    assert transition(current, target.value) == target
                else:
                    with pytest.raises(InvalidTransition):
                        transition(current, target.value)


def test_typed_transition_evidence_validates_legal_state_edges():
    evidence = TransitionEvidence(
        "workflow", "workflow-1", "PENDING", "RUNNING", 1.0,
        {"reason": "execution_started"},
    )
    assert evidence.to_dict()["to"] == "RUNNING"
    with pytest.raises(ValueError, match="states are invalid"):
        TransitionEvidence("workflow", "workflow-1", "SUCCEEDED", "RUNNING", 2.0)
