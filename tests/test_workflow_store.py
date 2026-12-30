import hashlib
import sqlite3

import pytest

from workflow_engine.contracts import Action, Step, SuccessCriteria, Task, Workflow
from workflow_engine.state import StepState, WorkflowState
from workflow_engine.store import RUN_LEASE_SECONDS, SQLiteStore, StoreError


def workflow():
    return Workflow(
        "store-flow",
        (
            Step(
                "step", "task", Action("calculator_add", {"first": 1, "second": 2}),
                success_criteria=SuccessCriteria("add", 3),
            ),
        ),
        (
            Task(
                "task", "one step", ("step",),
                acceptance_criteria=("Return 3.",),
            ),
        ),
        objective="Persist a simple operation.",
        scope="Local addition.",
        allowed_tools=("calculator_add",),
        evidence_requirements=("tool_attempts", "step_outputs"),
    )


def digest(value):
    return hashlib.sha256(value.to_json().encode()).hexdigest()


def test_store_persists_validated_state_evidence_and_reopens(tmp_path):
    path = tmp_path / "workflow.sqlite"
    flow = workflow()
    store = SQLiteStore(path)
    initial, created = store.create_or_recover(flow, digest(flow), "corr", 1.0)
    assert initial == WorkflowState.PENDING and created
    store.set_workflow_state(flow.id, WorkflowState.RUNNING, 2.0)
    assert store.claim_step(flow.id, "step", 3.0)
    key = hashlib.sha256(b"stable-key").hexdigest()
    invocation_id = store.begin_attempt(
        flow.id, "step", 1, "calculator_add", key, 4.0
    )
    store.finish_attempt(
        flow.id, "step", 1, "succeeded", 5.0, invocation_id=invocation_id,
        duration_seconds=0.25,
    )
    store.save_output(flow.id, "step", {"operation": "add", "result": 3}, 6.0)
    store.set_step_state(flow.id, "step", StepState.SUCCEEDED, 7.0)
    store.set_workflow_state(flow.id, WorkflowState.SUCCEEDED, 8.0)
    store.close()

    reopened = SQLiteStore(path)
    assert reopened.workflow(flow.id)["state"] == "SUCCEEDED"
    assert reopened.step(flow.id, "step")["state"] == "SUCCEEDED"
    assert reopened.attempts(flow.id, "step")[0]["idempotency_key"] == key
    assert reopened.metrics(flow.id)["attempts_total"] == 1
    assert reopened.metrics(flow.id)["tool_invocation_count"] == 1
    assert reopened.metrics(flow.id)["tool_calls_by_identifier"] == {
        "calculator_add": 1
    }
    assert reopened.metrics(flow.id)["attempt_duration_total_seconds"] == 0.25
    assert reopened.metrics(flow.id)["completion_rate"] == 1.0
    assert reopened.metrics(flow.id)["failure_rate"] == 0.0
    assert reopened.metrics(flow.id)["retry_rate"] == 0.0
    assert reopened.metrics(flow.id)["execution_duration_seconds"] == 7.0
    assert [event["kind"] for event in reopened.timeline(flow.id)]
    reopened.close()


def test_store_rolls_back_transition_and_rejects_corrupt_checksum(tmp_path, monkeypatch):
    flow = workflow()
    store = SQLiteStore(tmp_path / "rollback.sqlite")
    store.create_or_recover(flow, digest(flow), "corr", 1.0)
    original = store._insert_event

    def fail_event(*args, **kwargs):
        raise RuntimeError("simulated transaction fault")

    monkeypatch.setattr(store, "_insert_event", fail_event)
    with pytest.raises(RuntimeError, match="fault"):
        store.set_step_state(flow.id, "step", StepState.RUNNING, 2.0)
    monkeypatch.setattr(store, "_insert_event", original)
    assert store.step(flow.id, "step")["state"] == "PENDING"

    store.connection.execute(
        "UPDATE steps SET state='SUCCEEDED' WHERE workflow_id=? AND id='step'",
        (flow.id,),
    )
    with pytest.raises(StoreError, match="checksum"):
        store.step(flow.id, "step")
    store.close()


def test_store_recovers_stale_inflight_state_and_prevents_duplicate_claims(tmp_path):
    flow = workflow()
    path = tmp_path / "recovery.sqlite"
    first = SQLiteStore(path)
    first.create_or_recover(flow, digest(flow), "corr", 1.0)
    first.set_workflow_state(flow.id, WorkflowState.RUNNING, 2.0)
    assert first.claim_step(flow.id, "step", 3.0)
    second = SQLiteStore(path)
    assert not second.claim_step(flow.id, "step", 4.0)
    # A live lease is not treated as a crash by another engine.
    active, _ = second.create_or_recover(flow, digest(flow), "corr", 5.0)
    assert active == WorkflowState.RUNNING
    # Reopen after the lease expires; the in-flight step is marked for safe replay.
    recovered, _ = second.create_or_recover(
        flow, digest(flow), "corr", 3.0 + RUN_LEASE_SECONDS + 1
    )
    assert recovered == WorkflowState.RECOVERY_REQUIRED
    assert second.step(flow.id, "step")["state"] == "RECOVERY_REQUIRED"
    first.close()
    second.close()


def test_store_rejects_idempotency_id_reuse_with_changed_definition(tmp_path):
    store = SQLiteStore(tmp_path / "ids.sqlite")
    flow = workflow()
    store.create_or_recover(flow, digest(flow), "corr", 1.0)
    changed = Workflow(
        flow.id,
        (
            Step(
                "step", "task", Action("calculator_add", {"first": 10, "second": 2}),
                success_criteria=SuccessCriteria("add", 12),
            ),
        ),
        flow.tasks,
        objective=flow.objective,
        scope=flow.scope,
        allowed_tools=flow.allowed_tools,
        evidence_requirements=flow.evidence_requirements,
    )
    with pytest.raises(StoreError, match="different definition"):
        store.create_or_recover(changed, digest(changed), "corr", 2.0)
    store.close()


def test_store_rejects_unknown_schema_version(tmp_path):
    path = tmp_path / "schema.sqlite"
    SQLiteStore(path).close()
    connection = sqlite3.connect(path)
    connection.execute(
        "UPDATE metadata SET value='99' WHERE key='schema_version'"
    )
    connection.commit()
    connection.close()

    with pytest.raises(StoreError, match="schema version"):
        SQLiteStore(path)


def test_store_migrates_empty_v1_schema_but_refuses_legacy_workflow_rows(tmp_path):
    empty_path = tmp_path / "empty-v1.sqlite"
    empty = SQLiteStore(empty_path)
    empty.connection.execute(
        "UPDATE metadata SET value='1' WHERE key='schema_version'"
    )
    empty.connection.execute("DROP TABLE tool_invocations")
    empty.close()

    migrated = SQLiteStore(empty_path)
    version = migrated.connection.execute(
        "SELECT value FROM metadata WHERE key='schema_version'"
    ).fetchone()["value"]
    assert version == "2"
    assert migrated.connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name='tool_invocations'"
    ).fetchone() is not None
    migrated.close()

    populated_path = tmp_path / "populated-v1.sqlite"
    populated = SQLiteStore(populated_path)
    flow = workflow()
    populated.create_or_recover(flow, digest(flow), "corr", 1.0)
    populated.connection.execute(
        "UPDATE metadata SET value='1' WHERE key='schema_version'"
    )
    populated.close()
    with pytest.raises(StoreError, match="without expected-result criteria"):
        SQLiteStore(populated_path)
