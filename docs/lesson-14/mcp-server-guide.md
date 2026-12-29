# Lesson 14: Local MCP server guide

## Install and launch

Use Python 3.11 or newer. Install into the same environment the MCP host will
use:

```bash
python -m pip install .
calculator-mcp
```

The module alternative is `python -m calculator_mcp`. Both start the same
stdio-only server and wait for an MCP client. Do not launch it in a terminal
that expects human-readable output: stdout carries only protocol data.

## Tools

Every tool name begins with `calculator_`. Numeric fields accept JSON integer
or number values, with strict runtime validation (booleans are not numbers for
this interface). Each success is a structured object with `operation` and
`result`.

| Tool | Required numeric arguments | `operation` result label |
|---|---|---|
| `calculator_add` | `first`, `second` | `add` |
| `calculator_subtract` | `first`, `second` | `subtract` |
| `calculator_multiply` | `first`, `second` | `multiply` |
| `calculator_divide` | `first`, `second` | `divide` |
| `calculator_power` | `base`, integer `exponent` | `power` |
| `calculator_percentage` | `value`, `total` | `percentage` |
| `calculator_classify_number` | `value` | `classify_number` |

Example success payload:

```json
{
  "operation": "add",
  "result": 5
}
```

The server rejects booleans, unsupported types, NaN and infinities, integers
larger than 100 decimal digits, and floats with absolute value above `1e100`.
Power exponents must be integers in `[-100, 100]`. Numeric results are checked
against the same integer and float magnitude limits. Division and percentage
by zero, zero to a negative exponent, and arithmetic overflow fail as tool
errors rather than returning an invalid result. These limits apply only at the
MCP boundary; the original direct Python and CLI behavior is unchanged.

The SDK generates the actual schemas from the typed tool functions. The
published schemas include the integer, float, and exponent bounds and enumerate
the supported `operation` labels. The real-client test checks these input and
output constraints as well as runtime validation; see
[test evidence](test-evidence.md).

## Static resources

| URI | Content |
|---|---|
| `calculator://operations` | Allowlisted operation names |
| `calculator://numeric-limits` | Static documented numeric limits |

There are no resource templates, path arguments, file access, or network
access.

## Reusable prompts

| Prompt | Arguments | Purpose |
|---|---|---|
| `calculator_explain_operation` | `operation` | Request a short beginner explanation and worked example for one allowlisted operation. |
| `calculator_practice` | `operation`, optional `difficulty` | Request one bounded arithmetic practice question without revealing its answer. |

Prompt choices are validated against fixed operation and difficulty
allowlists. These are templates for an MCP host; they do not execute actions.

## Extension points

Add a tool only when it delegates to an existing or deliberately reviewed
calculator operation, defines typed inputs and a structured result, and has
boundary tests. Keep resources static and allowlisted. Do not add a generic
Python evaluator, filesystem or shell access, HTTP transport, credentials, or
host configuration as an incidental extension.
