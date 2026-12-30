# Lesson 15 Test Evidence

## Verified checkout

- Repository: `/Users/philippegodfroy/Developer/copilot-leerpad`
- Branch: `lesson-15/autonomous-agent-workflows`
- Base commit: `ff195a19cb024e023f5e699200f46255dea0c7b1`
- Implementation commit: `bcf2cc04df122b44b396215c8697862e5ec38f93`
- PR at CI verification: #25, head `d2233d30a5d149ffc7121d7747ca1197b2888231`
- Runtime: macOS, Python 3.14.10, MCP SDK 2.4.1
- PR: https://github.com/phlppgdfry/copilot-leerpad/pull/25

## Automated checks

| Check | Result |
| --- | --- |
| `python -m pytest -v` — parent run | 219 passed, 1 warning, 9.08s |
| `python -m pytest -v` — independent Tester | 219 passed, 1 warning, 15.63s |
| Final committed-tree `python -m pytest -q` | 219 passed, 1 warning, 16.74s |
| `python scripts/validate_agent_workflow.py` | Passed |
| `python scripts/validate_mcp_research.py docs/agent-evaluations/lesson-13-simulated-report.json` | Passed; report valid and read-only |
| `git diff --check` and an untracked-file whitespace scan | Passed; the scan covered 32 untracked files |
| GitHub Python CI | Passed on Python 3.11, 3.12, 3.13, and 3.14 |
| GitHub CodeQL | `Analyze (actions)`, `Analyze (python)`, and combined CodeQL checks passed |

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
evidence is rejected; it is not a credential. The commit-time Gitleaks hook
passed after the other synthetic key fixture was expressed without a literal
key/value secret pattern. No real credential was found.

Local validation ran on macOS/Python 3.14.10; GitHub Python CI passed on
3.11–3.14 and CodeQL passed on the PR. gh-aw, native agent execution, and a
production human approval provider were not run. Timeout/cancellation cleanup
was not separately asserted against a live MCP subprocess.
