"""内核装配（模块 A，负责人：成员 A）。

接口来源：docx/04-接口规范.md 第 3.4 节。端口定义：agentos.core.ports.KernelPort。
本类是应用层唯一依赖面：应用只通过 run、submit、resume、confirm、tick 使用内核。
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from agentos.core.clock import ClockPort, SystemClock
from agentos.core.config import KernelConfig, load_config
from agentos.core.errors import SchedulerError
from agentos.core.models import PermissionDecision, PermissionVerdict, RunOutcome
from agentos.core.ports import (
    LLMPort,
    MemoryPort,
    MessageBusPort,
    PermissionPort,
    RuntimePort,
    SchedulerPort,
    StateStorePort,
    ToolRegistryPort,
)
from agentos.state.bus import SharedMessageBus
from agentos.state.memory import LayeredMemory
from agentos.state.store import SQLiteStateStore


class _AllowAllPermission:
    def evaluate(self, *, agent: str, tool: str, arguments: Mapping[str, Any]) -> PermissionVerdict:
        return PermissionVerdict(decision=PermissionDecision.ALLOW, reason="开发模式默认允许")


class AgentOS:
    """内核装配与对外入口。

    实现要求：

    1. 构造函数按注入优先、缺省自建的顺序装配六个部件：
       store、memory、bus、registry、permission、executor，再装配 runtime 与 scheduler。
       自建时使用 KernelConfig 中的 db_path 与 policy_path。
       未提供 policy_path 时使用允许全部的内置策略，仅限开发与测试。
    2. run 为同步入口：直接调用 runtime.start 并返回结果，不经过调度队列。
    3. submit、resume、confirm、tick 原样转发到 scheduler 或 runtime。
    4. close 依次关闭 store 与 bus；重复调用不抛异常。
    5. 暴露 registry 属性，应用通过它注册工具。
    6. tick 在消息队列为空时返回空列表，不抛异常。
    7. 任何未注入部件缺失导致装配失败时抛出 SchedulerError。
    """

    def __init__(
        self,
        *,
        llm: LLMPort,
        config: KernelConfig | None = None,
        store: StateStorePort | None = None,
        memory: MemoryPort | None = None,
        bus: MessageBusPort | None = None,
        registry: ToolRegistryPort | None = None,
        permission: PermissionPort | None = None,
        clock: ClockPort | None = None,
    ) -> None:
        self._llm = llm
        self._config = config or load_config(None)
        self._clock = clock or SystemClock()
        self._store = store
        self._memory = memory
        self._bus = bus
        self._registry = registry
        self._permission = permission
        self._runtime: RuntimePort | None = None
        self._scheduler: SchedulerPort | None = None
        self._closed = False

        try:
            from agentos.control.permission import PolicyPermissionEngine, load_policy
            from agentos.control.tools import ToolExecutor, ToolRegistry
            from agentos.exec.runtime import Runtime
            from agentos.exec.scheduler import Scheduler

            self._store = self._store or SQLiteStateStore(self._config.db_path)
            self._memory = self._memory or LayeredMemory(self._config.db_path)
            self._bus = self._bus or SharedMessageBus(self._config.db_path)
            self._registry = self._registry or ToolRegistry()
            if self._permission is None:
                self._permission = (
                    PolicyPermissionEngine(load_policy(self._config.policy_path))
                    if self._config.policy_path
                    else _AllowAllPermission()
                )
            executor = ToolExecutor(
                registry=self._registry,
                permission=self._permission,
                store=self._store,
                max_workers=self._config.scheduler.max_tool_concurrency,
            )
            self._runtime = Runtime(
                store=self._store,
                memory=self._memory,
                llm=self._llm,
                registry=self._registry,
                executor=executor,
                clock=self._clock,
                config=self._config.runtime,
                llm_gate=threading.BoundedSemaphore(self._config.scheduler.max_llm_concurrency),
            )
            self._scheduler = Scheduler(
                runtime=self._runtime,
                store=self._store,
                clock=self._clock,
                config=self._config.scheduler,
            )
        except Exception as exc:
            raise SchedulerError(f"AgentOS 装配失败：{exc}", detail={"error": str(exc)}) from exc

    @property
    def registry(self) -> ToolRegistryPort:
        if self._registry is None:
            raise SchedulerError("工具注册表未装配")
        return self._registry

    @property
    def store(self) -> StateStorePort:
        if self._store is None:
            raise SchedulerError("状态存储未装配")
        return self._store

    @property
    def bus(self) -> MessageBusPort:
        if self._bus is None:
            raise SchedulerError("消息总线未装配")
        return self._bus

    def run(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
    ) -> RunOutcome:
        return self._require_runtime().start(agent=agent, goal=goal, params=params)

    def submit(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        priority: int = 0,
    ) -> str:
        return self._require_scheduler().submit(
            agent=agent,
            goal=goal,
            params=params,
            priority=priority,
        )

    def resume(self, *, run_id: str) -> RunOutcome:
        return self._require_runtime().resume(run_id=run_id)

    def confirm(self, *, run_id: str, approved: bool) -> RunOutcome:
        return self._require_runtime().confirm(run_id=run_id, approved=approved)

    def tick(self, *, now: datetime | None = None) -> list[RunOutcome]:
        return self._require_scheduler().tick(now=now)

    def close(self) -> None:
        if self._closed:
            return
        self.store.close()
        for component in (self._memory, self.bus):
            close = getattr(component, "close", None)
            if callable(close):
                close()
        self._closed = True

    def _require_runtime(self) -> RuntimePort:
        if self._runtime is None:
            raise SchedulerError("Runtime 未装配")
        return self._runtime

    def _require_scheduler(self) -> SchedulerPort:
        if self._scheduler is None:
            raise SchedulerError("Scheduler 未装配")
        return self._scheduler
