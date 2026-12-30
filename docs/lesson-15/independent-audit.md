# Lesson 15 Independent Audit

## Scope

The independent Repository Tester and Repository Reviewer examined the
uncommitted Lesson 15 tree in
`/Users/philippegodfroy/Developer/copilot-leerpad`, branch
`lesson-15/autonomous-agent-workflows`, against baseline
`ff195a19cb024e023f5e699200f46255dea0c7b1`. Both inspected untracked files.
Their results are independent agent findings, not formal human approval.

## Findings and remediation

1. The first Reviewer found that a correctly shaped but incorrect Calculator
   result could succeed. Expected operation/result criteria and a regression
   test now fail the step and persist the discrepancy.
2. The first Tester found mixed `$ref` objects behaved differently in runtime
   and JSON Schema. Both now reject reference objects containing extra keys.
3. A later Reviewer found success-criteria types and whitespace objectives
   diverged between runtime and schema. Contract version 3 now requires
   bounded, non-whitespace objectives; the schema constrains arithmetic
   results to numbers and classifier results/tolerance to the runtime's
   supported values. Regression tests validate both paths.
4. The final Reviewer found a 1,001-digit expected integer could raise
   `OverflowError` during matching and leave execution active. Matching now
   checks exact equality first and treats an overflowing tolerance comparison
   as a mismatch. An engine regression verifies failure evidence and terminal
   `FAILED` workflow/step states.

## Final independent results

- **Tester: PASS.** `python -m pytest -v`: 219 passed, 1 existing AnyIO
  deprecation warning. Both validators, whitespace checks, Calculator CLI,
  wheel/entry-point smoke, and all three actual MCP stdio examples passed.
- **Reviewer: PASS.** No remaining evidence-backed findings. The reviewer
  confirmed the oversized-integer fix, schema/runtime parity fixes, and the
  explicit documentation that evidence requirements are not completion
  gates.

The token-pattern match in the security test is an intentional synthetic
fixture used to verify secret-shaped evidence is rejected, not a real
credential.

## Not verified

The audits did not verify GitHub Actions across Python 3.11–3.14, CodeQL,
gh-aw compilation/execution, native agent execution, a production human
approval provider, or live MCP subprocess cleanup under timeout/cancellation.
No GitHub or other external write was performed.
