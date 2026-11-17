"""测试替身：内存实现与脚本化对象。

这些替身只服务于测试，不进入生产装配。生产装配使用 state、control、exec 中的实现。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from agentos.core.errors import RunNotFoundError
from agentos.core.models import (
    ChatMessage,
    Checkpoint,
    Event,
    LLMResponse,
    MemoryItem,
    MemoryLayer,
    Message,
    MessageKind,
    PermissionDecision,
    PermissionVerdict,
    RunOutcome,
    RunRecord,
    RunStatus,
    StepRecord,
    ToolCall,
    ToolOutcome,
    ToolResult,
    ToolSchema,
    ToolSpec,
    new_id,
    utc_now,
)


class FakeClock:
    """可推进的确定性时钟。"""

    def __init__(self, start: datetime | None = None, monotonic_start: float = 0.0) -> None:
        self._now = start or datetime(2026, 1, 1, tzinfo=UTC)
        self._monotonic = monotonic_start

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)
        self._monotonic += seconds


class ScriptedLLM:
    """按脚本依次返回响应的模型替身。

    脚本项为 LLMResponse 时正常返回；为 Exception 实例时抛出该异常。
    脚本耗尽时抛出 AssertionError，用于暴露被测代码的多余调用。
    on_call 在每次调用后以调用序号（从 0 开始）被回调，用于推进假时钟。
    """

    def __init__(
        self,
        responses: Sequence[LLMResponse | Exception],
        on_call: Callable[[int], None] | None = None,
    ) -> None:
        self._responses: list[LLMResponse | Exception] = list(responses)
        self._on_call = on_call
        self.calls: list[list[ChatMessage]] = []
        self.tools_seen: list[list[ToolSchema]] = []

    @property
    def remaining(self) -> int:
        return len(self._responses)

    def complete(
        self,
        *,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSchema] = (),
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        self.calls.append(list(messages))
        self.tools_seen.append(list(tools))
        index = len(self.calls) - 1
        if self._on_call is not None:
            self._on_call(index)
        if not self._responses:
            raise AssertionError("ScriptedLLM 脚本已耗尽")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class RecordingRuntime:
    """记录 start 调用的 RuntimePort 替身，供调度器单测使用。"""

    def __init__(self) -> None:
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
        return RunOutcome(run_id=run_id or new_id("run"), status=RunStatus.SUCCEEDED, steps=1)

    def resume(self, *, run_id: str) -> RunOutcome:
        return RunOutcome(run_id=run_id, status=RunStatus.SUCCEEDED, steps=1)

    def confirm(self, *, run_id: str, approved: bool) -> RunOutcome:
        return RunOutcome(run_id=run_id, status=RunStatus.SUCCEEDED, steps=1)

    def cancel(self, *, run_id: str) -> RunOutcome:
        return RunOutcome(run_id=run_id, status=RunStatus.CANCELLED, steps=0)


class InMemoryStateStore:
    """StateStorePort 的内存实现。"""

    def __init__(self) -> None:
        self._runs: dict[str, RunRecord] = {}
        self._steps: dict[str, list[StepRecord]] = {}
        self._checkpoints: dict[str, list[Checkpoint]] = {}
        self._events: list[Event] = []
        self.closed = False

    def create_run(self, *, agent: str, goal: str, params: Mapping[str, Any] | None = None) -> RunRecord:
        record = RunRecord(
            run_id=new_id("run"),
            agent=agent,
            goal=goal,
            params=dict(params or {}),
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        self._runs[record.run_id] = record
        self._steps[record.run_id] = []
        self._checkpoints[record.run_id] = []
        return record

    def get_run(self, run_id: str) -> RunRecord:
        try:
            return self._runs[run_id]
        except KeyError as exc:
            raise RunNotFoundError(f"run 不存在: {run_id}", detail={"run_id": run_id}) from exc

    def save_run(self, record: RunRecord) -> None:
        self._runs[record.run_id] = record

    def list_runs(self, status: RunStatus | None = None) -> list[RunRecord]:
        items = sorted(self._runs.values(), key=lambda r: r.created_at)
        if status is None:
            return list(items)
        return [r for r in items if r.status is status]

    def append_step(self, step: StepRecord) -> None:
        self._steps.setdefault(step.run_id, []).append(step)

    def list_steps(self, run_id: str) -> list[StepRecord]:
        return sorted(self._steps.get(run_id, []), key=lambda s: s.step_no)

    def save_checkpoint(self, checkpoint: Checkpoint) -> None:
        self._checkpoints.setdefault(checkpoint.run_id, []).append(checkpoint)

    def latest_checkpoint(self, run_id: str) -> Checkpoint | None:
        items = self._checkpoints.get(run_id, [])
        if not items:
            return None
        return max(items, key=lambda c: c.step_no)

    def append_event(self, event: Event) -> None:
        self._events.append(event)

    def list_events(self, *, run_id: str | None = None, kind: str | None = None) -> list[Event]:
        items = self._events
        if run_id is not None:
            items = [e for e in items if e.run_id == run_id]
        if kind is not None:
            items = [e for e in items if e.kind == kind]
        return list(items)

    def close(self) -> None:
        self.closed = True


class InMemoryMemory:
    """MemoryPort 的内存实现：query 采用大小写不敏感的子串匹配。"""

    def __init__(self, *, limit_items: int = 1000) -> None:
        self._items: list[MemoryItem] = []
        self._limit = limit_items

    def add(self, *, owner: str, layer: MemoryLayer, key: str, value: str) -> MemoryItem:
        item = MemoryItem(
            item_id=new_id("mem"),
            owner=owner,
            layer=layer,
            key=key,
            value=value,
            created_at=utc_now(),
        )
        self._items.append(item)
        return item

    def recall(
        self,
        *,
        owner: str,
        query: str = "",
        layer: MemoryLayer | None = None,
        limit: int = 5,
    ) -> list[MemoryItem]:
        candidates = [i for i in self._items if i.owner == owner and (layer is None or i.layer is layer)]
        if query:
            needle = query.lower()
            candidates = [i for i in candidates if needle in i.key.lower() or needle in i.value.lower()]
        candidates.sort(key=lambda i: i.created_at, reverse=True)
        return candidates[:limit]

    def forget(self, *, owner: str, layer: MemoryLayer | None = None) -> int:
        keep = [i for i in self._items if not (i.owner == owner and (layer is None or i.layer is layer))]
        removed = len(self._items) - len(keep)
        self._items = keep
        return removed


class InMemoryBus:
    """MessageBusPort 的内存实现。"""

    def __init__(self) -> None:
        self._messages: list[Message] = []
        self._shared: dict[tuple[str, str], Any] = {}

    def publish(
        self,
        *,
        sender: str,
        receiver: str,
        kind: MessageKind,
        payload: Mapping[str, Any] | None = None,
    ) -> Message:
        msg = Message(
            msg_id=new_id("msg"),
            sender=sender,
            receiver=receiver,
            kind=kind,
            payload=dict(payload or {}),
            created_at=utc_now(),
        )
        self._messages.append(msg)
        return msg

    def fetch(self, *, receiver: str, limit: int = 10) -> list[Message]:
        if limit <= 0:
            raise ValueError("limit 必须为正整数")
        matched = [m for m in self._messages if m.receiver == receiver][:limit]
        self._messages = [m for m in self._messages if m not in matched]
        return matched

    def set_shared(self, *, scope: str, key: str, value: Any) -> None:
        self._shared[(scope, key)] = value

    def get_shared(self, *, scope: str, key: str) -> Any:
        return self._shared[(scope, key)]

    def close(self) -> None:
        return None


class FixedPermission:
    """恒返回固定判定的权限替身。"""

    def __init__(
        self,
        decision: PermissionDecision = PermissionDecision.ALLOW,
        *,
        rule_id: str | None = None,
    ) -> None:
        self._decision = decision
        self._rule_id = rule_id

    def evaluate(self, *, agent: str, tool: str, arguments: Mapping[str, Any]) -> PermissionVerdict:
        return PermissionVerdict(decision=self._decision, rule_id=self._rule_id)


class StubRegistry:
    """按名字返回预置 ToolSpec 的注册表替身。"""

    def __init__(self, specs: Sequence[ToolSpec] = ()) -> None:
        self._specs: dict[str, ToolSpec] = {s.name: s for s in specs}

    def register(self, spec: ToolSpec) -> None:
        self._specs[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        from agentos.core.errors import ToolNotFoundError

        try:
            return self._specs[name]
        except KeyError as exc:
            raise ToolNotFoundError(f"工具不存在: {name}") from exc

    def names(self) -> list[str]:
        return list(self._specs)

    def schemas(self) -> list[ToolSchema]:
        return [s.schema() for s in self._specs.values()]


class StubExecutor:
    """按脚本返回 ToolOutcome 的执行器替身，记录调用参数。"""

    def __init__(self, outcomes: Sequence[ToolOutcome] | None = None) -> None:
        self._outcomes: list[ToolOutcome] = list(outcomes or [])
        self.calls: list[dict[str, Any]] = []

    def push(self, outcome: ToolOutcome) -> None:
        self._outcomes.append(outcome)

    def execute(
        self,
        *,
        agent: str,
        run_id: str,
        call: ToolCall,
        preapproved: bool = False,
    ) -> ToolOutcome:
        self.calls.append({"agent": agent, "run_id": run_id, "call": call, "preapproved": preapproved})
        if not self._outcomes:
            return ToolOutcome(
                decision=PermissionDecision.ALLOW,
                executed=True,
                result=ToolResult(ok=True, payload="ok"),
            )
        return self._outcomes.pop(0)


def allow_outcome(payload: Any = "ok") -> ToolOutcome:
    """构造允许并执行成功的工具结果。"""
    return ToolOutcome(
        decision=PermissionDecision.ALLOW,
        executed=True,
        result=ToolResult(ok=True, payload=payload),
    )


def confirm_outcome() -> ToolOutcome:
    """构造需要人工确认的工具结果。"""
    return ToolOutcome(
        decision=PermissionDecision.CONFIRM,
        executed=False,
        result=ToolResult(ok=False, error="pending_confirmation"),
    )


def deny_outcome() -> ToolOutcome:
    """构造被拒绝的工具结果。"""
    return ToolOutcome(
        decision=PermissionDecision.DENY,
        executed=False,
        result=ToolResult(ok=False, error="permission_denied"),
    )
