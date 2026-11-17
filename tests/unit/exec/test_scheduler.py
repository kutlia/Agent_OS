"""任务调度单体测试（模块 A）。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from agentos.core.config import SchedulerConfig
from agentos.core.models import RunStatus, Trigger, TriggerKind
from agentos.exec.scheduler import Scheduler
from tests.fakes import FakeClock, InMemoryStateStore, RecordingRuntime


def build(
    *, config: SchedulerConfig | None = None
) -> tuple[Scheduler, InMemoryStateStore, RecordingRuntime, FakeClock]:
    store = InMemoryStateStore()
    runtime = RecordingRuntime()
    clock = FakeClock()
    scheduler = Scheduler(runtime=runtime, store=store, clock=clock, config=config)
    return scheduler, store, runtime, clock


def test_submit_creates_pending_run() -> None:
    scheduler, store, _, _ = build()
    run_id = scheduler.submit(agent="a", goal="g")
    assert store.get_run(run_id).status is RunStatus.PENDING
    assert scheduler.pending_count() == 1


@pytest.mark.parametrize("priority", [-1, 3])
def test_submit_rejects_priority_out_of_range(priority: int) -> None:
    scheduler, _, _, _ = build()
    with pytest.raises(ValueError):
        scheduler.submit(agent="a", goal="g", priority=priority)


def test_tick_dispatches_at_most_max_concurrent_runs() -> None:
    scheduler, _, runtime, _ = build(config=SchedulerConfig(max_concurrent_runs=2))
    for index in range(3):
        scheduler.submit(agent="a", goal=f"g{index}")
    outcomes = scheduler.tick()
    assert len(outcomes) == 2
    assert len(runtime.started) == 2
    assert scheduler.pending_count() == 1


def test_tick_with_empty_queue_returns_empty() -> None:
    scheduler, _, _, _ = build()
    assert scheduler.tick() == []


def test_higher_priority_is_dispatched_first() -> None:
    scheduler, _, runtime, _ = build(config=SchedulerConfig(max_concurrent_runs=1))
    low = scheduler.submit(agent="a", goal="low", priority=0)
    high = scheduler.submit(agent="a", goal="high", priority=2)
    middle = scheduler.submit(agent="a", goal="middle", priority=1)

    scheduler.tick()
    scheduler.tick()
    scheduler.tick()
    assert runtime.started == [high, middle, low]


def test_same_priority_keeps_fifo_order() -> None:
    scheduler, _, runtime, _ = build(config=SchedulerConfig(max_concurrent_runs=1))
    first = scheduler.submit(agent="a", goal="first")
    second = scheduler.submit(agent="a", goal="second")
    scheduler.tick()
    scheduler.tick()
    assert runtime.started == [first, second]


def test_waiting_task_is_promoted_until_dispatched() -> None:
    scheduler, _, runtime, _ = build(config=SchedulerConfig(max_concurrent_runs=1, starvation_ticks=1))
    low = scheduler.submit(agent="a", goal="low", priority=0)
    scheduler.submit(agent="a", goal="high-1", priority=2)
    scheduler.tick()

    scheduler.submit(agent="a", goal="high-2", priority=2)
    scheduler.tick()

    scheduler.submit(agent="a", goal="high-3", priority=2)
    scheduler.tick()

    assert low in runtime.started
    assert runtime.started.index(low) == 2


def test_timer_trigger_fires_on_first_tick() -> None:
    scheduler, _, runtime, _ = build()
    scheduler.register_trigger(
        Trigger(trigger_id="t1", kind=TriggerKind.TIMER, agent="a", goal="g", interval_s=60.0)
    )
    scheduler.tick()
    assert len(runtime.started) == 1


def test_timer_trigger_respects_interval() -> None:
    scheduler, _, runtime, clock = build()
    scheduler.register_trigger(
        Trigger(trigger_id="t1", kind=TriggerKind.TIMER, agent="a", goal="g", interval_s=60.0)
    )
    scheduler.tick()
    scheduler.tick()
    assert len(runtime.started) == 1
    clock.advance(60.0)
    scheduler.tick()
    assert len(runtime.started) == 2


def test_disabled_trigger_never_fires() -> None:
    scheduler, _, runtime, _ = build()
    scheduler.register_trigger(
        Trigger(
            trigger_id="t1",
            kind=TriggerKind.TIMER,
            agent="a",
            goal="g",
            interval_s=60.0,
            enabled=False,
        )
    )
    scheduler.tick()
    assert runtime.started == []


def test_duplicate_trigger_id_raises() -> None:
    scheduler, _, _, _ = build()
    trigger = Trigger(trigger_id="t1", kind=TriggerKind.EVENT, agent="a", goal="g", event_name="e")
    scheduler.register_trigger(trigger)
    with pytest.raises(ValueError):
        scheduler.register_trigger(trigger)


def test_fire_event_submits_subscribers() -> None:
    scheduler, _, _, _ = build()
    scheduler.register_trigger(
        Trigger(trigger_id="e1", kind=TriggerKind.EVENT, agent="a", goal="g", event_name="paper_ready")
    )
    run_ids = scheduler.fire_event(event_name="paper_ready")
    assert len(run_ids) == 1
    assert scheduler.pending_count() == 1


def test_fire_event_without_subscribers_returns_empty() -> None:
    scheduler, _, _, _ = build()
    assert scheduler.fire_event(event_name="unknown") == []


def test_dependency_trigger_fires_once_when_upstream_terminal() -> None:
    scheduler, store, runtime, _ = build()
    upstream = store.create_run(agent="a", goal="upstream")
    store.save_run(replace(upstream, status=RunStatus.SUCCEEDED))

    scheduler.register_trigger(
        Trigger(
            trigger_id="d1",
            kind=TriggerKind.DEPENDENCY,
            agent="a",
            goal="downstream",
            depends_on=upstream.run_id,
        )
    )
    scheduler.tick()
    assert len(runtime.started) == 1
    scheduler.tick()
    assert len(runtime.started) == 1


def test_dependency_trigger_waits_for_upstream() -> None:
    scheduler, store, runtime, _ = build()
    upstream = store.create_run(agent="a", goal="upstream")
    scheduler.register_trigger(
        Trigger(
            trigger_id="d1",
            kind=TriggerKind.DEPENDENCY,
            agent="a",
            goal="downstream",
            depends_on=upstream.run_id,
        )
    )
    scheduler.tick()
    assert runtime.started == []
