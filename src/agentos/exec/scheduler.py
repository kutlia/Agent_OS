"""任务调度（模块 A，负责人：成员 A）。

接口来源：docx/04-接口规范.md 第 3.3 节。端口定义：agentos.core.ports.SchedulerPort。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from agentos.core.clock import ClockPort
from agentos.core.config import SchedulerConfig
from agentos.core.models import (
    TERMINAL_STATUSES,
    Event,
    RunOutcome,
    RunStatus,
    Trigger,
    TriggerKind,
    new_id,
)
from agentos.core.ports import RuntimePort, StateStorePort


@dataclass
class _QueueItem:
    run_id: str
    agent: str
    goal: str
    params: Mapping[str, Any]
    priority: int
    sequence: int
    wait_ticks: int = 0
    attempt: int = 0
    ready_at: datetime | None = None


class Scheduler:
    """触发、排队与分发。

    实现要求：

    1. submit 经 store.create_run 建记录并入就绪队列，返回 run_id；
       priority 不在 0 至 2 之间时抛出 ValueError。
    2. 队列顺序：优先级降序，同优先级按入队顺序升序。
    3. 饥饿提升：每次 tick 给仍在队列中的条目累加等待计数，
       每达到 starvation_ticks 次使有效优先级加 1，上限为 2。
    4. tick 的 now 为空时取 clock.now()，执行顺序为：
       a. 定时触发：last_fired_at 为空或 now 与其差值不小于 interval_s 时提交；
       b. 依赖触发：depends_on 指向的 run 处于终态时提交，同一触发器只提交一次；
       c. 分发：按 max_concurrent_runs 取出队列头部若干 run，
          逐个调用 runtime.start(run_id=...)；
       d. 返回本次产生的结果列表，失败条目同样返回。
    5. register_trigger 遇到重复 trigger_id 抛出 ValueError；
       enabled 为假时只登记不触发。
    6. fire_event 为订阅该事件名的全部触发器提交 run，返回新 run_id 列表，
       并写一条 kind="trigger" 事件。
    7. pending_count 返回就绪队列长度。
    8. run 以失败终止且重试次数未达 retry_limit 时，按 retry_backoff_s 对应间隔
       新建 run 并延迟入队；达到上限后不再重试。重试写一条 kind="retry" 的事件。
    """

    def __init__(
        self,
        *,
        runtime: RuntimePort,
        store: StateStorePort,
        clock: ClockPort,
        config: SchedulerConfig | None = None,
    ) -> None:
        self._runtime = runtime
        self._store = store
        self._clock = clock
        self._config = config or SchedulerConfig()
        self._queue: list[_QueueItem] = []
        self._triggers: dict[str, Trigger] = {}
        self._last_fired_at: dict[str, datetime] = {}
        self._fired_dependencies: set[str] = set()
        self._sequence = 0

    def submit(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        priority: int = 0,
    ) -> str:
        if not 0 <= priority <= 2:
            raise ValueError("priority 必须在 0 到 2 之间")
        record = self._store.create_run(agent=agent, goal=goal, params=params)
        self._queue.append(
            _QueueItem(
                run_id=record.run_id,
                agent=agent,
                goal=goal,
                params=dict(params or {}),
                priority=priority,
                sequence=self._sequence,
            )
        )
        self._sequence += 1
        return record.run_id

    def register_trigger(self, trigger: Trigger) -> None:
        if trigger.trigger_id in self._triggers:
            raise ValueError(f"触发器已存在: {trigger.trigger_id}")
        self._triggers[trigger.trigger_id] = trigger

    def fire_event(self, *, event_name: str) -> list[str]:
        run_ids: list[str] = []
        for trigger in self._triggers.values():
            if not trigger.enabled or trigger.kind is not TriggerKind.EVENT:
                continue
            if trigger.event_name != event_name:
                continue
            run_id = self.submit(agent=trigger.agent, goal=trigger.goal, params=trigger.params)
            self._store.append_event(
                Event(
                    event_id=new_id("evt"),
                    kind="trigger",
                    run_id=run_id,
                    payload={"trigger_id": trigger.trigger_id, "event_name": event_name},
                )
            )
            run_ids.append(run_id)
        return run_ids

    def tick(self, *, now: datetime | None = None) -> list[RunOutcome]:
        current = now or self._clock.now()
        self._fire_timers(current)
        self._fire_dependencies()

        outcomes: list[RunOutcome] = []
        for _ in range(min(self._config.max_concurrent_runs, len(self._ready_items(current)))):
            ready = self._ready_items(current)
            if not ready:
                break
            item = min(
                ready,
                key=lambda queued: (-self._effective_priority(queued), queued.sequence),
            )
            self._queue.remove(item)
            outcome = self._runtime.start(
                agent=item.agent,
                goal=item.goal,
                params=item.params,
                run_id=item.run_id,
            )
            outcomes.append(outcome)
            self._schedule_retry(item, outcome, current)
        for item in self._queue:
            item.wait_ticks += 1
        return outcomes

    def _ready_items(self, now: datetime) -> list[_QueueItem]:
        return [item for item in self._queue if item.ready_at is None or item.ready_at <= now]

    def _schedule_retry(self, item: _QueueItem, outcome: RunOutcome, now: datetime) -> None:
        if outcome.status is not RunStatus.FAILED or item.attempt >= self._config.retry_limit:
            return
        delay = self._config.retry_backoff_s[item.attempt]
        record = self._store.create_run(agent=item.agent, goal=item.goal, params=item.params)
        self._queue.append(
            _QueueItem(
                run_id=record.run_id,
                agent=item.agent,
                goal=item.goal,
                params=item.params,
                priority=item.priority,
                sequence=self._sequence,
                attempt=item.attempt + 1,
                ready_at=now + timedelta(seconds=delay),
            )
        )
        self._sequence += 1
        self._store.append_event(
            Event(
                event_id=new_id("evt"),
                kind="retry",
                run_id=record.run_id,
                payload={
                    "origin_run_id": item.run_id,
                    "attempt": item.attempt + 1,
                    "delay_s": delay,
                },
            )
        )

    def pending_count(self) -> int:
        return len(self._queue)

    def _fire_timers(self, now: datetime) -> None:
        for trigger in self._triggers.values():
            if not trigger.enabled or trigger.kind is not TriggerKind.TIMER:
                continue
            last_fired = self._last_fired_at.get(trigger.trigger_id)
            if last_fired is not None and (now - last_fired).total_seconds() < (trigger.interval_s or 0):
                continue
            self.submit(agent=trigger.agent, goal=trigger.goal, params=trigger.params)
            self._last_fired_at[trigger.trigger_id] = now

    def _fire_dependencies(self) -> None:
        for trigger in self._triggers.values():
            if not trigger.enabled or trigger.kind is not TriggerKind.DEPENDENCY:
                continue
            if trigger.trigger_id in self._fired_dependencies:
                continue
            upstream = self._store.get_run(trigger.depends_on or "")
            if upstream.status not in TERMINAL_STATUSES:
                continue
            self.submit(agent=trigger.agent, goal=trigger.goal, params=trigger.params)
            self._fired_dependencies.add(trigger.trigger_id)

    def _effective_priority(self, item: _QueueItem) -> int:
        return min(item.priority + item.wait_ticks // self._config.starvation_ticks, 2)
