# Lesson 14: Security and trust model

## Scope and trust boundary

The MCP server is a local child process. Tool arguments are treated as
untrusted input even when a host normally asks for user approval. The server
limits inputs and results, but it does not authenticate the local user or
provide an operating-system sandbox. The host controls whether to expose and
invoke tools; host approval is not a substitute for server-side validation.

## Allowed capabilities

- Seven deterministic operations delegated to existing calculator functions.
- Two static, read-only resource URIs.
- Two reusable prompts with fixed allowlisted choices.
- MCP stdio only; stdout carries protocol messages and no application output.

No tool opens files, accesses the network, starts subprocesses, evaluates
arbitrary Python or shell, reads credentials, or writes state. No HTTP, SSE,
or streamable-HTTP transport is configured or started.

## Numeric validation

The MCP adapter rejects booleans and non-numeric types; NaN and both
infinities; integer operands/results beyond 100 decimal digits; and float
operands/results with absolute value above `1e100`. Power additionally requires
an integer exponent between -100 and 100 inclusive. Division/percentage by
zero and zero raised to a negative exponent are rejected. Arithmetic
overflow, non-finite results, and over-limit results produce a tool error;
they are never serialized as success-shaped data.

Typed strict SDK schemas and explicit adapter checks are both used. SDK
argument-validation failures and expected adapter failures are returned as
tool errors. The MCP bounds do not alter direct Python or CLI calculations.

## Static content and prompt injection

Resources are constants keyed by exact allowlisted URIs; there are no path
parameters or filesystem-backed resources. Prompt arguments are checked
against fixed operation/difficulty sets. A host may still combine returned
prompt text with untrusted conversation content; the server cannot control
host-side prompt interpretation.

## Residual risks

- A malicious or compromised local MCP host can launch or misuse local
  processes independently of this server.
- The process inherits the launch environment and filesystem permissions of
  its user. This implementation itself does not access those capabilities.
- Numeric bounds limit outputs and common excessive work, but do not constitute
  a general resource sandbox.
- Installing the pinned SDK introduces its transitive dependencies; dependency
  maintenance and future SDK updates require review.
- Live Copilot approval, discovery, and invocation have not been tested; see
  [integration status](copilot-integration.md).
