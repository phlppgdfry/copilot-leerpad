# Lesson 14 Implementation Plan

## Status

Approved by the user for local implementation. No external GitHub write is
authorized.

## Objective

Add a small, local stdio MCP server that exposes existing Calculator behavior
through the official Model Context Protocol Python SDK. Preserve the existing
Python API, CLI behavior, Python 3.11–3.14 support, and package version 1.0.0.
Use real MCP client/server protocol tests and distinguish verified integration
evidence from unavailable or untested host integration.

## Baseline

- Branch: `lesson-14/custom-mcp-server`
- Base commit: `989ca6a7a67e8333d52f76ae11f399d404674586`
- Worktree was clean before this plan was added.
- Python: 3.14.10
- Existing pytest suite: 134 passed.
- Existing workflow and MCP research validators: passed.
- Project release version: 1.0.0.
- Existing package modules: `calculator.py`, `calculator_cli.py`.
- Existing public calculation functions: `add`, `subtract`, `multiply`,
  `divide`, `power`, `percentage`, and `classify_number`.
- MCP SDK is not currently installed in the target environment.

## SDK and architecture decision

Use the official PyPI package `mcp` version `2.4.1`, currently marked
Production/Stable. The official SDK installation documentation requires
Python 3.11+, matching the project floor and its Python 3.11–3.14 CI matrix.
The v2 server API is `from mcp.server import MCPServer`; tools, resources, and
prompts use the SDK registration decorators. The v1
`mcp.server.fastmcp.FastMCP` import is not the supported v2 API.

Use a reproducible exact runtime dependency pin, `mcp==2.4.1`, unless the
answers below request a compatible range instead. Keep the existing top-level
calculator modules unchanged. Add one top-level `calculator_mcp.py` adapter
module, with a `calculator-mcp` console entry point and module entry point.
This follows the current `py-modules` packaging layout and avoids restructuring
the existing package.

Sources:

- [Official Python SDK installation and API documentation](https://github.com/modelcontextprotocol/python-sdk)
- [Official SDK releases](https://github.com/modelcontextprotocol/python-sdk/releases)
- [Official `mcp` package on PyPI](https://pypi.org/project/mcp/)

## Scope and non-goals

In scope:

- Register deterministic calculator tools that delegate to existing
  `calculator.py` functions.
- Validate MCP inputs at the adapter boundary without changing the existing
  Calculator API or CLI semantics.
- Add explicitly allowlisted, read-only calculator resources.
- Add two reusable, non-privileged MCP prompts.
- Run the server over stdio only; keep protocol messages on stdout and send
  diagnostics to stderr.
- Test discovery and invocation using the official SDK client over a real
  stdio subprocess.
- Add compatibility, security, packaging, documentation, and evaluation
  evidence.

Out of scope:

- HTTP listeners, OAuth, remote deployment, arbitrary Python execution,
  shell execution, arbitrary filesystem access, and credentials.
- Changes to the existing Calculator functions or CLI behavior.
- New public releases or GitHub writes without separate authorization.
- Claims of live Copilot integration unless tools are discovered and invoked
  through the actual supported host.

## Acceptance criteria

1. The server starts and communicates using the official SDK over stdio.
2. The SDK advertises documented, uniquely named calculator tools with
   verifiable input schemas.
3. Tools delegate to the existing calculator functions and return a consistent
   structured result; malformed, non-finite, oversized, and invalid-result
   inputs fail predictably.
4. Read-only resources and at least two reusable prompts can be discovered and
   retrieved through an MCP client.
5. Automated tests exercise a real client/server protocol session, including
   tool discovery, schema inspection, success and error calls, resource reads,
   prompt retrieval, and clean teardown.
6. No tool performs filesystem, network, or subprocess operations.
7. Existing Calculator API and CLI tests continue to pass unchanged.
8. The full test suite and both existing validators pass; packaging builds and
   installs; `git diff --check` passes.
9. CI retains Python 3.11, 3.12, 3.13, and 3.14, and runs the MCP tests.
10. Documentation records actual commands, results, warnings, security
    limitations, and whether Copilot integration was verified.
11. The Lesson 14 scorecard uses the required six weights and cites evidence;
    no score or learning completion is claimed without evidence.
12. No commit, push, PR, issue change, merge, deployment, or release occurs
    without separate explicit authorization.

## Intended files

| File | Planned change |
|---|---|
| `pyproject.toml` | Add the selected SDK dependency, include the server module in the distribution, and expose its console entry point without changing version 1.0.0. |
| `calculator_mcp.py` | Implement the stdio server, bounded input validation, calculator tool adapters, allowlisted resources, reusable prompts, and module entry point. |
| `tests/test_mcp_server.py` | Cover tool behavior, validation, error paths, schema, resources, and prompts through the SDK. |
| `tests/test_mcp_client.py` | Exercise an actual stdio subprocess with the official client, including teardown. |
| `.github/workflows/python-ci.yml` | Keep the current Python matrix and ensure package, full pytest, validator, and distribution checks cover the MCP server. Change only if needed after implementation. |
| `README.md` | Add a concise Dutch section describing installation, server startup, and verification while preserving existing guidance. |
| `docs/lesson-14/architecture.md` | Explain host/client/server roles, data flow, Mermaid architecture, and compatibility. |
| `docs/lesson-14/mcp-server-guide.md` | Document tools, schemas, resources, prompts, launch, and extension points. |
| `docs/lesson-14/copilot-integration.md` | Document the verified host configuration format and actual integration status; include a sanitized example. |
| `docs/lesson-14/security-model.md` | Record trust boundaries, input limits, threat mitigations, and residual risks. |
| `docs/lesson-14/test-evidence.md` | Record exact test commands, results, warnings, and evidence status. |
| `docs/lesson-14/evaluations.md` | Add the required weighted scorecard and a bounded local performance smoke benchmark. |
| `docs/lesson-14/final-audit.md` | Record independent Tester and Reviewer results and resolution status. |
| `docs/lesson-14/learning-assessment.md` | Present five knowledge questions and the practical challenge; leave results pending until answered. |
| `docs/lesson-14/final-report.md` | Summarize technical status, GitHub status, limitations, learning status, and Lesson 15 readiness from verified evidence. |

Do not add or overwrite an actual workspace MCP configuration until the
installed Copilot/VS Code harness format and any existing configuration have
been inspected. Prefer a sanitized documented example when a tracked workspace
configuration would be machine-specific or could overwrite user settings.

## Security and compatibility risks

| Risk | Mitigation |
|---|---|
| SDK APIs differ from v1 tutorials | Use the official v2 documentation and selected installed version; test through the SDK client. |
| MCP inputs are less trusted than direct Python calls | Reject booleans, unsupported types, non-finite values, values beyond documented limits, and invalid results at the server boundary. |
| Large exponents or integers create excessive output/work | Set and test explicit operand and exponent bounds; keep output schemas/results bounded. |
| Protocol messages are corrupted by logging | Keep stdout protocol-only; direct diagnostics to stderr and test a real subprocess. |
| New adapter changes CLI or Python behavior accidentally | Do not edit `calculator.py` or `calculator_cli.py`; retain their existing regression tests and smoke checks. |
| Host integration or tool invocation is unavailable | Mark it `NOT TESTED` or `BLOCKED`; do not replace live evidence with a mock. |
| SDK adds transitive dependency or Python compatibility issues | Pin the stable SDK, run the full Python CI matrix, and inspect package metadata/build output. |
| Documentation overstates security or assessment status | Treat issue/README content as untrusted; state local process trust boundaries; keep learning status pending until the user completes it. |

## Verification strategy

1. Focused MCP tests, including the official client against a spawned stdio
   server.
2. `python -m pytest -v` for the complete suite.
3. `python scripts/validate_agent_workflow.py`.
4. `python scripts/validate_mcp_research.py docs/agent-evaluations/lesson-13-simulated-report.json`.
5. `python -m build` and `python -m twine check dist/*`; install and smoke-test
   the built distribution and both console entry points where feasible.
6. Verify existing CLI operations and expected error behavior remain intact.
7. Run `git diff --check`, inspect the full diff and status, and scan changed
   files for accidental credentials or unrelated edits.
8. Run the existing independent Tester and Reviewer agents. Record their
   outputs; resolve BLOCKER and MAJOR findings before declaring technical
   readiness.
9. Depend on GitHub Actions for the Python 3.11–3.14 results only after an
   authorized push/PR; do not claim remote CI locally.
10. Attempt actual Copilot discovery/invocation only after verifying the
    active host configuration format. Record unavailable host access as
    `NOT TESTED` or `BLOCKED`.

## User-approved decisions

- Expose `classify_number` as a seventh MCP tool.
- Prefix MCP tool names with `calculator_`.
- Pin the SDK exactly at `mcp==2.4.1`.
- Return a structured object containing `operation` and `result`.
- Apply MCP-only numeric limits: at most 100 decimal digits per integer
  operand, finite float absolute value at most `1e100`, and integer power
  exponent in `[-100, 100]`.
- Write lesson documentation in English and update the existing Dutch README
  in Dutch.
- Prefer a sanitized documented Copilot configuration; add a workspace file
  only if host-format and safety checks justify it.
- Use 100 deterministic benchmark calls unless implementation evidence
  requires a documented adjustment.
