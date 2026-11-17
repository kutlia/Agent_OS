"""端到端集成测试：调度队列与共享状态持久化。"""

from __future__ import annotations

from pathlib import Path

from agentos.control.permission import PolicyPermissionEngine
from agentos.core.config import KernelConfig
from agentos.core.models import (
    LLMResponse,
    MessageKind,
    PermissionDecision,
    PermissionPolicy,
    RolePolicy,
    RunStatus,
)
from agentos.exec.kernel import AgentOS
from agentos.state.bus import SharedMessageBus
from tests.fakes import ScriptedLLM


def build(tmp_path: Path, responses: list[LLMResponse | Exception]) -> AgentOS:
    policy = PermissionPolicy(
        roles={"search_agent": RolePolicy(role="search_agent", default=PermissionDecision.ALLOW)}
    )
    config = KernelConfig(db_path=str(tmp_path / "kernel.db"))
    return AgentOS(
        llm=ScriptedLLM(responses),
        config=config,
        permission=PolicyPermissionEngine(policy),
    )


def test_scheduler_dispatches_submitted_runs_in_priority_order(tmp_path: Path) -> None:
    kernel = build(tmp_path, [LLMResponse(final="低"), LLMResponse(final="高")])
    try:
        low = kernel.submit(agent="search_agent", goal="低优先级", priority=0)
        high = kernel.submit(agent="search_agent", goal="高优先级", priority=2)
        outcomes = kernel.tick()
        assert [o.run_id for o in outcomes] == [high, low]
        assert kernel.store.get_run(high).status is RunStatus.SUCCEEDED
        assert kernel.store.get_run(low).status is RunStatus.SUCCEEDED
    finally:
        kernel.close()


def test_resume_after_scheduler_run_returns_terminal_outcome(tmp_path: Path) -> None:
    kernel = build(tmp_path, [LLMResponse(final="完成")])
    try:
        run_id = kernel.submit(agent="search_agent", goal="任务")
        kernel.tick()
        again = kernel.resume(run_id=run_id)
        assert again.status is RunStatus.SUCCEEDED
    finally:
        kernel.close()


def test_shared_state_survives_reopen(tmp_path: Path) -> None:
    path = str(tmp_path / "bus.db")
    first = SharedMessageBus(path)
    first.set_shared(scope="task-1", key="selected", value=["P-001", "P-002"])
    first.publish(
        sender="filter_agent",
        receiver="read_agent",
        kind=MessageKind.NOTICE,
        payload={"selected": 2},
    )
    first.close()

    second = SharedMessageBus(path)
    assert second.get_shared(scope="task-1", key="selected") == ["P-001", "P-002"]
    messages = second.fetch(receiver="read_agent")
    assert messages[0].payload == {"selected": 2}
    second.close()
