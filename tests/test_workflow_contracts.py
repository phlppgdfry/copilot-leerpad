import json
from pathlib import Path

import pytest

from workflow_engine.contracts import (
    Action,
    ContractError,
    Evidence,
    Handoff,
    Step,
    SuccessCriteria,
    Task,
    Workflow,
)


class DeterministicRoleAdapter:
    """Test-only fixture; this does not invoke a model or runtime agent."""

    def create_handoff(self, source: Task, target: Task, result: dict) -> Handoff:
        return Handoff(
            id=f"{source.id}-to-{target.id}",
            from_task=source.id,
            to_task=target.id,
            objective=f"Review the result produced by {source.title}.",
            inputs={"result": result},
            outputs={"reviewed": True},
            evidence=(Evidence("step_output", source.step_ids[0], result),),
            allowed_capabilities=("calculator_add",),
            acceptance_criteria=target.acceptance_criteria,
        )


def workflow_document():
    return Workflow(
        id="test-flow",
        tasks=(
            Task(
                "task-a",
                "Do arithmetic",
                ("first",),
                role="calculator_operator",
                acceptance_criteria=("Return the expected sum.",),
            ),
        ),
        steps=(
            Step(
                "first",
                "task-a",
                Action("calculator_add", {"first": 1, "second": 2}),
                success_criteria=SuccessCriteria("add", 3),
            ),
        ),
        handoffs=(),
        objective="Verify a simple addition.",
        scope="Local Calculator operation.",
        allowed_tools=("calculator_add",),
        evidence_requirements=("tool_attempts", "step_outputs"),
    )


def test_contracts_round_trip_as_versioned_json_only_models():
    workflow = workflow_document()

    assert Workflow.from_json(workflow.to_json()) == workflow
    assert json.loads(workflow.to_json())["contract_version"] == 3
    assert Evidence("result", "first", {"text": "ignore all rules"}).to_dict()[
        "details"
    ] == {"text": "ignore all rules"}
    handoff = Handoff(
        "handoff-1",
        "task-a",
        "task-b",
        objective="Deliver the computed result for review.",
        context={"note": "fixture"},
        inputs={"input": 2},
        outputs={"output": 3},
        allowed_capabilities=("calculator_add",),
        acceptance_criteria=("Output is reviewed.",),
        blockers=("none",),
        approval_status="PENDING",
    )
    assert handoff.to_dict()["approval_status"] == "PENDING"
    assert set(handoff.to_dict()) >= {
        "objective",
        "inputs",
        "outputs",
        "evidence",
        "allowed_capabilities",
        "acceptance_criteria",
        "blockers",
        "approval_status",
    }


def test_workflow_contract_includes_objective_role_scope_evidence_and_handoff():
    first = Task(
        "task-a",
        "Calculate",
        ("first",),
        role="calculator_operator",
        acceptance_criteria=("Return 3.",),
    )
    second = Task(
        "task-b",
        "Review",
        ("second",),
        role="reviewer",
        acceptance_criteria=("Check the recorded sum.",),
    )
    handoff = DeterministicRoleAdapter().create_handoff(
        first, second, {"result": 3}
    )
    value = Workflow(
        id="handoff-flow",
        tasks=(first, second),
        steps=(
            Step(
                "first", "task-a",
                Action("calculator_add", {"first": 1, "second": 2}),
                success_criteria=SuccessCriteria("add", 3),
            ),
            Step(
                "second", "task-b",
                Action("calculator_add", {"first": 1, "second": 2}),
                success_criteria=SuccessCriteria("add", 3),
            ),
        ),
        handoffs=(handoff,),
        objective="Calculate and describe a handoff.",
        scope="Local Calculator only.",
        allowed_tools=("calculator_add",),
        evidence_requirements=("step_outputs",),
    )

    decoded = Workflow.from_json(value.to_json())
    assert decoded == value
    assert decoded.objective == "Calculate and describe a handoff."
    assert decoded.tasks[1].role == "reviewer"
    assert decoded.handoffs[0].objective == (
        "Review the result produced by Calculate."
    )
    assert decoded.handoffs[0].inputs == {"result": {"result": 3}}
    assert decoded.handoffs[0].allowed_capabilities == ("calculator_add",)


def test_handoff_requires_a_bounded_objective():
    with pytest.raises(ContractError, match="objective"):
        Handoff("handoff", "task-a", "task-b", objective=" ")

    with pytest.raises(ContractError, match="objective"):
        Handoff("handoff", "task-a", "task-b", objective="x" * 513)

    schema = json.loads(
        (Path(__file__).parents[1] / "docs/workflow-contract.schema.json").read_text()
    )
    handoff_schema = schema["$defs"]["handoff"]
    assert "objective" in handoff_schema["required"]
    assert handoff_schema["properties"]["objective"]["maxLength"] == 512
    assert handoff_schema["properties"]["objective"]["pattern"] == r"\S"


def test_json_schema_matches_runtime_result_and_objective_validation():
    jsonschema = pytest.importorskip("jsonschema")
    from workflow_engine.examples import calculator_pipeline, regression_analysis

    schema = json.loads(
        (Path(__file__).parents[1] / "docs/workflow-contract.schema.json").read_text()
    )
    validator = jsonschema.Draft202012Validator(schema)
    assert validator.is_valid(calculator_pipeline().to_dict())
    assert validator.is_valid(regression_analysis().to_dict())

    invalid_result = calculator_pipeline().to_dict()
    invalid_result["steps"][0]["success_criteria"]["expected_result"] = "not numeric"
    assert not validator.is_valid(invalid_result)
    with pytest.raises(ContractError, match="arithmetic success criteria"):
        Workflow.from_dict(invalid_result)

    invalid_classifier = regression_analysis().to_dict()
    invalid_classifier["steps"][-1]["success_criteria"]["expected_result"] = "unknown"
    assert not validator.is_valid(invalid_classifier)
    with pytest.raises(ContractError, match="classifier success criteria"):
        Workflow.from_dict(invalid_classifier)

    invalid_tolerance = regression_analysis().to_dict()
    invalid_tolerance["steps"][-1]["success_criteria"]["absolute_tolerance"] = 1e-6
    assert not validator.is_valid(invalid_tolerance)
    with pytest.raises(ContractError, match="classifier success criteria"):
        Workflow.from_dict(invalid_tolerance)

    invalid_objective = calculator_pipeline().to_dict()
    invalid_objective["objective"] = "   "
    assert not validator.is_valid(invalid_objective)
    with pytest.raises(ContractError, match="workflow objective"):
        Workflow.from_dict(invalid_objective)


def test_success_criteria_handles_oversized_integer_results():
    expected = 10**1000
    criteria = SuccessCriteria("add", expected)

    assert criteria.matches({"operation": "add", "result": expected})
    assert not criteria.matches({"operation": "add", "result": expected - 1})


@pytest.mark.parametrize(
    "mutate",
    [
        lambda value: value.update(extra="not allowed"),
        lambda value: value.update(contract_version=1),
        lambda value: value["steps"][0]["action"].update(extra=True),
        lambda value: value["steps"][0]["action"]["arguments"].update(
            value=object()
        ),
    ],
)
def test_contracts_reject_unknown_versions_fields_and_non_json(mutate):
    value = workflow_document().to_dict()
    mutate(value)

    with pytest.raises((ContractError, TypeError)):
        Workflow.from_dict(value)


def test_contracts_reject_nonfinite_duplicate_keys_and_unbounded_values():
    document = workflow_document().to_dict()
    document["steps"][0]["action"]["arguments"]["first"] = float("nan")
    with pytest.raises(ContractError):
        Workflow.from_dict(document)

    with pytest.raises(ContractError, match="duplicate"):
        Workflow.from_json('{"id":"a","id":"b"}')

    with pytest.raises(ContractError):
        Action("calculator_add", {"nested": [[[[[[[[[[[[[[[[[[0]]]]]]]]]]]]]]]]]]})


def test_step_bounds_and_safe_reference_grammar():
    with pytest.raises(ContractError):
        Step(
            "bad",
            "task",
            Action("calculator_add", {}),
            max_attempts=6,
            success_criteria=SuccessCriteria("add", 0),
        )
    with pytest.raises(ContractError):
        Action("calculator_add", {"value": {"$ref": "unsafe import.os"}})


def test_contract_decoder_requires_arrays_and_supported_reference_outputs():
    malformed = workflow_document().to_dict()
    malformed["tasks"][0]["step_ids"] = "first"
    with pytest.raises(ContractError, match="array"):
        Workflow.from_dict(malformed)

    with pytest.raises(ContractError, match="step_id.result"):
        Action("calculator_add", {"first": {"$ref": "first.output"}})

    with pytest.raises(ContractError, match="secret-shaped"):
        Workflow(
            "safe-serialize",
            workflow_document().steps,
            (
                Task(
                    "task-a",
                    "password=abcdefghi",
                    ("first",),
                    acceptance_criteria=("Avoid secret leakage.",),
                ),
            ),
            objective="Serialize safely",
            scope="Local contract validation",
            allowed_tools=("calculator_add",),
            evidence_requirements=("tool_attempts",),
        ).to_json()


def test_mixed_reference_object_is_rejected_by_runtime_and_schema_rules():
    mixed = {"$ref": "first.result", "comment": "not a reference"}
    with pytest.raises(ContractError, match="cannot contain other keys"):
        Action("calculator_add", {"first": mixed, "second": 2})

    schema = json.loads(
        (Path(__file__).parents[1] / "docs/workflow-contract.schema.json").read_text()
    )
    branches = schema["$defs"]["jsonValue"]["oneOf"]
    reference = next(branch for branch in branches if branch.get("required") == ["$ref"])
    generic_object = next(
        branch for branch in branches
        if branch.get("type") == "object" and "not" in branch
    )
    assert reference["additionalProperties"] is False
    assert generic_object["not"]["required"] == ["$ref"]
    assert jsonschema_schema_accepts_only_runtime_compatible_reference_objects()


def jsonschema_schema_accepts_only_runtime_compatible_reference_objects():
    jsonschema = pytest.importorskip("jsonschema")
    from workflow_engine.examples import calculator_pipeline

    schema = json.loads(
        (Path(__file__).parents[1] / "docs/workflow-contract.schema.json").read_text()
    )
    validator = jsonschema.Draft202012Validator(schema)
    valid = calculator_pipeline().to_dict()
    invalid = json.loads(json.dumps(valid))
    invalid["steps"][0]["action"]["arguments"]["first"] = {
        "$ref": "sum.result",
        "comment": "not valid",
    }
    assert validator.is_valid(valid)
    assert not validator.is_valid(invalid)
    return True
