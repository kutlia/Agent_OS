"""执行管理单体测试（模块 A）。"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import pytest

from agentos.core.config import RuntimeConfig
from agentos.core.errors import ConfirmationError, InvalidTransitionError, LLMError, RunNotFoundError
from agentos.core.models import (
    LLMResponse,
    MemoryLayer,
    RunStatus,
    TerminationReason,
    ToolCall,
    ToolOutcome,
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


def call(name: str = "echo", call_id: str = "c1", **arguments: object) -> ToolCall:
    return ToolCall(call_id=call_id, tool=name, arguments=dict(arguments))


def tool_response(*calls: ToolCall) -> LLMResponse:
    return LLMResponse(tool_calls=tuple(calls))


def build(
    *,
    responses: Sequence[LLMResponse | Exception],
    outcomes: Sequence[ToolOutcome] | None = None,
    config: RuntimeConfig | None = None,
    clock: FakeClock | None = None,
    on_call: Callable[[int], None] | None = None,
) -> tuple[Runtime, InMemoryStateStore, ScriptedLLM, StubExecutor]:
    store = InMemoryStateStore()
    llm = ScriptedLLM(responses, on_call=on_call)
    registry = StubRegistry([ToolSpec(name="echo", description="回显", handler=lambda **_: "ok")])
    executor = StubExecutor(outcomes)
    runtime = Runtime(
        store=store,
        memory=InMemoryMemory(),
        llm=llm,
        registry=registry,
        executor=executor,
        clock=clock or FakeClock(),
        config=config,
    )
    return runtime, store, llm, executor


def test_immediate_final_succeeds() -> None:
    runtime, _, _, _ = build(responses=[FINAL])
    outcome = runtime.start(agent="a", goal="g")
    assert outcome.status is RunStatus.SUCCEEDED
    assert outcome.termination is TerminationReason.GOAL_DONE
    assert outcome.result == "done"
    assert outcome.steps == 0


def test_context_contains_goal_and_history() -> None:
    runtime, _, llm, _ = build(responses=[tool_response(call()), FINAL], outcomes=[allow_outcome()])
    runtime.start(agent="a", goal="找出论文")
    first_context = "\n".join(m.content for m in llm.calls[0])
    assert "找出论文" in first_context
    second_context = "\n".join(m.content for m in llm.calls[1])
    assert "找出论文" in second_context


def test_tool_schemas_are_forwarded() -> None:
    runtime, _, llm, _ = build(responses=[FINAL])
    runtime.start(agent="a", goal="g")
    assert [s.name for s in llm.tools_seen[0]] == ["echo"]


def test_tool_call_then_final_records_step() -> None:
    runtime, store, _, executor = build(responses=[tool_response(call()), FINAL], outcomes=[allow_outcome()])
    outcome = runtime.start(agent="a", goal="g")
    assert outcome.status is RunStatus.SUCCEEDED
    assert outcome.steps == 1
    steps = store.list_steps(outcome.run_id)
    assert len(steps) == 1
    assert steps[0].action == "echo"
    assert executor.calls[0]["agent"] == "a"


def test_state_hash_is_sixteen_hex_chars() -> None:
    runtime, store, _, _ = build(responses=[tool_response(call()), FINAL], outcomes=[allow_outcome()])
    outcome = runtime.start(agent="a", goal="g")
    digest = store.list_steps(outcome.run_id)[0].state_hash
    assert len(digest) == 16
    assert all(ch in "0123456789abcdef" for ch in digest)


def test_max_steps_terminates_with_failure() -> None:
    responses = [tool_response(call(call_id=f"c{i}", i=i)) for i in range(3)] + [FINAL]
    outcomes = [allow_outcome() for _ in range(3)]
    runtime, _, _, _ = build(
        responses=responses,
        outcomes=outcomes,
        config=RuntimeConfig(max_steps=2),
    )
    outcome = runtime.start(agent="a", goal="g")
    assert outcome.status is RunStatus.FAILED
    assert outcome.termination is TerminationReason.MAX_STEPS
    assert outcome.steps == 2


def test_repeated_action_terminates() -> None:
    responses = [tool_response(call()), tool_response(call()), tool_response(call())]
    outcomes = [allow_outcome() for _ in range(3)]
    runtime, _, _, _ = build(
        responses=responses,
        outcomes=outcomes,
        config=RuntimeConfig(max_repeat_actions=2, max_steps=10),
    )
    outcome = runtime.start(agent="a", goal="g")
    assert outcome.status is RunStatus.FAILED
    assert outcome.termination is TerminationReason.REPEATED_ACTION
    assert outcome.steps == 2


def test_timeout_terminates() -> None:
    clock = FakeClock()
    responses = [tool_response(call(call_id=f"c{i}", i=i)) for i in range(4)]
    outcomes = [allow_outcome() for _ in range(4)]
    runtime, _, _, _ = build(
        responses=responses,
        outcomes=outcomes,
        config=RuntimeConfig(timeout_s=150.0, max_steps=10, max_repeat_actions=10),
        clock=clock,
        on_call=lambda _: clock.advance(100.0),
    )
    outcome = runtime.start(agent="a", goal="g")
    assert outcome.status is RunStatus.FAILED
    assert outcome.termination is TerminationReason.TIMEOUT
    assert outcome.steps == 2


def test_llm_error_terminates_with_error() -> None:
    runtime, _, _, _ = build(responses=[LLMError("模型故障")])
    outcome = runtime.start(agent="a", goal="g")
    assert outcome.status is RunStatus.FAILED
    assert outcome.termination is TerminationReason.ERROR
    assert "模型故障" in (outcome.error or "")


def test_confirmation_suspends_run() -> None:
    runtime, store, _, _ = build(
        responses=[tool_response(call()), FINAL], outcomes=[confirm_outcome(), allow_outcome()]
    )
    outcome = runtime.start(agent="a", goal="g")
    assert outcome.status is RunStatus.WAITING_CONFIRM
    assert outcome.steps == 0
    checkpoint = store.latest_checkpoint(outcome.run_id)
    assert checkpoint is not None
    assert len(checkpoint.payload["pending_calls"]) == 1


def test_confirm_approved_continues_to_success() -> None:
    runtime, _, _, executor = build(
        responses=[tool_response(call()), FINAL], outcomes=[confirm_outcome(), allow_outcome()]
    )
    suspended = runtime.start(agent="a", goal="g")
    outcome = runtime.confirm(run_id=suspended.run_id, approved=True)
    assert outcome.status is RunStatus.SUCCEEDED
    assert executor.calls[-1]["preapproved"] is True


def test_confirm_denied_records_failed_step() -> None:
    runtime, store, _, _ = build(responses=[tool_response(call()), FINAL], outcomes=[confirm_outcome()])
    suspended = runtime.start(agent="a", goal="g")
    outcome = runtime.confirm(run_id=suspended.run_id, approved=False)
    assert outcome.status is RunStatus.SUCCEEDED
    steps = store.list_steps(outcome.run_id)
    assert len(steps) == 1
    assert steps[0].ok is False


def test_confirm_on_non_waiting_run_raises() -> None:
    runtime, _, _, _ = build(responses=[FINAL])
    outcome = runtime.start(agent="a", goal="g")
    with pytest.raises(ConfirmationError):
        runtime.confirm(run_id=outcome.run_id, approved=True)


def test_cancel_marks_pending_run_cancelled() -> None:
    runtime, store, _, _ = build(responses=[FINAL])
    record = store.create_run(agent="a", goal="g")
    outcome = runtime.cancel(run_id=record.run_id)
    assert outcome.status is RunStatus.CANCELLED
    assert store.get_run(record.run_id).status is RunStatus.CANCELLED


def test_cancel_on_terminal_run_raises() -> None:
    runtime, _, _, _ = build(responses=[FINAL])
    outcome = runtime.start(agent="a", goal="g")
    with pytest.raises(InvalidTransitionError):
        runtime.cancel(run_id=outcome.run_id)


def test_cancel_unknown_run_raises() -> None:
    runtime, _, _, _ = build(responses=[FINAL])
    with pytest.raises(RunNotFoundError):
        runtime.cancel(run_id="run_missing")


def test_resume_on_terminal_run_returns_without_calling_model() -> None:
    runtime, _, llm, _ = build(responses=[FINAL])
    outcome = runtime.start(agent="a", goal="g")
    calls_before = len(llm.calls)
    again = runtime.resume(run_id=outcome.run_id)
    assert again.status is RunStatus.SUCCEEDED
    assert len(llm.calls) == calls_before


def test_resume_unknown_run_raises() -> None:
    runtime, _, _, _ = build(responses=[FINAL])
    with pytest.raises(RunNotFoundError):
        runtime.resume(run_id="run_missing")


def test_start_reuses_existing_run_record() -> None:
    runtime, store, _, _ = build(responses=[FINAL])
    record = store.create_run(agent="a", goal="g")
    outcome = runtime.start(agent="a", goal="g", run_id=record.run_id)
    assert outcome.run_id == record.run_id


def test_start_writes_run_event() -> None:
    runtime, store, _, _ = build(responses=[FINAL])
    outcome = runtime.start(agent="a", goal="g")
    events = [e for e in store.list_events(run_id=outcome.run_id) if e.kind == "run"]
    assert any(e.payload.get("action") == "start" for e in events)


def test_context_includes_recalled_memory() -> None:
    store = InMemoryStateStore()
    memory = InMemoryMemory()
    memory.add(owner="a", layer=MemoryLayer.PERSISTENT, key="偏好", value="只看综述")
    llm = ScriptedLLM([FINAL])
    runtime = Runtime(
        store=store,
        memory=memory,
        llm=llm,
        registry=StubRegistry([]),
        executor=StubExecutor([]),
        clock=FakeClock(),
    )
    runtime.start(agent="a", goal="g")
    assert any("只看综述" in m.content for m in llm.calls[0])


def test_history_observations_use_user_role() -> None:
    runtime, _, llm, _ = build(responses=[tool_response(call()), FINAL], outcomes=[allow_outcome()])
    runtime.start(agent="a", goal="g")

    roles = [message.role for message in llm.calls[1]]
    assert "tool" not in roles
    assert roles.count("user") >= 2
    assert any("观察：" in message.content for message in llm.calls[1])
