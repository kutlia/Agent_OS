"""端到端集成测试：权限三态与确认流程。"""

from __future__ import annotations

from pathlib import Path

from agentos.control.permission import PolicyPermissionEngine
from agentos.core.config import KernelConfig
from agentos.core.models import (
    LLMResponse,
    PermissionDecision,
    PermissionPolicy,
    PermissionRule,
    RiskLevel,
    RolePolicy,
    RunStatus,
    ToolCall,
    ToolSpec,
)
from agentos.exec.kernel import AgentOS
from tests.fakes import ScriptedLLM

SEND_EMAIL = ToolSpec(name="send_email", description="发送邮件", handler=lambda **_: "sent")
SAVE_DIGEST = ToolSpec(
    name="save_digest",
    description="落盘",
    handler=lambda **_: 12,
    risk=RiskLevel.WRITE,
)

POLICY = PermissionPolicy(
    roles={
        "write_agent": RolePolicy(
            role="write_agent",
            default=PermissionDecision.DENY,
            rules=(
                PermissionRule(tool="send_email", decision=PermissionDecision.CONFIRM),
                PermissionRule(tool="save_digest", decision=PermissionDecision.ALLOW),
            ),
        )
    }
)


def build(tmp_path: Path, responses: list[LLMResponse | Exception]) -> AgentOS:
    config = KernelConfig(db_path=str(tmp_path / "kernel.db"))
    return AgentOS(
        llm=ScriptedLLM(responses),
        config=config,
        permission=PolicyPermissionEngine(POLICY),
    )


def call(tool: str) -> LLMResponse:
    return LLMResponse(tool_calls=(ToolCall(call_id=f"c_{tool}", tool=tool, arguments={}),))


def test_confirm_required_tool_suspends_then_succeeds(tmp_path: Path) -> None:
    kernel = build(tmp_path, [call("send_email"), LLMResponse(final="完成")])
    kernel.registry.register(SEND_EMAIL)
    try:
        suspended = kernel.run(agent="write_agent", goal="发送简报")
        assert suspended.status is RunStatus.WAITING_CONFIRM
        final = kernel.confirm(run_id=suspended.run_id, approved=True)
        assert final.status is RunStatus.SUCCEEDED
    finally:
        kernel.close()


def test_denied_confirmation_records_failed_step(tmp_path: Path) -> None:
    kernel = build(tmp_path, [call("send_email"), LLMResponse(final="完成")])
    kernel.registry.register(SEND_EMAIL)
    try:
        suspended = kernel.run(agent="write_agent", goal="发送简报")
        final = kernel.confirm(run_id=suspended.run_id, approved=False)
        assert final.status is RunStatus.SUCCEEDED
        steps = kernel.store.list_steps(final.run_id)
        assert steps[0].ok is False
    finally:
        kernel.close()


def test_policy_denied_tool_is_not_executed(tmp_path: Path) -> None:
    kernel = build(tmp_path, [call("delete_data"), LLMResponse(final="完成")])
    kernel.registry.register(ToolSpec(name="delete_data", description="删除", handler=lambda **_: "deleted"))
    try:
        outcome = kernel.run(agent="write_agent", goal="删除")
        assert outcome.status is RunStatus.SUCCEEDED
        steps = kernel.store.list_steps(outcome.run_id)
        assert steps[0].ok is False
        assert "permission_denied" in steps[0].observation
    finally:
        kernel.close()


def test_allowed_tool_executes_without_confirmation(tmp_path: Path) -> None:
    kernel = build(tmp_path, [call("save_digest"), LLMResponse(final="完成")])
    kernel.registry.register(SAVE_DIGEST)
    try:
        outcome = kernel.run(agent="write_agent", goal="落盘")
        assert outcome.status is RunStatus.SUCCEEDED
        assert kernel.store.list_steps(outcome.run_id)[0].ok is True
    finally:
        kernel.close()
