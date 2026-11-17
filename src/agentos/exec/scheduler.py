"""任务调度（模块 A，负责人：成员 A）。

接口来源：docx/04-接口规范.md 第 3.3 节。端口定义：agentos.core.ports.SchedulerPort。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from agentos.core.clock import ClockPort
from agentos.core.config import SchedulerConfig
from agentos.core.models import RunOutcome, Trigger
from agentos.core.ports import RuntimePort, StateStorePort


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

    def submit(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        priority: int = 0,
    ) -> str:
        raise NotImplementedError("Scheduler.submit")

    def register_trigger(self, trigger: Trigger) -> None:
        raise NotImplementedError("Scheduler.register_trigger")

    def fire_event(self, *, event_name: str) -> list[str]:
        raise NotImplementedError("Scheduler.fire_event")

    def tick(self, *, now: datetime | None = None) -> list[RunOutcome]:
        raise NotImplementedError("Scheduler.tick")

    def pending_count(self) -> int:
        raise NotImplementedError("Scheduler.pending_count")
