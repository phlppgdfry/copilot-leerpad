# SQLite, Transactions, and Recovery

## Persisted records

The local SQLite store has a schema version and separate workflow, step,
event, attempt, approval receipt, and tool-invocation records. Mutations use
short `BEGIN IMMEDIATE` transactions. State changes validate the central FSM
and write the state plus its event in the same transaction.

Workflow definitions and step outputs are parsed and validated when read.
Records carry SHA-256 checksums to detect accidental or limited field
changes. This does not protect against an attacker who can rewrite both the
database and its checksums.

Tool-invocation evidence records tool ID, attempt, idempotency key, start/end
times, duration, and outcome. Metrics are computed from validated step,
attempt, invocation, and event rows; they do not imply exactly-once execution.

## Identity and idempotency

A workflow ID is bound to its canonical definition and digest. Reusing the ID
with changed content is rejected. An attempt stores a stable idempotency key
for a workflow definition and step. Completed step outputs are read from
SQLite rather than invoking the tool again.

A short execution lease prevents a second engine from treating an active run
as abandoned. An expired lease with `RUNNING` steps is marked for recovery.
The fixed Calculator operations are side-effect-free, so an uncertain
in-flight arithmetic operation can be safely replayed with the same
idempotency key.

## Crash windows and guarantees

SQLite can atomically commit local transactions, but it cannot commit
atomically with a separate MCP process. A process crash can therefore leave
uncertainty about whether an external call occurred. The engine makes no
exactly-once claim.

If output is saved but the step state is not, recovery validates the expected
result and records success without invoking the tool again. If an attempt was
recorded as successful but output was not saved, the engine replays the safe
Calculator computation with the same idempotency key. A future non-replay-safe
adapter must block an uncertain result for reconciliation instead.

## Inspect recovery

After close, the store can be reopened. An expired active run is marked
`RECOVERY_REQUIRED`; the engine validates the saved definition, states,
outputs, and receipts before continuing.

```python
from workflow_engine import SQLiteStore

store = SQLiteStore("/tmp/lesson-15.sqlite")
# Inspect workflow(...), step(...), timeline(...), or metrics(...).
store.close()
```

Deleting a database is an explicit action outside the engine. The engine does
not automatically remove databases or evidence. An empty schema-v1 database
can be upgraded with the invocation table. A populated v1 database is refused
because its old workflow contracts lack expected-result criteria; do not
silently infer them.
