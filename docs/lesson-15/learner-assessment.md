# Learner Challenge — Status: **PENDING**

This is a learning activity, not evidence that a learner has completed it.
Record conclusions only after running and reviewing the work. The challenge
and learner status remain **PENDING**.

## Part A: contract and planning

1. Create a workflow with three Calculator steps and one direct output
   reference.
2. Show that the planner produces a stable order when two steps are ready at
   the same time.
3. Add a cycle, an unknown dependency, and an indirect output reference;
   verify that each is rejected.
4. Add objective, scope, allowed tools, evidence requirements, a task role,
   acceptance criteria, and a handoff with its own objective. Explain which
   fields are descriptive data and which fields the engine actually enforces.

## Part B: recovery and authorization

1. Run a workflow with an injected transient error; inspect attempt evidence
   and bounded backoff.
2. Add `approval_scope`; verify that no Calculator tool runs without a
   provider.
3. For the exercise only, use the simulated provider and explain why its
   receipt does not prove human approval.
4. Interrupt a safe Calculator step and describe recovery. Explain why the
   same replay strategy must not automatically apply to an external write.
5. Change a valid Calculator result while keeping its shape correct. Verify
   that the expected-output criterion fails the step and records a
   discrepancy.

## Part C: security review

Answer with references to concrete code and tests:

- Which fields determine the process and MCP tool name? Can workflow JSON
  change either?
- How are malformed and well-formed-but-wrong tool results distinguished?
- What can a SQLite checksum detect, and which attacker is outside its
  guarantee?
- Why can SQLite and an external MCP process not promise exactly-once calls?
- Why do task roles and handoffs not constitute native agent execution?

## Multiple-choice questions

Choose one answer for each question.

1. What must be true before a step can be marked successful?
   - A. The tool returned any JSON object.
   - B. The structured output matches the declared expected operation/result.
   - C. The task role is `reviewer`.
   - D. The tool call was attempted only once.
2. What does a handoff's `APPROVED` status mean in this local contract?
   - A. A human has authenticated through GitHub.
   - B. The engine has launched a Copilot subagent.
   - C. It is handoff data; it is not a verified provider receipt.
   - D. The task is guaranteed to succeed.
3. Which action can a workflow execute?
   - A. Any action name contained in the JSON.
   - B. A fixed Calculator MCP tool that passes validation.
   - C. Any Python function named by a task role.
   - D. Any shell command in an evidence field.
4. When is an in-flight Calculator operation replayed?
   - A. For every external API request.
   - B. Only after a person edits the database.
   - C. During safe recovery of these side-effect-free, allowlisted operations.
   - D. Never, even when a saved result is missing.
5. What does `continue_independent` do after a regression case fails?
   - A. It reports workflow success regardless of discrepancies.
   - B. It skips every remaining step.
   - C. It runs eligible independent cases, records failures, and ends failed.
   - D. It retries all cases without a limit.

## Short-answer questions

1. Describe the exact supported `$ref` form and why mixed reference objects
   are rejected.
2. Name the fields bound by an approval receipt.
3. Explain how an expected-output mismatch appears in failure evidence.
4. State two metrics that distinguish tool calls from workflow steps.
5. Identify one limit of checksum-based SQLite evidence.

## Completion

Run the relevant workflow tests and request a review. Keep observed results in
a separate evidence record; do not mark PASS without actual command output.
No assessment result or learner completion has been recorded.
