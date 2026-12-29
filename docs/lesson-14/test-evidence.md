# Lesson 14: Test and verification evidence

Commands below are run from the target repository root. Results are recorded
only after execution in this workspace; remote GitHub Actions and independent
agent results are not inferred.

## Focused MCP tests

Command:

```bash
python -m pytest -v tests/test_mcp_server.py tests/test_mcp_client.py
```

Result: **22 passed**, including a real official SDK client talking to a
spawned stdio server. The test discovers all seven tools, inspects generated
input/output schemas, invokes success and error paths, reads both resources,
retrieves both prompts, and exits through nested async context managers for
client/server teardown.

Environment: Python 3.14.10, MCP SDK 2.4.1. Pytest emitted an existing
`PytestRemovedIn10Warning` from the installed AnyIO pytest plugin concerning
its `CallSpec2` alias; it did not fail the test run.

## Full local suite and other checks

| Command | Result |
|---|---|
| `python -m pytest -v` | **156 passed**, 1 warning, Python 3.14.10 |
| `python scripts/validate_agent_workflow.py` | **Passed** |
| `python scripts/validate_mcp_research.py docs/agent-evaluations/lesson-13-simulated-report.json` | **Passed** |
| `python -m build` | **Passed**; built `calculator_cli-1.0.0.tar.gz` and `calculator_cli-1.0.0-py3-none-any.whl` |
| `python -m twine check dist/*` | **Passed** for wheel and source distribution |
| Built wheel installed in an isolated temporary virtual environment with declared dependencies; `calculator-cli add 2 3` | **Passed**, stdout `5` |
| Same installed wheel; `python -m calculator divide 12 3` | **Passed**, stdout `4.0` |
| Same installed wheel; `calculator-mcp` with stdin closed | **Passed**, exit 0, stdout and stderr empty |
| Editable-install CLI/MCP smoke (`calculator-cli add 2 3`, `python -m calculator divide 12 3`, `calculator-mcp` with stdin closed) | **Passed**; expected outputs and clean stdio EOF exit |

The initial isolated-wheel smoke script had an assertion typo that expected a
literal backslash sequence instead of the observed newline. The CLI itself
returned the expected `5\n`; the corrected isolated-wheel smoke command above
passed. The Python 3.14 environment also emitted pip's available-update notice
during isolated installation; installation and checks succeeded.

An initial rebuilt-wheel smoke used a separate virtual environment that did
not contain the SDK, so the `calculator-mcp` entry point failed with
`ModuleNotFoundError: No module named 'mcp'`. This was an incomplete smoke-test
environment, not a server defect. The final check installed the wheel and its
declared dependencies in a clean environment; the CLI and MCP EOF startup
checks then passed.

During test development, an intermediate JSON Schema assertion treated a
direct string-valued `type` as an iterable; the helper was corrected before the
final focused and full runs. A floating-point power test also initially
expected Python to raise on overflow, while the actual operation returned
infinity; the final assertion verifies the adapter rejects that invalid
result. These were test-harness expectation issues, not unresolved product
failures.

The full suite warning is from the installed AnyIO pytest plugin:
`PytestRemovedIn10Warning` for its `CallSpec2` alias. It does not originate in
the project and did not fail tests.

| Review check | Result |
|---|---|
| `git diff --check` | **Passed** |
| Added-file whitespace, final-newline, and 88-column check | **Passed**, 14 implementation and Lesson 14 documentation files |
| Scoped high-signal credential-marker scan | **Passed**, 17 scoped changed files; no token, access-key, or private-key markers found |

The credential scan was a local marker-pattern scan, not a general-purpose
secret-scanning product.

## GitHub CI and PR evidence

- PR: [#22](https://github.com/phlppgdfry/copilot-leerpad/pull/22), targeting
  `main`.
- Verified PR head: `125b07f6c16d38a87f46fa0373190aa8962e4ce7`;
  base SHA: `989ca6a7a67e8333d52f76ae11f399d404674586`.
- Python CI run
  [52619675832](https://github.com/phlppgdfry/copilot-leerpad/actions/runs/52619675832):
  **passed** on Python 3.11, 3.12, 3.13, and 3.14. Every matrix job completed
  the complete pytest suite, both repository validators, package build,
  distribution metadata check, and wheel/CLI/MCP entrypoint verification.
- CodeQL run
  [52619670474](https://github.com/phlppgdfry/copilot-leerpad/actions/runs/52619670474):
  **passed** for both `Analyze (actions)` and `Analyze (python)`. The aggregate
  CodeQL check also passed.
- `gh pr checks 22`: all seven reported checks passed.
- At verification, GitHub reported the PR `OPEN`, `MERGEABLE`, and
  `mergeStateStatus=CLEAN`. No formal GitHub review or review request was
  present (`reviewDecision` empty). The independent Reviewer agent report is
  separate and is not a formal human GitHub approval.
- The read-only branch protection endpoint reported that `main` is not
  protected. No merge was performed.
- The installed VS Code CLI is version 1.151.1, but no GitHub Copilot
  extension appeared in `code --list-extensions`; no workspace MCP config was
  added and live Copilot discovery/invocation remains **NOT TESTED**.

## Latest revalidation after schema correction

- `python -m pytest -q tests/test_mcp_server.py tests/test_mcp_client.py`:
  **22 passed**, 1 AnyIO warning.
- `python -m pytest -q`: **156 passed**, 1 AnyIO warning.
- `python scripts/validate_agent_workflow.py`: **passed**.
- `python scripts/validate_mcp_research.py docs/agent-evaluations/lesson-13-simulated-report.json`:
  **passed**.
- `git diff --check`: **passed**.
- Scoped credential-marker scan: **no matches**.
- `python scripts/benchmark_mcp.py`: 100/100 result objects verified; latest
  measured values are recorded in `evaluations.md`.

## Independent audit and schema follow-up

The independent Tester reported **CONDITIONAL PASS** on Python 3.14.10:
156 tests and 22 focused MCP tests passed, both validators passed, package
build/metadata and installed-wheel CLI/MCP smoke checks passed, and the
100-call benchmark passed. Remaining conditional items were Python 3.11–3.13
and remote CI, plus live Copilot registration/invocation.

The independent Reviewer reported no BLOCKER or MAJOR findings and identified
one MINOR gap: numeric constraints were enforced at runtime but absent from
the advertised schemas, and `operation` was an unrestricted string. The
adapter now annotates numeric parameters with schema bounds and exposes
`operation` as an enum. The real subprocess-client test asserts the exact
required arguments, exactly integer and number alternatives, their bounds,
and the operation enum. A narrow independent follow-up Reviewer found no
meaningful issue and confirmed the prior MINOR finding resolved. The follow-up
Tester passed the protocol test; the Tester noted a test-strength gap around
additional schema alternatives, which was closed and revalidated by requiring
exactly two alternatives and exact argument-property sets.

## Evidence limits

- CI is verified for PR #22; the PR remains open and unmerged.
- The SDK subprocess protocol test verifies local MCP interoperability, not
  Copilot discovery or use.
