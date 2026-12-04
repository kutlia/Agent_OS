"""调度重试单体测试（模块 A）。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from agentos.core.config import SchedulerConfig
from agentos.core.models import RunOutcome, RunStatus
from agentos.exec.scheduler import Scheduler
from tests.fakes import FakeClock, InMemoryStateStore


class ScriptedRuntime:
    """按脚本返回 run 状态的 RuntimePort 替身。"""

    def __init__(self, statuses: list[RunStatus]) -> None:
        self._statuses = list(statuses)
        self.started: list[str | None] = []

    def start(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        run_id: str | None = None,
    ) -> RunOutcome:
        self.started.append(run_id)
        status = self._statuses.pop(0) if self._statuses else RunStatus.SUCCEEDED
        return RunOutcome(run_id=run_id or "run", status=status, steps=1)

    def resume(self, *, run_id: str) -> RunOutcome:
        return RunOutcome(run_id=run_id, status=RunStatus.SUCCEEDED, steps=1)

    def confirm(self, *, run_id: str, approved: bool) -> RunOutcome:
        return RunOutcome(run_id=run_id, status=RunStatus.SUCCEEDED, steps=1)

    def cancel(self, *, run_id: str) -> RunOutcome:
        return RunOutcome(run_id=run_id, status=RunStatus.CANCELLED, steps=0)


def build(
    statuses: list[RunStatus], config: SchedulerConfig
) -> tuple[Scheduler, InMemoryStateStore, ScriptedRuntime, FakeClock]:
    store = InMemoryStateStore()
    runtime = ScriptedRuntime(statuses)
    clock = FakeClock()
    scheduler = Scheduler(runtime=runtime, store=store, clock=clock, config=config)
    return scheduler, store, runtime, clock


def test_retry_waits_for_backoff_then_redispatches() -> None:
    config = SchedulerConfig(retry_limit=1, retry_backoff_s=(5.0,))
    scheduler, store, runtime, clock = build([RunStatus.FAILED, RunStatus.SUCCEEDED], config)
    run_id = scheduler.submit(agent="a", goal="g")

    outcomes = scheduler.tick()
    assert [o.status for o in outcomes] == [RunStatus.FAILED]
    assert runtime.started == [run_id]
    assert scheduler.pending_count() == 1

    scheduler.tick()
    assert len(runtime.started) == 1

    clock.advance(4.0)
    scheduler.tick()
    assert len(runtime.started) == 1

    clock.advance(2.0)
    outcomes = scheduler.tick()
    assert [o.status for o in outcomes] == [RunStatus.SUCCEEDED]
    assert len(runtime.started) == 2
    assert scheduler.pending_count() == 0
    assert len(store.list_runs()) == 2


def test_retry_writes_event_and_new_run() -> None:
    config = SchedulerConfig(retry_limit=1, retry_backoff_s=(1.0,))
    scheduler, store, runtime, clock = build([RunStatus.FAILED, RunStatus.SUCCEEDED], config)
    original = scheduler.submit(agent="a", goal="g")
    scheduler.tick()

    retries = store.list_events(kind="retry")
    assert len(retries) == 1
    assert retries[0].payload["origin_run_id"] == original
    assert retries[0].payload["attempt"] == 1

    clock.advance(1.0)
    scheduler.tick()
    stored = store.list_runs()
    assert {record.run_id for record in stored} == {original, runtime.started[1]}


def test_retry_stops_after_limit() -> None:
    config = SchedulerConfig(retry_limit=1, retry_backoff_s=(1.0,))
    scheduler, _, runtime, clock = build([RunStatus.FAILED, RunStatus.FAILED, RunStatus.SUCCEEDED], config)
    scheduler.submit(agent="a", goal="g")

    scheduler.tick()
    clock.advance(1.0)
    scheduler.tick()
    assert len(runtime.started) == 2
    assert scheduler.pending_count() == 0

    clock.advance(10.0)
    scheduler.tick()
    assert len(runtime.started) == 2


def test_retry_disabled_when_limit_is_zero() -> None:
    config = SchedulerConfig(retry_limit=0)
    scheduler, _, runtime, _ = build([RunStatus.FAILED], config)
    scheduler.submit(agent="a", goal="g")

    scheduler.tick()
    assert len(runtime.started) == 1
    assert scheduler.pending_count() == 0


@pytest.mark.parametrize("status", [RunStatus.SUCCEEDED, RunStatus.CANCELLED])
def test_no_retry_for_non_failed_status(status: RunStatus) -> None:
    config = SchedulerConfig(retry_limit=2, retry_backoff_s=(1.0, 2.0))
    scheduler, store, runtime, _ = build([status], config)
    scheduler.submit(agent="a", goal="g")

    scheduler.tick()
    assert len(runtime.started) == 1
    assert scheduler.pending_count() == 0
    assert store.list_events(kind="retry") == []
