"""Versioned SQLite persistence, state validation, and audit evidence."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .contracts import (
    FailureEvidence,
    ToolInvocationEvidence,
    TOOL_OPERATIONS,
    Workflow,
    validate_json,
)
from .state import (
    StepState,
    TransitionEvidence,
    WorkflowState,
    transition,
)

SCHEMA_VERSION = 2
RUN_LEASE_SECONDS = 120.0
_CORRELATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_ERROR_CODE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,63}$")


class StoreError(RuntimeError):
    """Persistence operation failed or durable state failed validation."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _checksum(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


class SQLiteStore:
    """Small synchronous store; each mutation uses a short immediate transaction."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self.connection = sqlite3.connect(
            self.path, timeout=10, isolation_level=None, check_same_thread=False
        )
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA busy_timeout = 10000")
        self._initialize()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            yield self.connection
            self.connection.execute("COMMIT")
        except Exception:
            if self.connection.in_transaction:
                self.connection.execute("ROLLBACK")
            raise

    def _initialize(self) -> None:
        with self._transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS metadata "
                "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            row = db.execute(
                "SELECT value FROM metadata WHERE key='schema_version'"
            ).fetchone()
            if row is None:
                db.execute(
                    "INSERT INTO metadata(key, value) VALUES('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
            elif row["value"] == "1":
                # Version 2 adds an append-only invocation-evidence table.
                existing_workflow_table = db.execute(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type='table' AND name='workflows'"
                ).fetchone()
                if existing_workflow_table is not None and db.execute(
                    "SELECT 1 FROM workflows LIMIT 1"
                ).fetchone() is not None:
                    raise StoreError(
                        "database schema v1 contains workflow definitions without "
                        "expected-result criteria; export or recreate it explicitly."
                    )
                db.execute(
                    "UPDATE metadata SET value=? WHERE key='schema_version'",
                    (str(SCHEMA_VERSION),),
                )
            elif row["value"] != str(SCHEMA_VERSION):
                raise StoreError(
                    f"unsupported database schema version {row['value']}."
                )
            db.execute(
                """CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY,
                    definition TEXT NOT NULL,
                    digest TEXT NOT NULL,
                    state TEXT NOT NULL,
                    correlation_id TEXT NOT NULL,
                    checksum TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS steps (
                    workflow_id TEXT NOT NULL REFERENCES workflows(id),
                    id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    output TEXT,
                    checksum TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY(workflow_id, id)
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    workflow_id TEXT NOT NULL REFERENCES workflows(id),
                    at REAL NOT NULL,
                    kind TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    details TEXT NOT NULL,
                    checksum TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS attempts (
                    workflow_id TEXT NOT NULL,
                    step_id TEXT NOT NULL,
                    attempt INTEGER NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    finished_at REAL,
                    outcome TEXT NOT NULL,
                    error TEXT,
                    checksum TEXT NOT NULL,
                    PRIMARY KEY(workflow_id, step_id, attempt),
                    FOREIGN KEY(workflow_id, step_id) REFERENCES steps(workflow_id, id)
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS approvals (
                    workflow_id TEXT NOT NULL,
                    step_id TEXT NOT NULL,
                    receipt TEXT NOT NULL,
                    checksum TEXT NOT NULL,
                    PRIMARY KEY(workflow_id, step_id),
                    FOREIGN KEY(workflow_id, step_id) REFERENCES steps(workflow_id, id)
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS tool_invocations (
                    invocation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workflow_id TEXT NOT NULL,
                    step_id TEXT NOT NULL,
                    attempt INTEGER NOT NULL,
                    tool_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    finished_at REAL,
                    duration_seconds REAL,
                    outcome TEXT NOT NULL,
                    checksum TEXT NOT NULL,
                    FOREIGN KEY(workflow_id, step_id) REFERENCES steps(workflow_id, id)
                )"""
            )

    @staticmethod
    def _workflow_checksum(
        definition: str, digest: str, state: str, correlation_id: str,
        created_at: float, updated_at: float,
    ) -> str:
        return _checksum(
            [definition, digest, state, correlation_id, created_at, updated_at]
        )

    @staticmethod
    def _step_checksum(
        workflow_id: str, step_id: str, state: str, output: str | None, updated_at: float
    ) -> str:
        return _checksum([workflow_id, step_id, state, output, updated_at])

    @staticmethod
    def _event_checksum(
        workflow_id: str, at: float, kind: str, subject: str, details: str
    ) -> str:
        return _checksum([workflow_id, at, kind, subject, details])

    @staticmethod
    def _invocation_checksum(
        workflow_id: str, step_id: str, attempt: int, tool_id: str,
        idempotency_key: str, started_at: float, finished_at: float | None,
        duration_seconds: float | None, outcome: str,
    ) -> str:
        return _checksum(
            [
                workflow_id, step_id, attempt, tool_id, idempotency_key,
                started_at, finished_at, duration_seconds, outcome,
            ]
        )

    def _insert_event(
        self, db: sqlite3.Connection, workflow_id: str, at: float, kind: str,
        subject: str, details: dict[str, Any],
    ) -> None:
        if type(at) not in (int, float) or not math.isfinite(at):
            raise StoreError("event timestamp must be finite.")
        encoded = _canonical(validate_json(details))
        db.execute(
            "INSERT INTO events(workflow_id, at, kind, subject, details, checksum) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (
                workflow_id, at, kind, subject, encoded,
                self._event_checksum(workflow_id, at, kind, subject, encoded),
            ),
        )

    def create_or_recover(
        self, workflow: Workflow, digest: str, correlation_id: str, now: float
    ) -> tuple[WorkflowState, bool]:
        if not isinstance(correlation_id, str) or not _CORRELATION_ID.fullmatch(
            correlation_id
        ):
            raise StoreError("correlation_id must be a bounded identifier.")
        if type(now) not in (int, float) or not math.isfinite(now):
            raise StoreError("timestamp must be finite.")
        definition = workflow.to_json()
        if hashlib.sha256(definition.encode("utf-8")).hexdigest() != digest:
            raise StoreError("workflow digest does not match its definition.")
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM workflows WHERE id=?", (workflow.id,)
            ).fetchone()
            if row is None:
                state = WorkflowState.PENDING
                checksum = self._workflow_checksum(
                    definition, digest, state.value, correlation_id, now, now
                )
                db.execute(
                    "INSERT INTO workflows VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        workflow.id, definition, digest, state.value, correlation_id,
                        checksum, now, now,
                    ),
                )
                for step in workflow.steps:
                    step_state = StepState.PENDING.value
                    db.execute(
                        "INSERT INTO steps VALUES(?, ?, ?, NULL, ?, ?)",
                        (
                            workflow.id, step.id, step_state,
                            self._step_checksum(
                                workflow.id, step.id, step_state, None, now
                            ),
                            now,
                        ),
                    )
                self._insert_event(
                    db, workflow.id, now, "workflow_created", workflow.id,
                    {"digest": digest, "correlation_id": correlation_id},
                )
                return state, True

            self._validate_workflow_row(row)
            if row["digest"] != digest or row["definition"] != definition:
                raise StoreError("workflow ID already exists with a different definition.")
            state = WorkflowState(row["state"])
            if state in {
                WorkflowState.SUCCEEDED, WorkflowState.FAILED, WorkflowState.CANCELLED,
            }:
                return state, False
            if state == WorkflowState.RUNNING:
                if now - row["updated_at"] <= RUN_LEASE_SECONDS:
                    return state, False
                self._transition_workflow(db, row, WorkflowState.RECOVERY_REQUIRED, now)
                for step_row in db.execute(
                    "SELECT * FROM steps WHERE workflow_id=?", (workflow.id,)
                ).fetchall():
                    self.step(workflow.id, step_row["id"])
                    if StepState(step_row["state"]) == StepState.RUNNING:
                        self._transition_step(
                            db, step_row, StepState.RECOVERY_REQUIRED, now,
                            {"reason": "process_reopened_during_attempt"},
                        )
                state = WorkflowState.RECOVERY_REQUIRED
            return state, False

    def _validate_workflow_row(self, row: sqlite3.Row) -> None:
        expected = self._workflow_checksum(
            row["definition"], row["digest"], row["state"], row["correlation_id"],
            row["created_at"], row["updated_at"],
        )
        if expected != row["checksum"]:
            raise StoreError(f"workflow {row['id']} checksum mismatch.")
        try:
            workflow = Workflow.from_json(row["definition"])
            WorkflowState(row["state"])
        except (ValueError, TypeError) as error:
            raise StoreError(f"workflow {row['id']} has invalid persisted state.") from error
        if workflow.to_json() != row["definition"]:
            raise StoreError(f"workflow {row['id']} definition is not canonical JSON.")
        if workflow.id != row["id"]:
            raise StoreError(f"workflow row ID does not match its definition.")
        if hashlib.sha256(row["definition"].encode("utf-8")).hexdigest() != row["digest"]:
            raise StoreError(f"workflow {row['id']} definition digest mismatch.")

    def heartbeat(self, workflow_id: str, now: float) -> None:
        """Refresh the bounded execution lease without changing workflow state."""
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM workflows WHERE id=?", (workflow_id,)
            ).fetchone()
            if row is None:
                raise StoreError(f"workflow not found: {workflow_id}")
            self._validate_workflow_row(row)
            if WorkflowState(row["state"]) != WorkflowState.RUNNING:
                raise StoreError("only a running workflow can refresh its lease.")
            checksum = self._workflow_checksum(
                row["definition"], row["digest"], row["state"], row["correlation_id"],
                row["created_at"], now,
            )
            db.execute(
                "UPDATE workflows SET updated_at=?, checksum=? "
                "WHERE id=? AND state='RUNNING'",
                (now, checksum, workflow_id),
            )

    def workflow(self, workflow_id: str) -> dict[str, Any]:
        row = self.connection.execute(
            "SELECT * FROM workflows WHERE id=?", (workflow_id,)
        ).fetchone()
        if row is None:
            raise StoreError(f"workflow not found: {workflow_id}")
        self._validate_workflow_row(row)
        return dict(row)

    def step(self, workflow_id: str, step_id: str) -> dict[str, Any]:
        row = self.connection.execute(
            "SELECT * FROM steps WHERE workflow_id=? AND id=?",
            (workflow_id, step_id),
        ).fetchone()
        if row is None:
            raise StoreError(f"step not found: {workflow_id}/{step_id}")
        workflow = Workflow.from_json(self.workflow(workflow_id)["definition"])
        if step_id not in {step.id for step in workflow.steps}:
            raise StoreError(f"persisted step is not in workflow definition: {step_id}")
        expected = self._step_checksum(
            row["workflow_id"], row["id"], row["state"], row["output"], row["updated_at"]
        )
        if expected != row["checksum"]:
            raise StoreError(f"step {step_id} checksum mismatch.")
        try:
            StepState(row["state"])
            if row["output"] is not None:
                validate_json(json.loads(row["output"]))
        except (ValueError, TypeError) as error:
            raise StoreError(f"step {step_id} has invalid persisted data.") from error
        return dict(row)

    def _transition_workflow(
        self, db: sqlite3.Connection, row: sqlite3.Row,
        target: WorkflowState, now: float,
    ) -> None:
        current = WorkflowState(row["state"])
        transition(current, target.value)
        checksum = self._workflow_checksum(
            row["definition"], row["digest"], target.value, row["correlation_id"],
            row["created_at"], now,
        )
        db.execute(
            "UPDATE workflows SET state=?, updated_at=?, checksum=? WHERE id=? AND state=?",
            (target.value, now, checksum, row["id"], current.value),
        )
        evidence = TransitionEvidence(
            "workflow", row["id"], current.value, target.value, now
        )
        self._insert_event(
            db, row["id"], now, "workflow_transition", row["id"],
            evidence.to_dict(),
        )

    def set_workflow_state(
        self, workflow_id: str, target: WorkflowState, now: float
    ) -> None:
        if not isinstance(target, WorkflowState):
            raise StoreError("target must be a WorkflowState.")
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM workflows WHERE id=?", (workflow_id,)
            ).fetchone()
            if row is None:
                raise StoreError(f"workflow not found: {workflow_id}")
            self._validate_workflow_row(row)
            self._transition_workflow(db, row, target, now)

    def _transition_step(
        self, db: sqlite3.Connection, row: sqlite3.Row, target: StepState,
        now: float, evidence: dict[str, Any],
    ) -> None:
        if {"from", "to"} & evidence.keys():
            raise StoreError("transition evidence cannot override FSM fields.")
        current = StepState(row["state"])
        transition(current, target.value)
        output = row["output"]
        checksum = self._step_checksum(
            row["workflow_id"], row["id"], target.value, output, now
        )
        db.execute(
            "UPDATE steps SET state=?, updated_at=?, checksum=? "
            "WHERE workflow_id=? AND id=? AND state=?",
            (target.value, now, checksum, row["workflow_id"], row["id"], current.value),
        )
        transition_evidence = TransitionEvidence(
            "step", row["id"], current.value, target.value, now, evidence
        )
        self._insert_event(
            db, row["workflow_id"], now, "step_transition", row["id"],
            transition_evidence.to_dict(),
        )

    def set_step_state(
        self, workflow_id: str, step_id: str, target: StepState, now: float,
        evidence: dict[str, Any] | None = None,
    ) -> None:
        if not isinstance(target, StepState):
            raise StoreError("target must be a StepState.")
        if evidence is not None and not isinstance(evidence, dict):
            raise StoreError("transition evidence must be a JSON object.")
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM steps WHERE workflow_id=? AND id=?",
                (workflow_id, step_id),
            ).fetchone()
            if row is None:
                raise StoreError(f"step not found: {workflow_id}/{step_id}")
            self.step(workflow_id, step_id)
            self._transition_step(db, row, target, now, evidence or {})

    def fail_step(self, failure: FailureEvidence, now: float) -> None:
        """Commit a failed step transition and sanitized failure evidence together."""
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM steps WHERE workflow_id=? AND id=?",
                (failure.workflow_id, failure.step_id),
            ).fetchone()
            if row is None:
                raise StoreError("failure refers to an unknown step.")
            self.step(failure.workflow_id, failure.step_id)
            self._transition_step(
                db,
                row,
                StepState.FAILED,
                now,
                {"failure_code": failure.code},
            )
            self._insert_event(
                db,
                failure.workflow_id,
                now,
                "failure_record",
                failure.step_id,
                failure.to_dict(),
            )

    def failures(self, workflow_id: str) -> tuple[FailureEvidence, ...]:
        failures = []
        for event in self.events(workflow_id):
            if event["kind"] != "failure_record":
                continue
            detail = event["details"]
            try:
                failures.append(
                    FailureEvidence(
                        detail["workflow_id"],
                        detail["step_id"],
                        detail["code"],
                        detail["details"],
                    )
                )
            except (KeyError, ValueError, TypeError) as error:
                raise StoreError("failure evidence has an invalid shape.") from error
        return tuple(failures)

    def save_output(
        self, workflow_id: str, step_id: str, output: Any, now: float
    ) -> None:
        encoded = _canonical(validate_json(output))
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM steps WHERE workflow_id=? AND id=?",
                (workflow_id, step_id),
            ).fetchone()
            if row is None or StepState(row["state"]) != StepState.RUNNING:
                raise StoreError("step output can only be saved while running.")
            self.step(workflow_id, step_id)
            checksum = self._step_checksum(
                workflow_id, step_id, row["state"], encoded, now
            )
            db.execute(
                "UPDATE steps SET output=?, updated_at=?, checksum=? "
                "WHERE workflow_id=? AND id=? AND state='RUNNING'",
                (encoded, now, checksum, workflow_id, step_id),
            )
            self._insert_event(
                db, workflow_id, now, "step_output_saved", step_id,
                {"output_checksum": _checksum(json.loads(encoded))},
            )

    def claim_step(self, workflow_id: str, step_id: str, now: float) -> bool:
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM steps WHERE workflow_id=? AND id=?",
                (workflow_id, step_id),
            ).fetchone()
            if row is None:
                raise StoreError(f"step not found: {workflow_id}/{step_id}")
            self.step(workflow_id, step_id)
            if StepState(row["state"]) not in {
                StepState.PENDING, StepState.RECOVERY_REQUIRED,
            }:
                return False
            self._transition_step(
                db, row, StepState.RUNNING, now, {"claim": "compare_and_set"}
            )
            return True

    def begin_attempt(
        self, workflow_id: str, step_id: str, attempt: int,
        tool_id: str, idempotency_key: str, now: float, *,
        replay_completed_success: bool = False,
    ) -> int:
        if type(attempt) is not int or not 1 <= attempt <= 5:
            raise StoreError("attempt number must be from 1 to 5.")
        if not isinstance(idempotency_key, str) or not re.fullmatch(
            r"[a-f0-9]{64}", idempotency_key
        ):
            raise StoreError("idempotency_key must be a SHA-256 hex digest.")
        if tool_id not in TOOL_OPERATIONS:
            raise StoreError("tool invocation is outside the Calculator allowlist.")
        if type(now) not in (int, float) or not math.isfinite(now):
            raise StoreError("attempt timestamp must be finite.")
        with self._transaction() as db:
            step_row = db.execute(
                "SELECT * FROM steps WHERE workflow_id=? AND id=?",
                (workflow_id, step_id),
            ).fetchone()
            if step_row is None or StepState(step_row["state"]) != StepState.RUNNING:
                raise StoreError("attempts can only start for a running step.")
            self.step(workflow_id, step_id)
            existing = db.execute(
                "SELECT * FROM attempts WHERE workflow_id=? AND step_id=? AND attempt=?",
                (workflow_id, step_id, attempt),
            ).fetchone()
            if existing is None:
                fields = [
                    workflow_id, step_id, attempt, idempotency_key, now, None,
                    "running", None,
                ]
                db.execute(
                    "INSERT INTO attempts VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (*fields, _checksum(fields)),
                )
                event_kind = "attempt_started"
            else:
                attempt_fields = [
                    existing["workflow_id"], existing["step_id"], existing["attempt"],
                    existing["idempotency_key"], existing["started_at"],
                    existing["finished_at"], existing["outcome"], existing["error"],
                ]
                if existing["checksum"] != _checksum(attempt_fields):
                    raise StoreError("attempt evidence checksum mismatch.")
                allowed_replay = (
                    replay_completed_success and existing["outcome"] == "succeeded"
                )
                if (
                    (existing["outcome"] != "running" and not allowed_replay)
                    or existing["idempotency_key"] != idempotency_key
                ):
                    raise StoreError("attempt ID is already used by another attempt.")
                fields = [
                    workflow_id, step_id, attempt, idempotency_key, now, None,
                    "running", None,
                ]
                db.execute(
                    "UPDATE attempts SET started_at=?, finished_at=NULL, outcome=?, "
                    "error=NULL, checksum=? WHERE workflow_id=? AND step_id=? AND attempt=?",
                    (
                        now, "running", _checksum(fields), workflow_id, step_id, attempt,
                    ),
                )
                event_kind = (
                    "attempt_replayed_for_missing_output"
                    if allowed_replay
                    else "attempt_restarted"
                )
            self._insert_event(
                db, workflow_id, now, event_kind, step_id,
                {
                    "attempt": attempt,
                    "idempotency_key": idempotency_key,
                    "tool_id": tool_id,
                },
            )
            invocation_fields = [
                workflow_id, step_id, attempt, tool_id, idempotency_key,
                now, None, None, "running",
            ]
            cursor = db.execute(
                "INSERT INTO tool_invocations "
                "(workflow_id, step_id, attempt, tool_id, idempotency_key, "
                "started_at, finished_at, duration_seconds, outcome, checksum) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*invocation_fields, _checksum(invocation_fields)),
            )
            invocation_id = cursor.lastrowid
            self._insert_event(
                db,
                workflow_id,
                now,
                "tool_invocation_started",
                step_id,
                {
                    "invocation_id": invocation_id,
                    "attempt": attempt,
                    "tool_id": tool_id,
                    "idempotency_key": idempotency_key,
                },
            )
            return invocation_id

    def finish_attempt(
        self, workflow_id: str, step_id: str, attempt: int,
        outcome: str, now: float, error: str | None = None, *,
        invocation_id: int, duration_seconds: float,
        tool_outcome: str | None = None,
    ) -> None:
        if type(now) not in (int, float) or not math.isfinite(now):
            raise StoreError("attempt timestamp must be finite.")
        if (
            type(duration_seconds) not in (int, float)
            or not math.isfinite(duration_seconds)
            or duration_seconds < 0
        ):
            raise StoreError("attempt duration must be finite and nonnegative.")
        if error is not None and not isinstance(error, str):
            raise StoreError("attempt error must be a string.")
        if not isinstance(outcome, str) or outcome not in {
            "succeeded", "retryable_failure", "failure", "interrupted"
        }:
            raise StoreError("attempt outcome is not recognized.")
        if error is not None and (
            not isinstance(error, str) or not _ERROR_CODE.fullmatch(error)
        ):
            raise StoreError("attempt error must be a sanitized error code.")
        safe_error = error
        with self._transaction() as db:
            row = db.execute(
                "SELECT * FROM attempts WHERE workflow_id=? AND step_id=? AND attempt=?",
                (workflow_id, step_id, attempt),
            ).fetchone()
            if row is None:
                raise StoreError("attempt record not found.")
            existing_fields = [
                row["workflow_id"], row["step_id"], row["attempt"],
                row["idempotency_key"], row["started_at"], row["finished_at"],
                row["outcome"], row["error"],
            ]
            if row["checksum"] != _checksum(existing_fields):
                raise StoreError("attempt evidence checksum mismatch.")
            if row["outcome"] != "running":
                raise StoreError("only a running attempt can be completed.")
            invocation = db.execute(
                "SELECT * FROM tool_invocations WHERE invocation_id=? "
                "AND workflow_id=? AND step_id=? AND attempt=?",
                (invocation_id, workflow_id, step_id, attempt),
            ).fetchone()
            if invocation is None or invocation["outcome"] != "running":
                raise StoreError("running tool invocation evidence was not found.")
            invocation_fields = [
                invocation["workflow_id"], invocation["step_id"],
                invocation["attempt"], invocation["tool_id"],
                invocation["idempotency_key"], invocation["started_at"],
                invocation["finished_at"], invocation["duration_seconds"],
                invocation["outcome"],
            ]
            if invocation["checksum"] != _checksum(invocation_fields):
                raise StoreError("tool invocation checksum mismatch.")
            final_tool_outcome = tool_outcome or outcome
            if final_tool_outcome not in {
                "succeeded", "failure", "retryable_failure", "cancelled"
            }:
                raise StoreError("tool invocation outcome is not recognized.")
            finished_invocation_fields = [
                invocation["workflow_id"], invocation["step_id"],
                invocation["attempt"], invocation["tool_id"],
                invocation["idempotency_key"], invocation["started_at"],
                now, duration_seconds, final_tool_outcome,
            ]
            db.execute(
                "UPDATE tool_invocations SET finished_at=?, duration_seconds=?, "
                "outcome=?, checksum=? WHERE invocation_id=? AND outcome='running'",
                (
                    now, duration_seconds, final_tool_outcome,
                    _checksum(finished_invocation_fields), invocation_id,
                ),
            )
            fields = [
                row["workflow_id"], row["step_id"], row["attempt"],
                row["idempotency_key"], row["started_at"], now, outcome, safe_error,
            ]
            db.execute(
                "UPDATE attempts SET finished_at=?, outcome=?, error=?, checksum=? "
                "WHERE workflow_id=? AND step_id=? AND attempt=?",
                (
                    now, outcome, safe_error, _checksum(fields), workflow_id, step_id,
                    attempt,
                ),
            )
            self._insert_event(
                db, workflow_id, now, "attempt_finished", step_id,
                {
                    "attempt": attempt,
                    "outcome": outcome,
                    "error": safe_error,
                    "invocation_id": invocation_id,
                },
            )
            self._insert_event(
                db,
                workflow_id,
                now,
                "tool_invocation_finished",
                step_id,
                {
                    "invocation_id": invocation_id,
                    "tool_id": invocation["tool_id"],
                    "duration_seconds": duration_seconds,
                    "outcome": final_tool_outcome,
                },
            )

    def save_approval(
        self, workflow_id: str, step_id: str, receipt: dict[str, Any], now: float
    ) -> None:
        encoded = _canonical(validate_json(receipt))
        checksum = _checksum([workflow_id, step_id, encoded])
        with self._transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO approvals VALUES(?, ?, ?, ?)",
                (workflow_id, step_id, encoded, checksum),
            )
            self._insert_event(
                db, workflow_id, now, "approval_receipt", step_id,
                {"receipt": receipt},
            )

    def approval(self, workflow_id: str, step_id: str) -> dict[str, Any] | None:
        row = self.connection.execute(
            "SELECT * FROM approvals WHERE workflow_id=? AND step_id=?",
            (workflow_id, step_id),
        ).fetchone()
        if row is None:
            return None
        if row["checksum"] != _checksum([workflow_id, step_id, row["receipt"]]):
            raise StoreError("approval receipt checksum mismatch.")
        try:
            value = json.loads(row["receipt"])
            validate_json(value)
            return value
        except (json.JSONDecodeError, ValueError) as error:
            raise StoreError("approval receipt is invalid JSON.") from error

    def events(self, workflow_id: str) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            "SELECT * FROM events WHERE workflow_id=? ORDER BY sequence",
            (workflow_id,),
        ).fetchall()
        result = []
        for row in rows:
            if row["checksum"] != self._event_checksum(
                row["workflow_id"], row["at"], row["kind"], row["subject"],
                row["details"],
            ):
                raise StoreError(f"event {row['sequence']} checksum mismatch.")
            try:
                details = json.loads(row["details"])
                validate_json(details)
            except (json.JSONDecodeError, ValueError) as error:
                raise StoreError(f"event {row['sequence']} is invalid.") from error
            result.append(
                {
                    "sequence": row["sequence"], "at": row["at"],
                    "kind": row["kind"], "subject": row["subject"],
                    "details": details,
                }
            )
        return result

    def attempts(self, workflow_id: str, step_id: str) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            "SELECT * FROM attempts WHERE workflow_id=? AND step_id=? ORDER BY attempt",
            (workflow_id, step_id),
        ).fetchall()
        result = []
        for row in rows:
            fields = [
                row["workflow_id"], row["step_id"], row["attempt"],
                row["idempotency_key"], row["started_at"], row["finished_at"],
                row["outcome"], row["error"],
            ]
            if row["checksum"] != _checksum(fields):
                raise StoreError("attempt evidence checksum mismatch.")
            if row["outcome"] not in {
                "running", "succeeded", "retryable_failure", "failure", "interrupted"
            }:
                raise StoreError("attempt evidence has an unknown outcome.")
            if (row["outcome"] == "running") != (row["finished_at"] is None):
                raise StoreError("attempt evidence has inconsistent completion state.")
            result.append(dict(row))
        return result

    def tool_invocations(
        self, workflow_id: str
    ) -> tuple[ToolInvocationEvidence, ...]:
        rows = self.connection.execute(
            "SELECT * FROM tool_invocations WHERE workflow_id=? ORDER BY invocation_id",
            (workflow_id,),
        ).fetchall()
        evidence = []
        for row in rows:
            fields = [
                row["workflow_id"], row["step_id"], row["attempt"],
                row["tool_id"], row["idempotency_key"], row["started_at"],
                row["finished_at"], row["duration_seconds"], row["outcome"],
            ]
            if row["checksum"] != _checksum(fields):
                raise StoreError("tool invocation checksum mismatch.")
            try:
                evidence.append(
                    ToolInvocationEvidence(
                        row["workflow_id"],
                        row["invocation_id"],
                        row["step_id"],
                        row["attempt"],
                        row["tool_id"],
                        row["idempotency_key"],
                        row["started_at"],
                        row["finished_at"],
                        row["duration_seconds"],
                        row["outcome"],
                    )
                )
            except (TypeError, ValueError) as error:
                raise StoreError("tool invocation evidence is invalid.") from error
        return tuple(evidence)

    def timeline(self, workflow_id: str) -> list[dict[str, Any]]:
        return self.events(workflow_id)

    def metrics(self, workflow_id: str) -> dict[str, Any]:
        workflow = self.workflow(workflow_id)
        counts = {
            state.value.lower(): 0 for state in StepState
        }
        rows = self.connection.execute(
            "SELECT state, COUNT(*) AS count FROM steps WHERE workflow_id=? GROUP BY state",
            (workflow_id,),
        )
        for row in rows:
            counts[StepState(row["state"]).value.lower()] = row["count"]
        step_ids = [
            row["id"]
            for row in self.connection.execute(
                "SELECT id FROM steps WHERE workflow_id=?", (workflow_id,)
            )
        ]
        attempts = [
            attempt
            for step_id in step_ids
            for attempt in self.attempts(workflow_id, step_id)
        ]
        invocations = self.tool_invocations(workflow_id)
        total_steps = sum(counts.values())
        total_attempts = len(attempts)
        retry_attempts = sum(1 for attempt in attempts if attempt["attempt"] > 1)
        durations = [
            item.duration_seconds
            for item in invocations
            if item.duration_seconds is not None
        ]
        invocation_counts: dict[str, int] = {}
        for invocation in invocations:
            invocation_counts[invocation.tool_id] = (
                invocation_counts.get(invocation.tool_id, 0) + 1
            )
        return {
            "steps_total": sum(counts.values()),
            "steps_completed": counts[StepState.SUCCEEDED.value.lower()],
            "steps_failed": counts[StepState.FAILED.value.lower()],
            "completion_rate": (
                counts[StepState.SUCCEEDED.value.lower()] / total_steps
                if total_steps
                else 0.0
            ),
            "failure_rate": (
                counts[StepState.FAILED.value.lower()] / total_steps
                if total_steps
                else 0.0
            ),
            "attempts_total": total_attempts,
            "retries_total": retry_attempts,
            "retry_rate": (
                retry_attempts / total_attempts if total_attempts else 0.0
            ),
            "tool_invocation_count": len(invocations),
            "tool_calls_by_identifier": invocation_counts,
            "attempt_duration_total_seconds": sum(durations),
            "attempt_duration_average_seconds": (
                sum(durations) / len(durations) if durations else 0.0
            ),
            "execution_duration_seconds": max(
                0.0, workflow["updated_at"] - workflow["created_at"]
            ),
            "events_total": len(self.events(workflow_id)),
            "workflow_state_terminal": int(
                WorkflowState(workflow["state"])
                in {WorkflowState.SUCCEEDED, WorkflowState.FAILED, WorkflowState.CANCELLED}
            ),
        }

    def close(self) -> None:
        self.connection.close()
