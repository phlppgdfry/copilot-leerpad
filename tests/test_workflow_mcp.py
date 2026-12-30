import asyncio

import pytest

from workflow_engine.mcp import (
    MCPToolError,
    TOOL_ARGUMENTS,
    call_calculator_tool,
    validate_tool_call,
    validate_tool_result,
)


def test_mcp_allowlist_and_schemas_are_fixed_and_strict():
    assert set(TOOL_ARGUMENTS) == {
        "calculator_add",
        "calculator_subtract",
        "calculator_multiply",
        "calculator_divide",
        "calculator_power",
        "calculator_percentage",
        "calculator_classify_number",
    }
    assert validate_tool_call(
        "calculator_add", {"first": 1, "second": 2}
    ) == {"first": 1, "second": 2}
    with pytest.raises(MCPToolError):
        validate_tool_call("arbitrary_tool", {})
    with pytest.raises(MCPToolError):
        validate_tool_call("calculator_add", {"first": 1, "second": 2, "extra": 3})
    with pytest.raises(MCPToolError):
        validate_tool_call("calculator_add", {"first": True, "second": 2})
    with pytest.raises(MCPToolError):
        validate_tool_call("calculator_divide", {"first": 1, "second": 0})
    with pytest.raises(MCPToolError):
        validate_tool_result(
            "calculator_add", {"operation": "subtract", "result": 3}
        )


def test_official_mcp_sdk_runs_real_local_stdio_process_and_validates_result():
    result = asyncio.run(
        call_calculator_tool("calculator_add", {"first": 19, "second": 23})
    )
    assert result == {"operation": "add", "result": 42}
