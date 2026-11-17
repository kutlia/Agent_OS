"""冻结端口契约：模块之间唯一的调用面。

本文件属于冻结接口层（见 docx/04-接口规范.md）。模块实现必须满足这些
Protocol；跨模块调用只允许经过这些方法，禁止直接引用其它模块的内部实现。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from agentos.core.models import (
    ChatMessage,
    Checkpoint,
    Event,
    LLMResponse,
    MemoryItem,
    MemoryLayer,
    Message,
    MessageKind,
    PermissionVerdict,
    RunOutcome,
    RunRecord,
    RunStatus,
    StepRecord,
    ToolCall,
    ToolOutcome,
    ToolSchema,
    ToolSpec,
    Trigger,
)


@runtime_checkable
class LLMPort(Protocol):
    """模型接入端口。实现负责协议转换与错误归一化。"""

    def complete(
        self,
        *,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSchema] = (),
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """单次模型调用。失败时抛出 LLMError。"""
        ...


@runtime_checkable
class StateStorePort(Protocol):
    """状态存储端口。实现负责全部持久化，调用方不感知存储介质。"""

    def create_run(self, *, agent: str, goal: str, params: Mapping[str, Any] | None = None) -> RunRecord: ...

    def get_run(self, run_id: str) -> RunRecord:
        """不存在时抛出 RunNotFoundError。"""
        ...

    def save_run(self, record: RunRecord) -> None: ...

    def list_runs(self, status: RunStatus | None = None) -> list[RunRecord]: ...

    def append_step(self, step: StepRecord) -> None: ...

    def list_steps(self, run_id: str) -> list[StepRecord]: ...

    def save_checkpoint(self, checkpoint: Checkpoint) -> None: ...

    def latest_checkpoint(self, run_id: str) -> Checkpoint | None: ...

    def append_event(self, event: Event) -> None: ...

    def list_events(self, *, run_id: str | None = None, kind: str | None = None) -> list[Event]: ...

    def close(self) -> None: ...


@runtime_checkable
class MemoryPort(Protocol):
    """记忆端口。三层记忆共用同一接口，由 layer 区分。"""

    def add(self, *, owner: str, layer: MemoryLayer, key: str, value: str) -> MemoryItem: ...

    def recall(
        self,
        *,
        owner: str,
        query: str = "",
        layer: MemoryLayer | None = None,
        limit: int = 5,
    ) -> list[MemoryItem]:
        """query 为空时按写入时间倒序返回；非空时按全文检索相关度返回。"""
        ...

    def forget(self, *, owner: str, layer: MemoryLayer | None = None) -> int:
        """删除记忆条目，返回删除数量。"""
        ...


@runtime_checkable
class MessageBusPort(Protocol):
    """协作通信端口：点对点消息与任务级共享状态。"""

    def publish(
        self,
        *,
        sender: str,
        receiver: str,
        kind: MessageKind,
        payload: Mapping[str, Any] | None = None,
    ) -> Message: ...

    def fetch(self, *, receiver: str, limit: int = 10) -> list[Message]:
        """按投递顺序取出并移除消息。"""
        ...

    def set_shared(self, *, scope: str, key: str, value: Any) -> None: ...

    def get_shared(self, *, scope: str, key: str) -> Any:
        """键不存在时抛出 KeyError。"""
        ...


@runtime_checkable
class ToolRegistryPort(Protocol):
    """工具注册端口。"""

    def register(self, spec: ToolSpec) -> None:
        """重复注册同名工具时抛出 ValueError。"""
        ...

    def get(self, name: str) -> ToolSpec:
        """不存在时抛出 ToolNotFoundError。"""
        ...

    def names(self) -> list[str]: ...

    def schemas(self) -> list[ToolSchema]: ...


@runtime_checkable
class ToolExecutorPort(Protocol):
    """工具运行时端口。权限判定与执行在此处唯一收口。"""

    def execute(
        self,
        *,
        agent: str,
        run_id: str,
        call: ToolCall,
        preapproved: bool = False,
    ) -> ToolOutcome:
        """preapproved 为真表示人工已确认，跳过 confirm 分支。"""
        ...


@runtime_checkable
class PermissionPort(Protocol):
    """权限判定端口。"""

    def evaluate(self, *, agent: str, tool: str, arguments: Mapping[str, Any]) -> PermissionVerdict: ...


@runtime_checkable
class RuntimePort(Protocol):
    """执行管理端口。"""

    def start(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        run_id: str | None = None,
    ) -> RunOutcome:
        """新建并推进一次 run。run_id 由调用方指定时复用已有记录。"""
        ...

    def resume(self, *, run_id: str) -> RunOutcome:
        """从最近检查点继续；无检查点时从头开始。"""
        ...

    def confirm(self, *, run_id: str, approved: bool) -> RunOutcome:
        """处理待确认动作。非 WAITING_CONFIRM 状态抛出 ConfirmationError。"""
        ...

    def cancel(self, *, run_id: str) -> RunOutcome: ...


@runtime_checkable
class SchedulerPort(Protocol):
    """任务调度端口。tick 为确定性驱动入口，线程封装不进入契约。"""

    def submit(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        priority: int = 0,
    ) -> str:
        """priority 取 0 至 2，数值越大优先级越高。"""
        ...

    def register_trigger(self, trigger: Trigger) -> None: ...

    def fire_event(self, *, event_name: str) -> list[str]:
        """触发全部订阅该事件的触发器，返回新提交的 run_id。"""
        ...

    def tick(self, *, now: datetime | None = None) -> list[RunOutcome]:
        """推进一次调度：计算到期触发器并执行就绪任务。"""
        ...

    def pending_count(self) -> int: ...


@runtime_checkable
class KernelPort(Protocol):
    """内核装配端口，是应用层唯一依赖面。"""

    def run(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
    ) -> RunOutcome: ...

    def submit(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        priority: int = 0,
    ) -> str: ...

    def resume(self, *, run_id: str) -> RunOutcome: ...

    def confirm(self, *, run_id: str, approved: bool) -> RunOutcome: ...

    def tick(self, *, now: datetime | None = None) -> list[RunOutcome]: ...

    def close(self) -> None: ...
