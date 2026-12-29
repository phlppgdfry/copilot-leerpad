import math

import pytest

from calculator_mcp import (
    MAX_FLOAT,
    MAX_INTEGER,
    _result,
    _validate_number,
    calculator_add,
    calculator_classify_number,
    calculator_divide,
    calculator_multiply,
    calculator_percentage,
    calculator_power,
    calculator_subtract,
    explain_operation,
    numeric_limits_resource,
    operations_resource,
    practice,
)


@pytest.mark.parametrize(
    ("function", "arguments", "expected"),
    [
        (
            calculator_add,
            {"first": -2, "second": 3.5},
            {"operation": "add", "result": 1.5},
        ),
        (
            calculator_subtract,
            {"first": 0, "second": 3},
            {"operation": "subtract", "result": -3},
        ),
        (
            calculator_multiply,
            {"first": -4, "second": 2.5},
            {"operation": "multiply", "result": -10.0},
        ),
        (
            calculator_divide,
            {"first": 12, "second": 3},
            {"operation": "divide", "result": 4.0},
        ),
        (
            calculator_power,
            {"base": 2, "exponent": -3},
            {"operation": "power", "result": 0.125},
        ),
        (
            calculator_percentage,
            {"value": 25, "total": 200},
            {"operation": "percentage", "result": 12.5},
        ),
        (
            calculator_classify_number,
            {"value": 0.0},
            {"operation": "classify_number", "result": "zero"},
        ),
    ],
)
def test_tools_delegate_and_return_consistent_structured_objects(
    function, arguments, expected
):
    assert function(**arguments) == expected


@pytest.mark.parametrize("value", [True, False, "4", None, complex(1, 2)])
def test_mcp_number_boundary_rejects_bool_and_invalid_types(value):
    with pytest.raises(ValueError, match="integer or finite float"):
        _validate_number(value, "value")


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_mcp_number_boundary_rejects_non_finite_floats(value):
    with pytest.raises(ValueError, match="integer or finite float"):
        _validate_number(value, "value")


def test_mcp_number_boundary_enforces_integer_and_float_limits():
    assert _validate_number(MAX_INTEGER, "value") == MAX_INTEGER
    with pytest.raises(ValueError, match="100 decimal digits"):
        _validate_number(MAX_INTEGER + 1, "value")

    assert _validate_number(MAX_FLOAT, "value") == MAX_FLOAT
    with pytest.raises(ValueError, match="magnitude"):
        _validate_number(MAX_FLOAT * 2, "value")


def test_tools_reject_invalid_power_exponents_and_zero_denominators():
    with pytest.raises(ValueError, match="exponent must be an integer"):
        calculator_power(2, True)
    with pytest.raises(ValueError, match="exponent must be an integer"):
        calculator_power(2, 1.5)
    with pytest.raises(ValueError, match=r"-100 to 100"):
        calculator_power(2, 101)
    with pytest.raises(ValueError, match="negative exponent"):
        calculator_power(0, -1)
    with pytest.raises(ValueError, match="must not be zero"):
        calculator_divide(1, 0)
    with pytest.raises(ValueError, match="must not be zero"):
        calculator_percentage(1, 0)


def test_tools_reject_invalid_and_overflowing_results():
    with pytest.raises(ValueError, match="100 decimal digits"):
        calculator_add(MAX_INTEGER, 1)
    with pytest.raises(ValueError, match="finite"):
        calculator_multiply(MAX_FLOAT, 2)
    with pytest.raises(ValueError, match="finite"):
        calculator_power(MAX_FLOAT, 2)
    with pytest.raises(ValueError, match="100 decimal digits"):
        calculator_power(MAX_INTEGER, 2)
    with pytest.raises(ValueError, match="finite"):
        calculator_percentage(MAX_FLOAT, 1e-100)
    with pytest.raises(ValueError, match="100 decimal digits"):
        _result("test", MAX_INTEGER + 1)
    with pytest.raises(ValueError, match="finite"):
        _result("test", math.inf)
    with pytest.raises(ValueError, match="unsupported type"):
        _result("test", True)


def test_mcp_limits_allow_inclusive_boundaries():
    assert calculator_add(MAX_INTEGER, 0)["result"] == MAX_INTEGER
    assert calculator_classify_number(MAX_FLOAT)["result"] == "positive"


def test_resources_are_static_allowlisted_content():
    operations = operations_resource()
    limits = numeric_limits_resource()

    assert operations == (
        "add, subtract, multiply, divide, power, percentage, classify_number"
    )
    assert "100 decimal digits" in limits
    assert "1e100" in limits
    assert "-100 through 100" in limits


def test_prompts_are_reusable_and_validate_choices():
    assert "worked example" in explain_operation("add")
    assert "beginner practice question" in practice("divide")
    assert "intermediate practice question" in practice(
        "percentage", "intermediate"
    )
    with pytest.raises(ValueError, match="supported calculator operations"):
        explain_operation("../secrets")
    with pytest.raises(ValueError, match="supported arithmetic operation"):
        practice("execute")
    with pytest.raises(ValueError, match="beginner or intermediate"):
        practice("add", "advanced")
