"""端到端集成测试：内核装配后的完整 run。"""

from __future__ import annotations

from pathlib import Path

from agentos.control.permission import PolicyPermissionEngine
from agentos.core.config import KernelConfig
from agentos.core.models import (
    LLMResponse,
    PermissionDecision,
    PermissionPolicy,
    RolePolicy,
    RunStatus,
    TerminationReason,
    ToolCall,
    ToolSpec,
)
from agentos.exec.kernel import AgentOS
from tests.fakes import ScriptedLLM

ECHO = ToolSpec(name="echo", description="回显", handler=lambda **_: "ok")


def build_kernel(tmp_path: Path, responses: list[LLMResponse | Exception]) -> AgentOS:
    policy = PermissionPolicy(
        roles={"search_agent": RolePolicy(role="search_agent", default=PermissionDecision.ALLOW)}
    )
    config = KernelConfig(db_path=str(tmp_path / "kernel.db"))
    return AgentOS(
        llm=ScriptedLLM(responses),
        config=config,
        permission=PolicyPermissionEngine(policy),
    )


def test_run_records_step_and_events(tmp_path: Path) -> None:
    kernel = build_kernel(
        tmp_path,
        [
            LLMResponse(tool_calls=(ToolCall(call_id="c1", tool="echo", arguments={}),)),
            LLMResponse(final="完成"),
        ],
    )
    kernel.registry.register(ECHO)
    try:
        outcome = kernel.run(agent="search_agent", goal="生成简报")
        assert outcome.status is RunStatus.SUCCEEDED
        assert outcome.steps == 1
        assert outcome.result == "完成"
        steps = kernel.store.list_steps(outcome.run_id)
        assert [s.action for s in steps] == ["echo"]
        events = kernel.store.list_events(run_id=outcome.run_id)
        assert any(event.kind == "tool" for event in events)
        assert any(event.kind == "run" for event in events)
    finally:
        kernel.close()


def test_submit_and_tick_executes_queued_run(tmp_path: Path) -> None:
    kernel = build_kernel(tmp_path, [LLMResponse(final="完成")])
    try:
        run_id = kernel.submit(agent="search_agent", goal="生成简报")
        assert kernel.store.get_run(run_id).status is RunStatus.PENDING
        outcomes = kernel.tick()
        assert [o.run_id for o in outcomes] == [run_id]
        assert outcomes[0].status is RunStatus.SUCCEEDED
        assert kernel.store.get_run(run_id).status is RunStatus.SUCCEEDED
    finally:
        kernel.close()


def test_run_with_unknown_tool_fails_gracefully(tmp_path: Path) -> None:
    kernel = build_kernel(
        tmp_path,
        [LLMResponse(tool_calls=(ToolCall(call_id="c1", tool="absent", arguments={}),))],
    )
    try:
        outcome = kernel.run(agent="search_agent", goal="生成简报")
        assert outcome.status is RunStatus.FAILED
        assert outcome.termination is TerminationReason.ERROR
    finally:
        kernel.close()


def test_close_is_idempotent(tmp_path: Path) -> None:
    kernel = build_kernel(tmp_path, [LLMResponse(final="完成")])
    kernel.run(agent="search_agent", goal="生成简报")
    kernel.close()
    kernel.close()


def test_close_releases_memory_component(tmp_path: Path) -> None:
    from tests.fakes import InMemoryMemory

    closed: list[bool] = []

    class TrackingMemory(InMemoryMemory):
        def close(self) -> None:
            closed.append(True)

    policy = PermissionPolicy(
        roles={"search_agent": RolePolicy(role="search_agent", default=PermissionDecision.ALLOW)}
    )
    kernel = AgentOS(
        llm=ScriptedLLM([LLMResponse(final="完成")]),
        config=KernelConfig(db_path=str(tmp_path / "kernel.db")),
        permission=PolicyPermissionEngine(policy),
        memory=TrackingMemory(),
    )
    kernel.close()
    assert closed == [True]
