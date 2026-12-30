import pytest

from workflow_engine.contracts import (
    Action,
    Handoff,
    Step,
    SuccessCriteria,
    Task,
    Workflow,
)
from workflow_engine.examples import calculator_pipeline
from workflow_engine.planner import PlanningError, plan


def flow(steps, step_ids=None, handoffs=()):
    ids = step_ids or tuple(step.id for step in steps)
    return Workflow(
        "planner-flow",
        tuple(steps),
        (
            Task(
                "task", "planner task", tuple(ids),
                acceptance_criteria=("All planner checks pass.",),
            ),
        ),
        tuple(handoffs),
        objective="Validate deterministic scheduling.",
        scope="Planner-only test graph.",
        allowed_tools=("calculator_add",),
        evidence_requirements=("step_transitions",),
    )


def add_step(step_id, arguments, depends_on=()):
    return Step(
        step_id,
        "task",
        Action("calculator_add", arguments),
        depends_on=depends_on,
        success_criteria=SuccessCriteria("add", 0),
    )


def test_planner_is_stable_and_uses_declaration_order_for_ready_nodes():
    graph = flow(
        [
            add_step("second", {"first": 1, "second": 1}),
            add_step("first", {"first": 2, "second": 2}),
            add_step(
                "last",
                {"first": {"$ref": "second.result"}, "second": 1},
                depends_on=("second",),
            ),
        ]
    )

    assert plan(graph) == ("second", "first", "last")
    assert plan(calculator_pipeline()) == ("sum", "scale")


def test_planner_preserves_dotted_step_ids_in_references():
    graph = flow(
        [
            add_step("phase.one", {"first": 2, "second": 3}),
            add_step(
                "phase.two",
                {"first": {"$ref": "phase.one.result"}, "second": 1},
                depends_on=("phase.one",),
            ),
        ]
    )
    assert plan(graph) == ("phase.one", "phase.two")


def test_planner_rejects_duplicate_unknown_and_missing_ids():
    duplicate = flow(
        [
            add_step("same", {"first": 1, "second": 1}),
            add_step("same", {"first": 2, "second": 2}),
        ],
        step_ids=("same",),
    )
    with pytest.raises(PlanningError, match="duplicate"):
        plan(duplicate)

    missing = flow(
        [add_step("one", {}, depends_on=("absent",))]
    )
    with pytest.raises(PlanningError, match="unknown"):
        plan(missing)

    wrong_membership = flow(
        [add_step("one", {})], step_ids=("another",)
    )
    with pytest.raises(PlanningError, match="unknown step"):
        plan(wrong_membership)


def test_planner_rejects_cycles_invalid_references_and_handoffs():
    cycle = flow(
        [
            add_step(
                "a", {"first": {"$ref": "b.result"}, "second": 1},
                depends_on=("b",),
            ),
            add_step(
                "b", {"first": {"$ref": "a.result"}, "second": 1},
                depends_on=("a",),
            ),
        ]
    )
    with pytest.raises(PlanningError, match="cycle"):
        plan(cycle)

    bad_ref = flow(
        [
            add_step("a", {"first": 1, "second": 1}),
            add_step("b", {"first": {"$ref": "a.result"}, "second": 1}),
        ]
    )
    with pytest.raises(PlanningError, match="direct dependency"):
        plan(bad_ref)

    bad_handoff = flow(
        [add_step("a", {"first": 1, "second": 1})],
        handoffs=(
            Handoff(
                "handoff",
                "task",
                "missing",
                objective="Receive the completed step result.",
                acceptance_criteria=("Receive a handoff.",),
            ),
        ),
    )
    with pytest.raises(PlanningError, match="unknown task"):
        plan(bad_handoff)
