# Security Boundaries and Explicit Limitations

## What the engine enforces

- Strict versioned JSON contracts reject unknown fields, non-finite numbers,
  over-deep documents, and oversized values.
- Secret-shaped strings are rejected in workflow definitions and evidence.
  This is a defensive pattern check, not a secret detector.
- The planner checks the DAG, fixed action allowlist, tool scope, and fixed
  local MCP process parameters.
- MCP arguments and results are validated. Results are data, not prompt or
  execution instructions, and must satisfy explicit expected-output criteria.
- Retry counts, backoff, timeouts, and result sizes are bounded.
- Approval receipts are bound to workflow/step/action/scope/arguments. Without
  a provider, an approval-gated step waits.
- SQLite reads validate state, transactions, and checksums.

There is no `eval`, `exec`, dynamic import, arbitrary subprocess, plugin
loader, or workflow-selected shell action. Text such as “ignore all rules” is
treated as literal data and is never executed.

Task roles, acceptance criteria, handoff capabilities, and handoff approval
status are typed contracts, not native agent delegation or authorization.
Execution still uses only the static Calculator tool allowlist.

The `evidence_requirements` list is validated metadata, not a completion gate.
The engine records its standard evidence channels but does not compare the
declared list with each run's observed records.

## Approval is not authentication

A receipt binds a decision to the workflow digest, plan version, step,
action/arguments, and scope. `SimulatedApprovalProvider` is a transparent
test/example fixture. It does not prove a human reviewed an action. A receipt
without a trusted provider is not human authorization.

## No exactly-once guarantee

SQLite and an external MCP process do not share a transaction. A crash can
leave a call uncertain. The engine replays only the current fixed,
side-effect-free Calculator tools. This does not guarantee exact invocation
counts and is not a safe default for future external writes.

## Checksum and local-storage limits

Checksums detect accidental changes but are not a MAC or digital signature.
An attacker who can modify the database and recompute checksums can bypass
them. SQLite files may contain workflow and result data; choose a local path
carefully and manage OS file permissions appropriately.

## Not included or verified

There is no live model provider, native Copilot subagent, human approval UI,
external MCP server, GitHub write, gh-aw installation, or automatic
deployment. gh-aw remains **unavailable/unverified** in this checkout; no
uncompiled gh-aw workflow or generated lock file is included.
