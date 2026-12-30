# Lesson 15 Evaluation Scorecard

The rubric weights and 0–5 ratings follow the Lesson 15 master prompt.
Weighted points are `weight × rating ÷ 5`.

| Dimension | Weight | Rating | Points | Evidence and deduction |
| --- | ---: | ---: | ---: | --- |
| Workflow correctness | 25% | 4/5 | 20 | Typed workflow/step contracts, deterministic DAG planning, output matching, failure evidence, and regressions pass. Callers supply typed steps; there is no natural-language decomposition, and `evidence_requirements` is validated metadata rather than a completion gate. |
| State consistency and recovery | 20% | 4.5/5 | 18 | Central FSM, SQLite transitions, persisted attempts, restart/recovery, retry limits, and terminal-state regressions pass. Exactly-once execution across SQLite and MCP is not promised; live subprocess cleanup under cancellation/timeout was not separately asserted. |
| Security and authorization | 20% | 4/5 | 16 | Fixed local tool allowlist, strict validation, approval receipt binding, security tests, and no real secret findings. Approval is provider-bound but only a simulated provider is included; SQLite checksums are not cryptographic protection. |
| Tool/MCP integration | 15% | 5/5 | 15 | Installed wheel ran the pipeline, seven-case regression workflow, and retry example over the official Calculator MCP stdio client. All succeeded with expected outputs and zero discrepancies. |
| Testing and evidence | 10% | 5/5 | 10 | 219 local tests, both validators, whitespace checks, and package smoke pass. GitHub Python CI passes on 3.11–3.14 and CodeQL passes. One existing AnyIO deprecation warning remains. |
| Maintainability and documentation | 10% | 4/5 | 8 | Versioned schema, architecture/state/persistence/security/MCP/gh-aw documentation, evidence, audit, scorecard, and pending learning assessment are present. gh-aw and native multi-agent execution remain unverified; the evidence declaration is explicitly documented as non-gating. |
| **Total** | **100%** |  | **87/100** | **Meets the numeric PASS threshold; overall verdict remains CONDITIONAL PASS because external integrations and production authorization are unverified.** |

## Verdict

**CONDITIONAL PASS — 87/100.** No unresolved BLOCKER or MAJOR finding remains,
and the mandatory local tests, validators, persistence/recovery tests,
approval-gate tests, repeatable execution, and real MCP workflow passed.
GitHub Python CI passed on 3.11–3.14, and CodeQL passed. Full PASS is withheld
because gh-aw execution, native agent orchestration, and production human
approval are unverified. The non-gating semantics of `evidence_requirements`
and the requirement for callers to provide typed steps are also documented
limitations.
