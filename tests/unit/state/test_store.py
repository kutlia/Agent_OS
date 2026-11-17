"""状态存储单体测试（模块 B）。"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest

from agentos.core.errors import RunNotFoundError
from agentos.core.models import Checkpoint, Event, RunStatus, StepRecord, utc_now
from agentos.state.store import SQLiteStateStore


@pytest.fixture
def db_path(tmp_path: Path) -> str:
    return str(tmp_path / "state.db")


@pytest.fixture
def store(db_path: str) -> SQLiteStateStore:
    return SQLiteStateStore(db_path)


def test_create_run_returns_pending_record(store: SQLiteStateStore) -> None:
    record = store.create_run(agent="search_agent", goal="找出论文", params={"date": "2026-11-08"})
    assert record.status is RunStatus.PENDING
    assert record.agent == "search_agent"
    assert record.goal == "找出论文"
    assert record.params == {"date": "2026-11-08"}
    assert record.step_count == 0


def test_create_run_assigns_unique_ids(store: SQLiteStateStore) -> None:
    first = store.create_run(agent="a", goal="g")
    second = store.create_run(agent="a", goal="g")
    assert first.run_id != second.run_id


def test_get_run_missing_raises_run_not_found(store: SQLiteStateStore) -> None:
    with pytest.raises(RunNotFoundError) as excinfo:
        store.get_run("run_missing")
    assert excinfo.value.code == "run_not_found"


def test_save_run_persists_status_change(store: SQLiteStateStore) -> None:
    record = store.create_run(agent="a", goal="g")
    store.save_run(replace(record, status=RunStatus.SUCCEEDED, result="done"))
    loaded = store.get_run(record.run_id)
    assert loaded.status is RunStatus.SUCCEEDED
    assert loaded.result == "done"


def test_list_runs_filters_by_status(store: SQLiteStateStore) -> None:
    first = store.create_run(agent="a", goal="g1")
    second = store.create_run(agent="a", goal="g2")
    store.save_run(replace(first, status=RunStatus.FAILED))
    running = store.list_runs(RunStatus.PENDING)
    assert [r.run_id for r in running] == [second.run_id]
    failed = store.list_runs(RunStatus.FAILED)
    assert [r.run_id for r in failed] == [first.run_id]


def test_list_runs_is_ordered_by_created_at(store: SQLiteStateStore) -> None:
    first = store.create_run(agent="a", goal="g1")
    second = store.create_run(agent="a", goal="g2")
    third = store.create_run(agent="a", goal="g3")
    assert [r.run_id for r in store.list_runs()] == [first.run_id, second.run_id, third.run_id]


def test_append_step_and_list_steps_sorted_by_step_no(store: SQLiteStateStore) -> None:
    record = store.create_run(agent="a", goal="g")
    base = utc_now()
    store.append_step(
        StepRecord(run_id=record.run_id, step_no=2, action="finish", created_at=base + timedelta(seconds=2))
    )
    store.append_step(
        StepRecord(run_id=record.run_id, step_no=1, action="search", created_at=base + timedelta(seconds=1))
    )
    steps = store.list_steps(record.run_id)
    assert [s.step_no for s in steps] == [1, 2]


def test_list_steps_for_unknown_run_returns_empty(store: SQLiteStateStore) -> None:
    assert store.list_steps("run_missing") == []


def test_save_checkpoint_and_latest_returns_highest_step(store: SQLiteStateStore) -> None:
    record = store.create_run(agent="a", goal="g")
    store.save_checkpoint(Checkpoint(run_id=record.run_id, step_no=1, state_hash="h1"))
    store.save_checkpoint(Checkpoint(run_id=record.run_id, step_no=3, state_hash="h3"))
    store.save_checkpoint(Checkpoint(run_id=record.run_id, step_no=2, state_hash="h2"))
    latest = store.latest_checkpoint(record.run_id)
    assert latest is not None
    assert latest.step_no == 3
    assert latest.state_hash == "h3"


def test_latest_checkpoint_returns_none_without_checkpoints(store: SQLiteStateStore) -> None:
    record = store.create_run(agent="a", goal="g")
    assert store.latest_checkpoint(record.run_id) is None


def test_append_event_and_filter_by_run_id(store: SQLiteStateStore) -> None:
    record = store.create_run(agent="a", goal="g")
    store.append_event(Event(event_id="e1", kind="run", run_id=record.run_id))
    store.append_event(Event(event_id="e2", kind="run", run_id="run_other"))
    events = store.list_events(run_id=record.run_id)
    assert [e.event_id for e in events] == ["e1"]


def test_append_event_and_filter_by_kind(store: SQLiteStateStore) -> None:
    record = store.create_run(agent="a", goal="g")
    store.append_event(Event(event_id="e1", kind="run", run_id=record.run_id))
    store.append_event(Event(event_id="e2", kind="tool", run_id=record.run_id))
    events = store.list_events(kind="tool")
    assert [e.event_id for e in events] == ["e2"]


def test_reopening_database_keeps_records(db_path: str) -> None:
    first = SQLiteStateStore(db_path)
    record = first.create_run(agent="a", goal="g")
    first.save_run(replace(record, status=RunStatus.SUCCEEDED))
    first.close()

    second = SQLiteStateStore(db_path)
    loaded = second.get_run(record.run_id)
    assert loaded.status is RunStatus.SUCCEEDED
    second.close()


def test_created_at_keeps_utc_timezone(store: SQLiteStateStore) -> None:
    record = store.create_run(agent="a", goal="g")
    loaded = store.get_run(record.run_id)
    assert loaded.created_at.tzinfo is not None
    assert loaded.created_at.utcoffset() == timedelta(0)


def test_params_roundtrip_through_json(store: SQLiteStateStore) -> None:
    params = {"date": "2026-11-08", "nested": {"limit": 3}, "tags": ["a", "b"]}
    record = store.create_run(agent="a", goal="g", params=params)
    assert store.get_run(record.run_id).params == params
