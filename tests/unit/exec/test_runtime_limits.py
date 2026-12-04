"""执行管理资源约束单体测试（模块 A）。"""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence

from agentos.core.config import RuntimeConfig
from agentos.core.models import (
    ChatMessage,
    LLMResponse,
    RunStatus,
    ToolCall,
    ToolOutcome,
    ToolSchema,
    ToolSpec,
)
from agentos.exec.runtime import Runtime
from tests.fakes import (
    FakeClock,
    InMemoryMemory,
    InMemoryStateStore,
    ScriptedLLM,
    StubExecutor,
    StubRegistry,
    allow_outcome,
    confirm_outcome,
)

FINAL = LLMResponse(final="done")


def call(call_id: str = "c1", **arguments: object) -> ToolCall:
    return ToolCall(call_id=call_id, tool="echo", arguments=dict(arguments))


def tool_response(*calls: ToolCall) -> LLMResponse:
    return LLMResponse(tool_calls=tuple(calls))


def build(
    *,
    responses: Sequence[LLMResponse | Exception],
    outcomes: Sequence[ToolOutcome] | None = None,
    config: RuntimeConfig | None = None,
    clock: FakeClock | None = None,
) -> tuple[Runtime, InMemoryStateStore, ScriptedLLM]:
    store = InMemoryStateStore()
    model = ScriptedLLM(responses)
    registry = StubRegistry([ToolSpec(name="echo", description="回显", handler=lambda **_: "ok")])
    runtime = Runtime(
        store=store,
        memory=InMemoryMemory(),
        llm=model,
        registry=registry,
        executor=StubExecutor(outcomes),
        clock=clock or FakeClock(),
        config=config,
    )
    return runtime, store, model


def test_confirmation_after_timeout_is_treated_as_denied() -> None:
    clock = FakeClock()
    runtime, store, _ = build(
        responses=[tool_response(call()), FINAL],
        outcomes=[confirm_outcome(), allow_outcome()],
        config=RuntimeConfig(confirm_timeout_s=30.0),
        clock=clock,
    )
    suspended = runtime.start(agent="a", goal="g")
    assert suspended.status is RunStatus.WAITING_CONFIRM

    clock.advance(31.0)
    outcome = runtime.confirm(run_id=suspended.run_id, approved=True)

    steps = store.list_steps(outcome.run_id)
    assert len(steps) == 1
    assert steps[0].ok is False
    assert "confirmation_timeout" in steps[0].observation
    assert outcome.status is RunStatus.SUCCEEDED


def test_confirmation_within_timeout_is_executed() -> None:
    clock = FakeClock()
    runtime, store, _ = build(
        responses=[tool_response(call()), FINAL],
        outcomes=[confirm_outcome(), allow_outcome()],
        config=RuntimeConfig(confirm_timeout_s=30.0),
        clock=clock,
    )
    suspended = runtime.start(agent="a", goal="g")

    clock.advance(10.0)
    outcome = runtime.confirm(run_id=suspended.run_id, approved=True)

    steps = store.list_steps(outcome.run_id)
    assert steps[0].ok is True
    assert "timeout" not in steps[0].observation


def test_context_is_trimmed_to_budget_keeping_newest_steps() -> None:
    budget = 90
    responses = [tool_response(call(call_id=f"c{index}", index=index)) for index in range(4)]
    responses.append(FINAL)
    runtime, _, llm = build(
        responses=responses,
        outcomes=[allow_outcome() for _ in range(4)],
        config=RuntimeConfig(context_token_budget=budget),
    )

    runtime.start(agent="a", goal="g")

    last_context = llm.calls[-1]
    total_chars = sum(len(message.content) for message in last_context)
    payload = "\n".join(message.content for message in last_context)
    assert total_chars <= budget
    assert 'index": 3' in payload
    assert 'index": 0' not in payload


def test_context_keeps_goal_even_when_budget_is_small() -> None:
    runtime, _, llm = build(
        responses=[FINAL],
        config=RuntimeConfig(context_token_budget=20),
    )
    runtime.start(agent="a", goal="重要目标")

    payload = "\n".join(message.content for message in llm.calls[0])
    assert "重要目标" in payload


class GatedLLM:
    """记录并发进入次数的模型替身。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.calls = 0

    def complete(
        self,
        *,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSchema] = (),
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        with self._lock:
            self.active += 1
            self.calls += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(0.05)
        with self._lock:
            self.active -= 1
        return LLMResponse(final="done")


def test_llm_gate_limits_concurrent_model_calls() -> None:
    gate = threading.BoundedSemaphore(2)
    model = GatedLLM()
    runtime = Runtime(
        store=InMemoryStateStore(),
        memory=InMemoryMemory(),
        llm=model,
        registry=StubRegistry([]),
        executor=StubExecutor([]),
        clock=FakeClock(),
        llm_gate=gate,
    )

    errors: list[Exception] = []

    def worker(index: int) -> None:
        try:
            runtime.start(agent=f"agent-{index}", goal="g")
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert errors == []
    assert model.calls == 4
    assert model.max_active <= 2
