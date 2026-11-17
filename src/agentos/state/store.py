"""状态存储（模块 B，负责人：成员 B）。

接口来源：docx/04-接口规范.md 第 4.1 节。端口定义：agentos.core.ports.StateStorePort。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agentos.core.models import Checkpoint, Event, RunRecord, RunStatus, StepRecord


class SQLiteStateStore:
    """基于 SQLite 的状态存储实现。

    实现要求：

    1. 构造时创建 runs、steps、checkpoints、events 四张表并建立索引。
    2. 每次写操作在单个事务内提交，异常时回滚。
    3. 时间字段以 ISO 8601 字符串存储，读回时补齐 UTC 时区。
    4. get_run 查不到记录时抛出 RunNotFoundError。
    5. latest_checkpoint 取 step_no 最大的一条；无检查点返回 None。
    6. list_runs 按 created_at 升序返回。
    """

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path

    def create_run(self, *, agent: str, goal: str, params: Mapping[str, Any] | None = None) -> RunRecord:
        raise NotImplementedError("SQLiteStateStore.create_run")

    def get_run(self, run_id: str) -> RunRecord:
        raise NotImplementedError("SQLiteStateStore.get_run")

    def save_run(self, record: RunRecord) -> None:
        raise NotImplementedError("SQLiteStateStore.save_run")

    def list_runs(self, status: RunStatus | None = None) -> list[RunRecord]:
        raise NotImplementedError("SQLiteStateStore.list_runs")

    def append_step(self, step: StepRecord) -> None:
        raise NotImplementedError("SQLiteStateStore.append_step")

    def list_steps(self, run_id: str) -> list[StepRecord]:
        raise NotImplementedError("SQLiteStateStore.list_steps")

    def save_checkpoint(self, checkpoint: Checkpoint) -> None:
        raise NotImplementedError("SQLiteStateStore.save_checkpoint")

    def latest_checkpoint(self, run_id: str) -> Checkpoint | None:
        raise NotImplementedError("SQLiteStateStore.latest_checkpoint")

    def append_event(self, event: Event) -> None:
        raise NotImplementedError("SQLiteStateStore.append_event")

    def list_events(self, *, run_id: str | None = None, kind: str | None = None) -> list[Event]:
        raise NotImplementedError("SQLiteStateStore.list_events")

    def close(self) -> None:
        raise NotImplementedError("SQLiteStateStore.close")
