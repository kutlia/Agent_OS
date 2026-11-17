"""冻结数据契约：全部模块共享的数据结构。

本文件属于冻结接口层（见 docx/04-接口规范.md），三个模块均不得修改。
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def utc_now() -> datetime:
    """返回带 UTC 时区的当前时间。"""
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    """生成带前缀的短标识。"""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class RunStatus(StrEnum):
    """一次 run 的生命周期状态。"""

    PENDING = "pending"
    RUNNING = "running"
    WAITING_CONFIRM = "waiting_confirm"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATUSES: frozenset[RunStatus] = frozenset(
    {RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED}
)


class TerminationReason(StrEnum):
    """一次 run 的终止原因。"""

    GOAL_DONE = "goal_done"
    MAX_STEPS = "max_steps"
    TIMEOUT = "timeout"
    REPEATED_ACTION = "repeated_action"
    ERROR = "error"
    CANCELLED = "cancelled"


class PermissionDecision(StrEnum):
    """权限判定结果。"""

    ALLOW = "allow"
    CONFIRM = "confirm"
    DENY = "deny"


class RiskLevel(StrEnum):
    """工具副作用等级。"""

    READ = "read"
    WRITE = "write"
    DESTRUCTIVE = "destructive"


class TriggerKind(StrEnum):
    """触发源类型。"""

    TIMER = "timer"
    EVENT = "event"
    DEPENDENCY = "dependency"


class MemoryLayer(StrEnum):
    """记忆分层。"""

    WORKING = "working"
    SESSION = "session"
    PERSISTENT = "persistent"


class MessageKind(StrEnum):
    """消息类型。"""

    REQUEST = "request"
    NOTICE = "notice"
    REPLY = "reply"


@dataclass(frozen=True)
class ChatMessage:
    """提交给模型的单条消息。"""

    role: str
    content: str


@dataclass(frozen=True)
class TokenUsage:
    """单次模型调用的 token 用量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True)
class ToolCall:
    """模型请求的一次工具调用。"""

    call_id: str
    tool: str
    arguments: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolSchema:
    """暴露给模型的工具描述。"""

    name: str
    description: str
    parameters: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LLMResponse:
    """模型单步返回：工具调用集合或终止信号，二者互斥。"""

    tool_calls: tuple[ToolCall, ...] = ()
    final: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)

    def __post_init__(self) -> None:
        if self.tool_calls and self.final is not None:
            raise ValueError("LLMResponse 不能同时包含 tool_calls 与 final")


@dataclass(frozen=True)
class ToolSpec:
    """工具注册条目。

    handler 为可执行对象，不参与相等比较。validator 为可选的参数校验模型类
    （pydantic BaseModel 子类）；为空时由工具运行时按 parameters 中的 required
    字段做缺省校验。
    """

    name: str
    description: str
    parameters: Mapping[str, Any] = field(default_factory=dict)
    risk: RiskLevel = RiskLevel.READ
    timeout_s: float = 30.0
    requires_confirmation: bool = False
    handler: Callable[..., Any] | None = field(default=None, compare=False)
    validator: type[Any] | None = field(default=None, compare=False)

    def schema(self) -> ToolSchema:
        return ToolSchema(name=self.name, description=self.description, parameters=self.parameters)


@dataclass(frozen=True)
class ToolResult:
    """工具执行结果。"""

    ok: bool
    payload: Any = None
    error: str | None = None
    duration_ms: int = 0


@dataclass(frozen=True)
class PermissionVerdict:
    """权限引擎的一次判定。"""

    decision: PermissionDecision
    rule_id: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class ToolOutcome:
    """工具运行时对一次调用的完整处理结果。"""

    decision: PermissionDecision
    executed: bool
    result: ToolResult
    rule_id: str | None = None

    @property
    def needs_confirmation(self) -> bool:
        return self.decision is PermissionDecision.CONFIRM and not self.executed


@dataclass(frozen=True)
class PermissionRule:
    """单条权限规则。path 为可选的路径通配，只对含 path 参数的工具生效。"""

    tool: str
    decision: PermissionDecision
    path: str | None = None
    rule_id: str = ""

    def __post_init__(self) -> None:
        if not self.rule_id:
            object.__setattr__(self, "rule_id", f"rule_{self.tool}_{self.decision.value}")


@dataclass(frozen=True)
class RolePolicy:
    """单个角色的策略集合。default 为无规则命中时的判定。"""

    role: str
    default: PermissionDecision = PermissionDecision.DENY
    rules: tuple[PermissionRule, ...] = ()


@dataclass(frozen=True)
class PermissionPolicy:
    """按角色组织的完整权限策略。"""

    roles: Mapping[str, RolePolicy] = field(default_factory=dict)


@dataclass(frozen=True)
class StepRecord:
    """一次 run 中单步的执行记录。"""

    run_id: str
    step_no: int
    action: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    observation: str = ""
    ok: bool = True
    state_hash: str = ""
    created_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True)
class RunRecord:
    """一次 run 的持久化记录。"""

    run_id: str
    agent: str
    goal: str
    status: RunStatus = RunStatus.PENDING
    params: Mapping[str, Any] = field(default_factory=dict)
    step_count: int = 0
    termination: TerminationReason | None = None
    error: str | None = None
    result: str | None = None
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True)
class Checkpoint:
    """断点续跑所需的检查点。payload 保存重建上下文所需的最小状态。"""

    run_id: str
    step_no: int
    state_hash: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True)
class RunOutcome:
    """一次 run 对外返回的结果。"""

    run_id: str
    status: RunStatus
    termination: TerminationReason | None = None
    result: str | None = None
    steps: int = 0
    error: str | None = None


@dataclass(frozen=True)
class Event:
    """事件日志条目。"""

    event_id: str
    kind: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    run_id: str | None = None
    created_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True)
class Message:
    """智能体之间传递的结构化消息。"""

    msg_id: str
    sender: str
    receiver: str
    kind: MessageKind
    payload: Mapping[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True)
class MemoryItem:
    """一条记忆条目。"""

    item_id: str
    owner: str
    layer: MemoryLayer
    key: str
    value: str
    created_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True)
class Trigger:
    """调度触发源定义。三种类型各自使用对应字段。"""

    trigger_id: str
    kind: TriggerKind
    agent: str
    goal: str
    params: Mapping[str, Any] = field(default_factory=dict)
    interval_s: float | None = None
    event_name: str | None = None
    depends_on: str | None = None
    enabled: bool = True

    def __post_init__(self) -> None:
        required = {
            TriggerKind.TIMER: self.interval_s,
            TriggerKind.EVENT: self.event_name,
            TriggerKind.DEPENDENCY: self.depends_on,
        }[self.kind]
        if required is None:
            raise ValueError(f"{self.kind.value} 触发缺少对应字段")
        if self.kind is TriggerKind.TIMER and (self.interval_s or 0) <= 0:
            raise ValueError("interval_s 必须为正数")
