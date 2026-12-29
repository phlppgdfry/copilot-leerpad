# Lesson 14: Learning assessment

**Status: PENDING learner response.** These questions are for the learner;
implementation evidence does not establish learning completion.

## Knowledge questions

Choose one answer for each question.

1. What role does the MCP server play between an MCP host and the existing
   calculator functions?
   - A. It replaces the host and calculates answers using a language model.
   - B. It advertises tools and translates MCP requests into calls to the
     existing calculator functions.
   - C. It stores every request in a local database.
   - D. It gives the host unrestricted access to the Python interpreter.

2. Why does the adapter reject `bool` even though Python treats it as an
   `int` subclass?
   - A. JSON does not support booleans.
   - B. Boolean values are accepted only by the CLI.
   - C. A boolean is not an intentional numeric operand for this MCP contract,
     so it is rejected explicitly rather than silently used as 0 or 1.
   - D. The MCP SDK cannot represent booleans.

3. What is the purpose of publishing numeric bounds in tool schemas as well
   as checking them in the server?
   - A. Schemas inform clients about valid inputs; server validation remains
     the enforcement boundary.
   - B. Once a schema has bounds, server-side validation is unnecessary.
   - C. Schemas prevent a user from changing the calculator's Python API.
   - D. Bounds are needed only to format tool results.

4. Which statement correctly distinguishes resources from prompts?
   - A. Resources execute calculator operations; prompts grant access to
     files.
   - B. Resources expose allowlisted read-only content; prompts provide
     reusable text templates and do not enforce permissions.
   - C. Prompts are authentication policies; resources are tool calls.
   - D. Resources and prompts are identical MCP features.

5. Why does a real stdio client/server test provide evidence that a direct
   Python function test cannot?
   - A. It proves that a language model always chooses the correct tool.
   - B. It exercises process startup, MCP initialization/discovery, protocol
     schemas and messages, and teardown across the transport boundary.
   - C. It proves the server is secure against every local process.
   - D. It guarantees GitHub Actions will pass on every Python version.

## Practical challenge

Add a `calculator_absolute_difference` MCP capability that reports the
nonnegative distance between two supported numeric values. Keep it MCP-only;
do not change the existing CLI or direct Python API. Before coding, describe
the input bounds and schema, structured `operation`/`result` output, behavior
for invalid/non-finite values and out-of-range results, and where the tool
will appear in the allowlisted operation reference.

Then add focused boundary tests and an official-client stdio test that
discovers the new tool, checks its schema, and invokes it for positive,
negative, and equal operands. Update the user-facing guide and verify the
existing tests still pass. Do not copy a complete implementation from this
lesson; submit your design, diff, and test evidence for review.

Learner answers, knowledge-check result, challenge result, and completion
date: **PENDING**.
