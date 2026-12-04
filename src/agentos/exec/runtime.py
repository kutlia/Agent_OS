"""执行管理（模块 A，负责人：成员 A）。

接口来源：docx/04-接口规范.md 第 3.2 节。端口定义：agentos.core.ports.RuntimePort。
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from agentos.core.clock import ClockPort
from agentos.core.config import RuntimeConfig
from agentos.core.errors import ConfirmationError, InvalidTransitionError, LLMError
from agentos.core.models import (
    TERMINAL_STATUSES,
    ChatMessage,
    Checkpoint,
    Event,
    LLMResponse,
    RunOutcome,
    RunRecord,
    RunStatus,
    StepRecord,
    TerminationReason,
    ToolCall,
    ToolOutcome,
    new_id,
)
from agentos.core.ports import (
    LLMPort,
    MemoryPort,
    StateStorePort,
    ToolExecutorPort,
    ToolRegistryPort,
)


class Runtime:
    """Runtime：驱动一次 run 的四步循环。

    实现要求：

    1. start 在 run_id 为空时经 store.create_run 建记录；非空时复用已有记录，
       记录不存在由 store 抛出 RunNotFoundError。
    2. 进入循环前把状态置为 RUNNING，写一条 kind="run"、payload.action="start" 的事件。
    3. 每轮依次执行：
       a. 组装上下文：系统提示、目标、最近若干步的动作与观察，
          以及 memory.recall(owner=agent) 召回的条目；上下文按 context_token_budget
          裁剪，超出预算时从最旧的步骤开始丢弃，目标与系统提示始终保留；
          观察以用户消息回填，避免依赖 tool_call_id 关联；
       b. 调用 llm.complete，tools 取 registry.schemas()，温度与最大长度取自配置；
       c. 返回 final 非空时成功终止，termination=GOAL_DONE，result 为 final；
       d. tool_calls 与 final 同时为空时抛出 LLMError；
       e. 按顺序执行本次返回的全部工具调用；
       f. 遇到 needs_confirmation 为真的调用时，把 run 置为 WAITING_CONFIRM，
          写检查点，剩余调用（含当前调用）写入检查点 payload 的 pending_calls，
          本次不记录步骤，返回当前 outcome；
       g. 否则把全部观察拼接为一条观察写入 steps 并保存检查点。
    4. 终止判定顺序固定为 GOAL_DONE、ERROR、TIMEOUT、MAX_STEPS、REPEATED_ACTION。
    5. 连续 max_repeat_actions 次出现工具名与参数完全相同的调用时终止，
       termination=REPEATED_ACTION，status=FAILED。
    6. 步数达到 max_steps 时 termination=MAX_STEPS，status=FAILED。
    7. 自开始时刻起累计耗时超过 timeout_s 时 termination=TIMEOUT，status=FAILED。
    8. 上述终止均不抛异常，原因写入 RunOutcome.error。模型调用异常与工具未注册等
       执行期异常统一终止为 ERROR、status=FAILED。
    9. resume 读取最近检查点；无检查点时从第 1 步重跑。已记录的步骤不重复执行。
       检查点 payload 的 pending_calls 非空时先恢复待确认调用，为空时直接继续模型循环。
       对终态 run 调用 resume 直接返回当前 outcome，不产生模型调用。
    10. confirm 仅在 WAITING_CONFIRM 状态可用，否则抛出 ConfirmationError。
        approved 为真时以 preapproved=True 执行挂起调用并继续循环；
        approved 为假时把该调用记为被拒绝的观察并继续循环。
        自挂起时刻起超过 confirm_timeout_s 时按拒绝处理，观察记为 confirmation_timeout。
    11. cancel 对终态 run 抛出 InvalidTransitionError；否则置为 CANCELLED 并返回。
    12. 每一步写入一条 state_hash：对 "run_id:step_no" 做 SHA-256 并取前 16 位。
    13. llm_gate 非空时，每次模型调用先获取该信号量，用于限制全局并发的模型请求数。
    """

    def __init__(
        self,
        *,
        store: StateStorePort,
        memory: MemoryPort,
        llm: LLMPort,
        registry: ToolRegistryPort,
        executor: ToolExecutorPort,
        clock: ClockPort,
        config: RuntimeConfig | None = None,
        llm_gate: threading.Semaphore | None = None,
    ) -> None:
        self._store = store
        self._memory = memory
        self._llm = llm
        self._registry = registry
        self._executor = executor
        self._clock = clock
        self._config = config or RuntimeConfig()
        self._llm_gate = llm_gate

    def start(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        run_id: str | None = None,
    ) -> RunOutcome:
        record = (
            self._store.get_run(run_id)
            if run_id
            else self._store.create_run(agent=agent, goal=goal, params=params)
        )
        if record.status in TERMINAL_STATUSES:
            raise InvalidTransitionError(f"终态 run 不能重新启动: {record.run_id}")
        record = self._save_record(record, status=RunStatus.RUNNING)
        self._store.append_event(
            Event(event_id=new_id("evt"), kind="run", run_id=record.run_id, payload={"action": "start"})
        )
        return self._drive(record, started_at=self._clock.monotonic())

    def resume(self, *, run_id: str) -> RunOutcome:
        record = self._store.get_run(run_id)
        if record.status in TERMINAL_STATUSES or record.status is RunStatus.WAITING_CONFIRM:
            return self._outcome(record)
        record = self._save_record(record, status=RunStatus.RUNNING)
        return self._drive(record, started_at=self._clock.monotonic())

    def confirm(self, *, run_id: str, approved: bool) -> RunOutcome:
        record = self._store.get_run(run_id)
        if record.status is not RunStatus.WAITING_CONFIRM:
            raise ConfirmationError(f"run 不在等待确认状态: {run_id}")
        checkpoint = self._store.latest_checkpoint(run_id)
        pending = list(checkpoint.payload.get("pending_calls", ())) if checkpoint else []
        if not pending:
            raise ConfirmationError(f"run 缺少待确认调用: {run_id}")

        suspended_at = checkpoint.payload.get("suspended_at") if checkpoint else None
        timed_out = isinstance(suspended_at, (int, float)) and (
            self._clock.monotonic() - float(suspended_at) > self._config.confirm_timeout_s
        )
        if timed_out:
            approved = False

        calls = [self._load_call(item) for item in pending]
        record = self._save_record(record, status=RunStatus.RUNNING)
        outcomes: list[tuple[ToolCall, ToolOutcome]] = []
        first = calls[0]
        if approved:
            outcomes.append(
                (
                    first,
                    self._executor.execute(agent=record.agent, run_id=run_id, call=first, preapproved=True),
                )
            )
        else:
            from agentos.core.models import PermissionDecision, ToolResult

            error = "confirmation_timeout" if timed_out else "confirmation_denied"
            outcomes.append(
                (
                    first,
                    ToolOutcome(
                        decision=PermissionDecision.DENY,
                        executed=False,
                        result=ToolResult(ok=False, error=error),
                    ),
                )
            )

        suspended = self._execute_calls(record, calls[1:], outcomes)
        if suspended is not None:
            return suspended
        record = self._record_step(record, outcomes)
        return self._drive(record, started_at=self._clock.monotonic())

    def cancel(self, *, run_id: str) -> RunOutcome:
        record = self._store.get_run(run_id)
        if record.status in TERMINAL_STATUSES:
            raise InvalidTransitionError(f"终态 run 不能取消: {run_id}")
        record = self._save_record(
            record,
            status=RunStatus.CANCELLED,
            termination=TerminationReason.CANCELLED,
        )
        return self._outcome(record)

    def _drive(self, record: RunRecord, *, started_at: float) -> RunOutcome:
        try:
            while True:
                response = self._complete(record)
                if response.final is not None:
                    record = self._save_record(
                        record,
                        status=RunStatus.SUCCEEDED,
                        termination=TerminationReason.GOAL_DONE,
                        result=response.final,
                    )
                    return self._outcome(record)
                if not response.tool_calls:
                    raise LLMError("模型未返回工具调用或最终结果")

                outcomes: list[tuple[ToolCall, ToolOutcome]] = []
                suspended = self._execute_calls(record, list(response.tool_calls), outcomes)
                if suspended is not None:
                    return suspended
                record = self._record_step(record, outcomes)

                reason = self._limit_reason(record, started_at, outcomes)
                if reason is not None:
                    record = self._save_record(
                        record,
                        status=RunStatus.FAILED,
                        termination=reason,
                        error=reason.value,
                    )
                    return self._outcome(record)
        except Exception as exc:
            record = self._save_record(
                record,
                status=RunStatus.FAILED,
                termination=TerminationReason.ERROR,
                error=str(exc),
            )
            return self._outcome(record)

    def _execute_calls(
        self,
        record: RunRecord,
        calls: list[ToolCall],
        outcomes: list[tuple[ToolCall, ToolOutcome]],
    ) -> RunOutcome | None:
        for index, call in enumerate(calls):
            outcome = self._executor.execute(agent=record.agent, run_id=record.run_id, call=call)
            if outcome.needs_confirmation:
                pending = [call, *calls[index + 1 :]]
                record = self._save_record(record, status=RunStatus.WAITING_CONFIRM)
                self._save_checkpoint(record, pending_calls=pending)
                return self._outcome(record)
            outcomes.append((call, outcome))
        return None

    def _record_step(self, record: RunRecord, outcomes: list[tuple[ToolCall, ToolOutcome]]) -> RunRecord:
        step_no = record.step_count + 1
        state_hash = self._state_hash(record.run_id, step_no)
        calls = [call for call, _ in outcomes]
        self._store.append_step(
            StepRecord(
                run_id=record.run_id,
                step_no=step_no,
                action=",".join(call.tool for call in calls),
                arguments=(
                    dict(calls[0].arguments)
                    if len(calls) == 1
                    else {call.call_id: dict(call.arguments) for call in calls}
                ),
                observation="\n".join(self._observation(outcome) for _, outcome in outcomes),
                ok=all(outcome.result.ok for _, outcome in outcomes),
                state_hash=state_hash,
            )
        )
        record = self._save_record(record, step_count=step_no)
        self._store.save_checkpoint(Checkpoint(run_id=record.run_id, step_no=step_no, state_hash=state_hash))
        return record

    def _messages(self, record: RunRecord) -> list[ChatMessage]:
        head = [
            ChatMessage(role="system", content="你是 AgentOS 管理的智能体。请使用工具完成目标。"),
            ChatMessage(role="user", content=f"目标：{record.goal}"),
        ]
        used = sum(len(message.content) for message in head)
        budget = self._config.context_token_budget

        tail: list[ChatMessage] = []
        memories = self._memory.recall(owner=record.agent)
        if memories:
            memory_message = ChatMessage(
                role="system",
                content="相关记忆：\n" + "\n".join(f"{item.key}: {item.value}" for item in memories),
            )
            if used + len(memory_message.content) <= budget:
                tail.append(memory_message)
                used += len(memory_message.content)

        pairs: list[list[ChatMessage]] = []
        for step in self._store.list_steps(record.run_id):
            pairs.append(
                [
                    ChatMessage(
                        role="assistant",
                        content=f"动作：{step.action} 参数：{json.dumps(step.arguments, ensure_ascii=False)}",
                    ),
                    ChatMessage(role="user", content=f"观察：{step.observation}"),
                ]
            )
        selected: list[list[ChatMessage]] = []
        for pair in reversed(pairs):
            cost = sum(len(message.content) for message in pair)
            if used + cost > budget:
                break
            selected.append(pair)
            used += cost
        history = [message for pair in reversed(selected) for message in pair]
        return [*head, *history, *tail]

    def _complete(self, record: RunRecord) -> LLMResponse:
        if self._llm_gate is None:
            return self._invoke(record)
        with self._llm_gate:
            return self._invoke(record)

    def _invoke(self, record: RunRecord) -> LLMResponse:
        return self._llm.complete(
            messages=self._messages(record),
            tools=self._registry.schemas(),
            temperature=self._config.temperature,
            max_tokens=self._config.max_tokens,
        )

    def _limit_reason(
        self,
        record: RunRecord,
        started_at: float,
        outcomes: list[tuple[ToolCall, ToolOutcome]],
    ) -> TerminationReason | None:
        if self._clock.monotonic() - started_at > self._config.timeout_s:
            return TerminationReason.TIMEOUT
        if record.step_count >= self._config.max_steps:
            return TerminationReason.MAX_STEPS
        if len(outcomes) == 1:
            steps = self._store.list_steps(record.run_id)
            recent = steps[-self._config.max_repeat_actions :]
            if len(recent) == self._config.max_repeat_actions:
                signature = (recent[-1].action, dict(recent[-1].arguments))
                if all((step.action, dict(step.arguments)) == signature for step in recent):
                    return TerminationReason.REPEATED_ACTION
        return None

    def _save_checkpoint(self, record: RunRecord, *, pending_calls: list[ToolCall]) -> None:
        self._store.save_checkpoint(
            Checkpoint(
                run_id=record.run_id,
                step_no=record.step_count,
                state_hash=self._state_hash(record.run_id, record.step_count),
                payload={
                    "pending_calls": [self._dump_call(call) for call in pending_calls],
                    "suspended_at": self._clock.monotonic(),
                },
            )
        )

    def _save_record(self, record: RunRecord, **changes: Any) -> RunRecord:
        updated = replace(record, updated_at=self._clock.now(), **changes)
        self._store.save_run(updated)
        return updated

    @staticmethod
    def _outcome(record: RunRecord) -> RunOutcome:
        return RunOutcome(
            run_id=record.run_id,
            status=record.status,
            termination=record.termination,
            result=record.result,
            steps=record.step_count,
            error=record.error,
        )

    @staticmethod
    def _observation(outcome: ToolOutcome) -> str:
        if outcome.result.error:
            return outcome.result.error
        if isinstance(outcome.result.payload, str):
            return outcome.result.payload
        return json.dumps(outcome.result.payload, ensure_ascii=False)

    @staticmethod
    def _state_hash(run_id: str, step_no: int) -> str:
        return hashlib.sha256(f"{run_id}:{step_no}".encode()).hexdigest()[:16]

    @staticmethod
    def _dump_call(call: ToolCall) -> dict[str, Any]:
        return {"call_id": call.call_id, "tool": call.tool, "arguments": dict(call.arguments)}

    @staticmethod
    def _load_call(raw: Mapping[str, Any]) -> ToolCall:
        return ToolCall(
            call_id=str(raw["call_id"]),
            tool=str(raw["tool"]),
            arguments=dict(raw.get("arguments", {})),
        )
