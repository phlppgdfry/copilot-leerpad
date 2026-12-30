# Lesson 15 Test Evidence

## Verified checkout

- Repository: `/Users/philippegodfroy/Developer/copilot-leerpad`
- Branch: `lesson-15/autonomous-agent-workflows`
- HEAD: `ff195a19cb024e023f5e699200f46255dea0c7b1` (baseline; no commit created)
- Runtime: macOS, Python 3.14.10, MCP SDK 2.4.1
- Changes remain local, uncommitted, and unstaged.

## Automated checks

| Check | Result |
| --- | --- |
| `python -m pytest -v` — parent run | 219 passed, 1 warning, 9.08s |
| `python -m pytest -v` — independent Tester | 219 passed, 1 warning, 15.63s |
| `python scripts/validate_agent_workflow.py` | Passed |
| `python scripts/validate_mcp_research.py docs/agent-evaluations/lesson-13-simulated-report.json` | Passed; report valid and read-only |
| `git diff --check` and an untracked-file whitespace scan | Passed; the scan covered 28 untracked files |

The warning comes from the installed AnyIO pytest plugin importing
`_pytest.python.CallSpec2`, renamed to `CallSpec` and scheduled for removal in
pytest 10. It is an existing environment warning, not a test failure.

The regression suite includes cases for a forged but well-shaped result,
runtime/JSON Schema parity, strict `$ref` objects, handoff objectives, and a
1,001-digit expected integer. The oversized-number engine case records
`expected_output_mismatch` and leaves both workflow and step terminally
`FAILED`, rather than `RUNNING`.

## Package and executable workflow checks

Built an sdist and wheel using `python -m build --no-isolation --outdir` with
a temporary output directory. Installed the wheel into a disposable virtual
environment using `pip install --no-deps`; a temporary `.pth` file exposed the
already-installed MCP SDK from the active Python environment. This verified
the packaged entry points and actual MCP stdio calls without resolving or
installing dependencies from the network. It is not a clean dependency
resolution test.

The installed `workflow-engine-demo` entry point produced:

```text
calculator-pipeline-v1: SUCCEEDED; steps=2, attempts=2, tool_invocations=2, discrepancies=0
regression-analysis-v1: SUCCEEDED; steps=7, attempts=7, tool_invocations=7, discrepancies=0
failure-recovery-v1: SUCCEEDED; steps=1, attempts=2, tool_invocations=2, discrepancies=0
```

The installed `calculator-cli add 2 3` returned `5`. Source CLI compatibility
checks returned `5` for addition, `-5` for subtraction, `-10.0` for mixed
float multiplication, and `4.0` for division. The independent Tester also
verified division by zero returns the expected error and exit code 1.

## Security and coverage limits

A credential-pattern scan reported one match at
`tests/test_workflow_security.py:74`. It is a synthetic GitHub
token-shaped value intentionally passed to a test that verifies secret-shaped
evidence is rejected; it is not a credential. No real credential was found.

Validation ran locally on Python 3.14.10 only. GitHub Actions, the Python
3.11–3.14 CI matrix, CodeQL, gh-aw, native agent execution, and a production
human approval provider were not run. Timeout/cancellation cleanup was not
separately asserted against a live MCP subprocess.
