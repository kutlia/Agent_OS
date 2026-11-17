"""契约层数据结构测试。"""

from __future__ import annotations

from datetime import UTC

import pytest

from agentos.core.models import (
    TERMINAL_STATUSES,
    LLMResponse,
    PermissionDecision,
    PermissionRule,
    RunStatus,
    TokenUsage,
    ToolCall,
    ToolOutcome,
    ToolResult,
    ToolSpec,
    Trigger,
    TriggerKind,
    new_id,
    utc_now,
)


def test_utc_now_is_timezone_aware() -> None:
    assert utc_now().tzinfo is UTC


def test_new_id_has_prefix_and_is_unique() -> None:
    first, second = new_id("run"), new_id("run")
    assert first.startswith("run_")
    assert first != second


def test_terminal_statuses_contain_exactly_three_states() -> None:
    assert {
        RunStatus.SUCCEEDED,
        RunStatus.FAILED,
        RunStatus.CANCELLED,
    } == TERMINAL_STATUSES


def test_token_usage_total_tokens() -> None:
    assert TokenUsage(prompt_tokens=3, completion_tokens=4).total_tokens == 7


def test_llm_response_rejects_calls_and_final_together() -> None:
    with pytest.raises(ValueError):
        LLMResponse(tool_calls=(ToolCall(call_id="c1", tool="search"),), final="done")


def test_llm_response_accepts_final_only() -> None:
    response = LLMResponse(final="done")
    assert response.tool_calls == ()
    assert response.final == "done"


def test_tool_spec_schema_mirrors_fields() -> None:
    spec = ToolSpec(name="search", description="检索", parameters={"type": "object"})
    schema = spec.schema()
    assert schema.name == "search"
    assert schema.description == "检索"
    assert schema.parameters == {"type": "object"}


def test_permission_rule_generates_rule_id() -> None:
    rule = PermissionRule(tool="search_papers", decision=PermissionDecision.ALLOW)
    assert rule.rule_id == "rule_search_papers_allow"


def test_permission_rule_keeps_explicit_rule_id() -> None:
    rule = PermissionRule(tool="search_papers", decision=PermissionDecision.DENY, rule_id="r1")
    assert rule.rule_id == "r1"


def test_tool_outcome_confirm_without_execution_is_pending() -> None:
    outcome = ToolOutcome(
        decision=PermissionDecision.CONFIRM,
        executed=False,
        result=ToolResult(ok=False, error="pending_confirmation"),
    )
    assert outcome.needs_confirmation is True


def test_tool_outcome_confirm_with_execution_is_not_pending() -> None:
    outcome = ToolOutcome(
        decision=PermissionDecision.CONFIRM,
        executed=True,
        result=ToolResult(ok=True),
    )
    assert outcome.needs_confirmation is False


@pytest.mark.parametrize(
    "kind",
    [TriggerKind.TIMER, TriggerKind.EVENT, TriggerKind.DEPENDENCY],
)
def test_trigger_requires_kind_specific_field(kind: TriggerKind) -> None:
    with pytest.raises(ValueError):
        Trigger(trigger_id="t1", kind=kind, agent="a", goal="g")


def test_trigger_rejects_non_positive_interval() -> None:
    with pytest.raises(ValueError):
        Trigger(trigger_id="t1", kind=TriggerKind.TIMER, agent="a", goal="g", interval_s=0)


def test_trigger_accepts_valid_timer() -> None:
    trigger = Trigger(trigger_id="t1", kind=TriggerKind.TIMER, agent="a", goal="g", interval_s=60.0)
    assert trigger.interval_s == 60.0
    assert trigger.enabled is True
