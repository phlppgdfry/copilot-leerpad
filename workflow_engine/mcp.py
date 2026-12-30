"""Fixed-capability Calculator MCP client using the official SDK over stdio."""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .contracts import (
    TOOL_OPERATIONS,
    ContractError,
    validate_json,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Names and argument shapes are fixed in code, never selected as process commands.
TOOL_ARGUMENTS: dict[str, tuple[str, ...]] = {
    "calculator_add": ("first", "second"),
    "calculator_subtract": ("first", "second"),
    "calculator_multiply": ("first", "second"),
    "calculator_divide": ("first", "second"),
    "calculator_power": ("base", "exponent"),
    "calculator_percentage": ("value", "total"),
    "calculator_classify_number": ("value",),
}
class MCPToolError(RuntimeError):
    """The fixed Calculator MCP tool failed or returned invalid data."""


def validate_tool_call(tool_name: str, arguments: object) -> dict[str, Any]:
    if tool_name not in TOOL_ARGUMENTS:
        raise MCPToolError(f"tool is not in the fixed allowlist: {tool_name}")
    if not isinstance(arguments, dict) or set(arguments) != set(
        TOOL_ARGUMENTS[tool_name]
    ):
        raise MCPToolError(f"invalid arguments for {tool_name}.")
    try:
        clean = validate_json(arguments)
    except ContractError as error:
        raise MCPToolError("tool arguments are not bounded JSON.") from error
    for name, value in clean.items():
        if name == "exponent":
            if type(value) is not int or not -100 <= value <= 100:
                raise MCPToolError("exponent must be an integer from -100 to 100.")
        elif type(value) not in (int, float):
            raise MCPToolError(f"{name} must be a strict integer or float.")
        elif type(value) is float and (
            not math.isfinite(value) or abs(value) > 1e100
        ):
            raise MCPToolError(f"{name} must be a bounded finite number.")
        elif type(value) is int and abs(value) > 10**100 - 1:
            raise MCPToolError(f"{name} exceeds the integer bound.")
    if tool_name == "calculator_divide" and clean["second"] == 0:
        raise MCPToolError("second must not be zero.")
    if tool_name == "calculator_percentage" and clean["total"] == 0:
        raise MCPToolError("total must not be zero.")
    if tool_name == "calculator_power" and clean["base"] == 0 and clean["exponent"] < 0:
        raise MCPToolError("base must not be zero for a negative exponent.")
    return clean


def validate_tool_result(tool_name: str, result: object) -> dict[str, Any]:
    if tool_name not in TOOL_OPERATIONS or not isinstance(result, dict):
        raise MCPToolError("MCP tool returned an invalid structured result.")
    if set(result) != {"operation", "result"}:
        raise MCPToolError("MCP tool result has an unexpected shape.")
    if result["operation"] != TOOL_OPERATIONS[tool_name]:
        raise MCPToolError("MCP tool result operation does not match the request.")
    value = result["result"]
    operation = TOOL_OPERATIONS[tool_name]
    if operation == "classify_number":
        if type(value) is not str or value not in {"positive", "negative", "zero"}:
            raise MCPToolError("number classifier returned an invalid category.")
    elif type(value) not in (int, float):
        raise MCPToolError("arithmetic tools must return a numeric result.")
    if type(value) is float and (not math.isfinite(value) or abs(value) > 1e100):
        raise MCPToolError("MCP tool returned an unbounded float.")
    if type(value) is int and abs(value) > 10**100 - 1:
        raise MCPToolError("MCP tool returned an unbounded integer.")
    if isinstance(value, str) and len(value) > 128:
        raise MCPToolError("MCP tool returned an oversized string.")
    return {"operation": result["operation"], "result": value}


def _validate_discovered_schema(tool_name: str, tool: Any) -> None:
    """Fail closed if the local MCP server advertises a changed input shape."""
    payload = tool.model_dump(by_alias=True)
    schema = payload.get("inputSchema")
    keys = TOOL_ARGUMENTS[tool_name]
    properties = schema.get("properties") if isinstance(schema, dict) else None
    required = schema.get("required") if isinstance(schema, dict) else None
    if (
        not isinstance(properties, dict)
        or not isinstance(required, list)
        or schema.get("type") != "object"
        or set(properties) != set(keys)
        or set(required) != set(keys)
        or schema.get("additionalProperties") not in (None, False)
    ):
        raise MCPToolError(f"Calculator MCP schema changed for {tool_name}.")
    for key in keys:
        field = properties[key]
        if not isinstance(field, dict):
            raise MCPToolError(f"Calculator MCP schema changed for {tool_name}.")
        if key == "exponent":
            if (
                field.get("type") != "integer"
                or field.get("minimum") != -100
                or field.get("maximum") != 100
            ):
                raise MCPToolError(f"Calculator MCP schema changed for {tool_name}.")
            continue
        choices = field.get("anyOf")
        if (
            not isinstance(choices, list)
            or len(choices) != 2
            or any(not isinstance(choice, dict) for choice in choices)
        ):
            raise MCPToolError(f"Calculator MCP schema changed for {tool_name}.")
        by_type = {choice.get("type"): choice for choice in choices}
        if (
            set(by_type) != {"integer", "number"}
            or by_type["integer"].get("minimum") != -(10**100 - 1)
            or by_type["integer"].get("maximum") != 10**100 - 1
            or by_type["number"].get("minimum") != -1e100
            or by_type["number"].get("maximum") != 1e100
        ):
            raise MCPToolError(f"Calculator MCP schema changed for {tool_name}.")


async def call_calculator_tool(
    tool_name: str, arguments: object
) -> dict[str, Any]:
    """Start a fixed local server, call one allowlisted tool, and close it."""
    clean_arguments = validate_tool_call(tool_name, arguments)
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "calculator_mcp"],
        cwd=PROJECT_ROOT,
    )
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            discovered = await session.list_tools()
            selected = next(
                (item for item in discovered.tools if item.name == tool_name), None
            )
            if selected is None:
                raise MCPToolError(f"expected MCP tool is unavailable: {tool_name}")
            _validate_discovered_schema(tool_name, selected)
            response = await session.call_tool(tool_name, clean_arguments)
            payload = response.model_dump(by_alias=True)
            if payload.get("isError"):
                error_text = "Calculator MCP tool reported an error."
                content = payload.get("content", [])
                if content and isinstance(content[0], dict):
                    text = content[0].get("text")
                    if isinstance(text, str):
                        error_text = text[:256]
                raise MCPToolError(error_text)
            return validate_tool_result(tool_name, payload.get("structuredContent"))
