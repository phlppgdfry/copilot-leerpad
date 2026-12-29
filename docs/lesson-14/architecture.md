# Lesson 14: Architecture

## Components and trust boundaries

The calculator MCP server is a local adapter around the unchanged
`calculator.py` functions. An MCP host (such as an editor) starts the server as
a child process and exchanges JSON-RPC messages over the child's standard
input/output. The official SDK handles the MCP framing and request lifecycle.
The host, not this server, decides which tools to show or invoke.

```mermaid
flowchart LR
    H["MCP host / user consent"]
    C["Official MCP client"]
    S["calculator-mcp process<br/>stdio only"]
    V["Input/result boundary<br/>type and size checks"]
    A["calculator.py<br/>existing functions"]
    R["Static allowlisted<br/>resources and prompts"]

    H -->|"launches local child"| S
    C <-->|"MCP JSON-RPC over stdin/stdout"| S
    S --> V
    V --> A
    S --> R
    A -->|"structured result"| V
    V --> S
```

In tests, the test process acts as the MCP client and starts a real server
subprocess. The server does not connect to a host on its own. Diagnostic
logging, if emitted by the SDK, belongs on stderr; stdout is reserved for MCP
protocol traffic.

## Request flow

1. The host starts `calculator-mcp` or `python -m calculator_mcp`.
2. The SDK performs MCP initialization and advertises the registered tools,
   resources, and prompts.
3. A tool request is schema-validated by the SDK, then independently checked
   at the adapter boundary for strict numeric types and numeric limits.
4. The adapter delegates to the existing calculator function.
5. It rejects out-of-range results and returns the stable object
   `{"operation": "...", "result": ...}`.

Resources contain static strings. Prompts are fixed templates with allowlisted
choices; neither performs calculations, reads files, or invokes tools.

## Compatibility

The adapter is an additional top-level `calculator_mcp.py` module in the
existing setuptools `py-modules` layout. It does not change calculator
business logic, CLI parsing, existing Python imports, or release version
`1.0.0`. MCP-only bounds are enforced only in the adapter. Python 3.11–3.14
remain the supported matrix.
