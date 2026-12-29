"""Local, stdio-only MCP adapter for the existing calculator functions."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Annotated, Literal, TypedDict

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field, StrictFloat, StrictInt

from calculator import (
    add,
    classify_number,
    divide,
    multiply,
    percentage,
    power,
    subtract,
)

MAX_INTEGER = 10**100 - 1
MAX_FLOAT = 1e100

Number = (
    Annotated[StrictInt, Field(ge=-MAX_INTEGER, le=MAX_INTEGER)]
    | Annotated[
        StrictFloat,
        Field(ge=-MAX_FLOAT, le=MAX_FLOAT, allow_inf_nan=False),
    ]
)
Integer = Annotated[StrictInt, Field(ge=-100, le=100)]
Operation = Literal[
    "add",
    "subtract",
    "multiply",
    "divide",
    "power",
    "percentage",
    "classify_number",
]


class CalculatorInputError(ValueError, ToolError):
    """An expected, safe-to-report MCP calculator validation failure."""


class CalculatorResult(TypedDict):
    """Stable object shape returned by every calculator tool."""

    operation: Operation
    result: int | float | str


server = MCPServer(
    name="local-calculator",
    title="Local Calculator",
    description="A bounded, local calculator with no external capabilities.",
    instructions="Use calculator tools for arithmetic and number classification.",
    version="1.0.0",
    log_level=None,
)


def _validate_number(value: object, name: str) -> int | float:
    """Validate an untrusted MCP number without changing direct calculator APIs."""
    if type(value) not in (int, float):
        raise CalculatorInputError(f"{name} must be an integer or finite float.")
    if type(value) is int:
        if abs(value) > MAX_INTEGER:
            raise CalculatorInputError(
                f"{name} integer must have at most 100 decimal digits."
            )
        return value
    if not math.isfinite(value):
        raise CalculatorInputError(f"{name} must be an integer or finite float.")
    if abs(value) > MAX_FLOAT:
        raise CalculatorInputError(f"{name} float magnitude must not exceed 1e100.")
    return value


def _result(operation: str, value: int | float | str) -> CalculatorResult:
    """Check result limits and provide one consistent structured result."""
    if type(value) is int and abs(value) > MAX_INTEGER:
        raise CalculatorInputError(
            "result integer must have at most 100 decimal digits."
        )
    if type(value) is float and (
        not math.isfinite(value) or abs(value) > MAX_FLOAT
    ):
        raise CalculatorInputError(
            "result float must be finite and have magnitude at most 1e100."
        )
    if type(value) not in (int, float, str):
        raise CalculatorInputError("result has an unsupported type.")
    return {"operation": operation, "result": value}


def _binary(
    operation: str,
    function: Callable[[int | float, int | float], int | float],
    first: Number,
    second: Number,
) -> CalculatorResult:
    first = _validate_number(first, "first")
    second = _validate_number(second, "second")
    if operation == "divide" and second == 0:
        raise CalculatorInputError("second must not be zero.")
    try:
        value = function(first, second)
    except OverflowError:
        raise CalculatorInputError(
            "result is outside the supported numeric range."
        ) from None
    return _result(operation, value)


@server.tool(
    name="calculator_add",
    description="Add two bounded integers or finite floats.",
    structured_output=True,
)
def calculator_add(first: Number, second: Number) -> CalculatorResult:
    return _binary("add", add, first, second)


@server.tool(
    name="calculator_subtract",
    description="Subtract the second bounded number from the first.",
    structured_output=True,
)
def calculator_subtract(first: Number, second: Number) -> CalculatorResult:
    return _binary("subtract", subtract, first, second)


@server.tool(
    name="calculator_multiply",
    description="Multiply two bounded integers or finite floats.",
    structured_output=True,
)
def calculator_multiply(first: Number, second: Number) -> CalculatorResult:
    return _binary("multiply", multiply, first, second)


@server.tool(
    name="calculator_divide",
    description="Divide the first bounded number by the nonzero second number.",
    structured_output=True,
)
def calculator_divide(first: Number, second: Number) -> CalculatorResult:
    return _binary("divide", divide, first, second)


@server.tool(
    name="calculator_power",
    description="Raise a bounded number to an integer exponent from -100 to 100.",
    structured_output=True,
)
def calculator_power(base: Number, exponent: Integer) -> CalculatorResult:
    base = _validate_number(base, "base")
    if type(exponent) is not int:
        raise CalculatorInputError("exponent must be an integer from -100 to 100.")
    if not -100 <= exponent <= 100:
        raise CalculatorInputError("exponent must be an integer from -100 to 100.")
    if base == 0 and exponent < 0:
        raise CalculatorInputError("base must not be zero for a negative exponent.")
    try:
        value = power(base, exponent)
    except OverflowError:
        raise CalculatorInputError(
            "result is outside the supported numeric range."
        ) from None
    return _result("power", value)


@server.tool(
    name="calculator_percentage",
    description="Calculate value as a percentage of a nonzero total.",
    structured_output=True,
)
def calculator_percentage(value: Number, total: Number) -> CalculatorResult:
    value = _validate_number(value, "value")
    total = _validate_number(total, "total")
    if total == 0:
        raise CalculatorInputError("total must not be zero.")
    try:
        result = percentage(value, total)
    except OverflowError:
        raise CalculatorInputError(
            "result is outside the supported numeric range."
        ) from None
    return _result("percentage", result)


@server.tool(
    name="calculator_classify_number",
    description="Classify a bounded number as positive, negative, or zero.",
    structured_output=True,
)
def calculator_classify_number(value: Number) -> CalculatorResult:
    value = _validate_number(value, "value")
    return _result("classify_number", classify_number(value))


@server.resource(
    "calculator://operations",
    name="Calculator operations",
    description="Static list of available calculator operations.",
    mime_type="text/plain",
)
def operations_resource() -> str:
    return (
        "add, subtract, multiply, divide, power, percentage, "
        "classify_number"
    )


@server.resource(
    "calculator://numeric-limits",
    name="Calculator numeric limits",
    description="Static input and result limits for this MCP adapter.",
    mime_type="text/plain",
)
def numeric_limits_resource() -> str:
    return (
        "Integer operands and results: at most 100 decimal digits.\n"
        "Float operands and results: finite, absolute value at most 1e100.\n"
        "Integer power exponent: -100 through 100 inclusive."
    )


@server.prompt(
    name="calculator_explain_operation",
    description="Create a beginner-friendly explanation of a supported operation.",
)
def explain_operation(operation: str) -> str:
    descriptions = {
        "add": "combine two numbers by addition",
        "subtract": "find the difference between two numbers",
        "multiply": "combine equal groups using multiplication",
        "divide": "split a number into equal groups",
        "power": "multiply a base by itself an integer number of times",
        "percentage": "express one value as a share of a total out of 100",
        "classify_number": "decide whether a number is positive, negative, or zero",
    }
    if operation not in descriptions:
        raise ValueError(
            "operation must be one of the supported calculator operations."
        )
    return (
        f"Explain how to {descriptions[operation]}. Give one short worked "
        "example, describe each step, and invite the learner to check the result."
    )


@server.prompt(
    name="calculator_practice",
    description="Generate safe arithmetic practice without revealing the answer.",
)
def practice(operation: str, difficulty: str = "beginner") -> str:
    operations = {"add", "subtract", "multiply", "divide", "power", "percentage"}
    difficulties = {"beginner", "intermediate"}
    if operation not in operations:
        raise ValueError("operation must be a supported arithmetic operation.")
    if difficulty not in difficulties:
        raise ValueError("difficulty must be beginner or intermediate.")
    return (
        f"Create one {difficulty} practice question for {operation}. Use small "
        "numbers, avoid division by zero, do not provide the answer, and ask "
        "the learner to explain their method."
    )


def main() -> None:
    """Start the local MCP server using stdio transport only."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
