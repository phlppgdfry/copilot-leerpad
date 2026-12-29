#!/usr/bin/env python3
"""Run 100 deterministic calculator calls over the official MCP stdio client."""

from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
CALL_COUNT = 100


async def benchmark() -> dict[str, float | int]:
    """Measure sequential round-trip latency for deterministic local additions."""
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "calculator_mcp"],
        cwd=ROOT,
    )
    durations: list[float] = []
    async with stdio_client(parameters) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            for value in range(CALL_COUNT):
                started = time.perf_counter()
                response = await session.call_tool(
                    "calculator_add",
                    {"first": value, "second": 1},
                )
                durations.append(time.perf_counter() - started)
                result = response.model_dump(by_alias=True)
                expected = {"operation": "add", "result": value + 1}
                if result.get("structuredContent") != expected:
                    raise RuntimeError(
                        f"Unexpected response for input {value}: {result!r}"
                    )

    return {
        "calls": len(durations),
        "total_seconds": sum(durations),
        "mean_milliseconds": statistics.mean(durations) * 1000,
        "median_milliseconds": statistics.median(durations) * 1000,
        "max_milliseconds": max(durations) * 1000,
    }


def main() -> int:
    report = asyncio.run(benchmark())
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
