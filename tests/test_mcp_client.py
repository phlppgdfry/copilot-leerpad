import asyncio
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT_ROOT = Path(__file__).resolve().parents[1]


async def exercise_stdio_server() -> None:
    """Verify discovery and calls through a real SDK-managed subprocess."""
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "calculator_mcp"],
        cwd=PROJECT_ROOT,
    )
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            tools = (await session.list_tools()).model_dump(by_alias=True)["tools"]
            names = {tool["name"] for tool in tools}
            assert names == {
                "calculator_add",
                "calculator_subtract",
                "calculator_multiply",
                "calculator_divide",
                "calculator_power",
                "calculator_percentage",
                "calculator_classify_number",
            }

            expected_arguments = {
                "calculator_add": {"first", "second"},
                "calculator_subtract": {"first", "second"},
                "calculator_multiply": {"first", "second"},
                "calculator_divide": {"first", "second"},
                "calculator_power": {"base", "exponent"},
                "calculator_percentage": {"value", "total"},
                "calculator_classify_number": {"value"},
            }
            for tool in tools:
                tool_name = tool["name"]
                input_schema = tool["inputSchema"]
                assert input_schema["type"] == "object"
                assert set(input_schema["properties"]) == expected_arguments[tool_name]
                assert set(input_schema["required"]) == expected_arguments[tool_name]
                for argument, schema in input_schema["properties"].items():
                    if argument == "exponent":
                        assert schema["type"] == "integer"
                        assert schema["minimum"] == -100
                        assert schema["maximum"] == 100
                    else:
                        numeric_schemas = schema.get("anyOf", [schema])
                        assert len(numeric_schemas) == 2
                        assert {
                            choice.get("type") for choice in numeric_schemas
                        } == {"integer", "number"}
                        integer_schemas = [
                            choice
                            for choice in numeric_schemas
                            if choice.get("type") == "integer"
                        ]
                        float_schemas = [
                            choice
                            for choice in numeric_schemas
                            if choice.get("type") == "number"
                        ]
                        assert integer_schemas
                        assert float_schemas
                        assert integer_schemas[0]["minimum"] == -(10**100 - 1)
                        assert integer_schemas[0]["maximum"] == 10**100 - 1
                        assert float_schemas[0]["minimum"] == -1e100
                        assert float_schemas[0]["maximum"] == 1e100

                output_schema = tool["outputSchema"]
                assert output_schema["type"] == "object"
                assert set(output_schema["required"]) == {"operation", "result"}
                operation_schema = output_schema["properties"]["operation"]
                assert set(operation_schema["enum"]) == {
                    "add",
                    "subtract",
                    "multiply",
                    "divide",
                    "power",
                    "percentage",
                    "classify_number",
                }

            success = (
                await session.call_tool(
                    "calculator_add", {"first": 2, "second": 3}
                )
            ).model_dump(by_alias=True)
            assert success["isError"] is not True
            assert success["structuredContent"] == {
                "operation": "add",
                "result": 5,
            }

            error = (
                await session.call_tool(
                    "calculator_divide", {"first": 10, "second": 0}
                )
            ).model_dump(by_alias=True)
            assert error["isError"] is True
            assert "must not be zero" in error["content"][0]["text"]

            malformed = (
                await session.call_tool(
                    "calculator_add", {"first": True, "second": 1}
                )
            ).model_dump(by_alias=True)
            assert malformed["isError"] is True

            resources = (
                await session.list_resources()
            ).model_dump(by_alias=True)["resources"]
            resource_uris = {resource["uri"] for resource in resources}
            assert resource_uris == {
                "calculator://operations",
                "calculator://numeric-limits",
            }
            limits = (
                await session.read_resource("calculator://numeric-limits")
            ).model_dump(by_alias=True)
            assert "100 decimal digits" in limits["contents"][0]["text"]

            prompts = (
                await session.list_prompts()
            ).model_dump(by_alias=True)["prompts"]
            prompt_names = {prompt["name"] for prompt in prompts}
            assert prompt_names == {
                "calculator_explain_operation",
                "calculator_practice",
            }
            explanation = (
                await session.get_prompt(
                    "calculator_explain_operation", {"operation": "add"}
                )
            ).model_dump(by_alias=True)
            assert "worked example" in str(explanation)
            practice = (
                await session.get_prompt(
                    "calculator_practice",
                    {"operation": "divide", "difficulty": "beginner"},
                )
            ).model_dump(by_alias=True)
            assert "practice question" in str(practice)


def test_official_client_discovers_and_calls_stdio_subprocess():
    asyncio.run(exercise_stdio_server())
