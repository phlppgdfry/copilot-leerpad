# Calculator MCP Integration

## Fixed capability boundary

`workflow_engine/mcp.py` uses the official `mcp==2.4.1` SDK for stdio
transport and `ClientSession`. Process parameters are fixed in code: the
active Python interpreter starts `-m calculator_mcp` from the project root.
A workflow cannot choose the executable, arguments, working directory,
import, or MCP tool name.

The allowlist contains only:

- `calculator_add(first, second)`
- `calculator_subtract(first, second)`
- `calculator_multiply(first, second)`
- `calculator_divide(first, second)`
- `calculator_power(base, exponent)`
- `calculator_percentage(value, total)`
- `calculator_classify_number(value)`

The adapter validates exact argument names, strict numeric types, and bounds
before dispatch. Tools are discovered and called through the SDK. Structured
outputs must have the expected operation and result type, then match the
step's expected result. Tool text is never executed as an instruction.

## Lifecycle and timeout

Each call opens a local stdio client and session, initializes it, checks that
the requested fixed tool is available, and closes the context. The engine
applies the step timeout. Cancellation is propagated to the context managers
to clean up the session and subprocess.

No remote hosts or credentials are used. The actual local SDK stdio path is
covered by:

```bash
python -m pytest -v tests/test_workflow_mcp.py
```

## Limitations

The current tools are arithmetic functions and have no external writes. The
engine cannot call a model, Copilot agent, or human approval UI. This is not a
general MCP plugin loader; adding a tool requires a code change, schema review,
and tests. The existing `calculator_mcp.py` server is unchanged.

gh-aw is separate from this local MCP client. It is unavailable/unverified in
this checkout and is not used by these examples.
