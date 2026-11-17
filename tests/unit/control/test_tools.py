"""工具注册与工具运行时单体测试（模块 C）。"""

from __future__ import annotations

import time
from typing import Any

import pytest
from pydantic import BaseModel

from agentos.control.tools import ToolExecutor, ToolRegistry, tool_spec_from_model
from agentos.core.errors import ToolNotFoundError
from agentos.core.models import (
    PermissionDecision,
    RiskLevel,
    ToolCall,
    ToolSpec,
)
from tests.fakes import FixedPermission, InMemoryStateStore, StubRegistry


class SearchArgs(BaseModel):
    date: str
    topic: str = ""


def make_spec(
    *,
    name: str = "echo",
    handler: Any = None,
    risk: RiskLevel = RiskLevel.READ,
    timeout_s: float = 5.0,
    requires_confirmation: bool = False,
    validator: type[BaseModel] | None = None,
    parameters: dict[str, Any] | None = None,
) -> ToolSpec:
    return ToolSpec(
        name=name,
        description="测试工具",
        parameters=parameters if parameters is not None else {"type": "object"},
        risk=risk,
        timeout_s=timeout_s,
        requires_confirmation=requires_confirmation,
        handler=handler if handler is not None else (lambda **kwargs: "ok"),
        validator=validator,
    )


# --------------------------------------------------------------------------
# ToolRegistry
# --------------------------------------------------------------------------
def test_registry_register_then_get() -> None:
    registry = ToolRegistry()
    spec = make_spec()
    registry.register(spec)
    assert registry.get("echo") is spec


def test_registry_rejects_duplicate_name() -> None:
    registry = ToolRegistry()
    registry.register(make_spec())
    with pytest.raises(ValueError):
        registry.register(make_spec())


def test_registry_rejects_spec_without_handler() -> None:
    registry = ToolRegistry()
    spec = ToolSpec(name="noop", description="无处理器")
    with pytest.raises(ValueError):
        registry.register(spec)


def test_registry_get_missing_raises() -> None:
    registry = ToolRegistry()
    with pytest.raises(ToolNotFoundError):
        registry.get("absent")


def test_registry_names_and_schemas_keep_registration_order() -> None:
    registry = ToolRegistry()
    registry.register(make_spec(name="first"))
    registry.register(make_spec(name="second"))
    assert registry.names() == ["first", "second"]
    assert [s.name for s in registry.schemas()] == ["first", "second"]


def test_tool_spec_from_model_exports_json_schema() -> None:
    spec = tool_spec_from_model(
        name="search",
        description="检索",
        model=SearchArgs,
        handler=lambda **kwargs: "ok",
        risk=RiskLevel.WRITE,
        timeout_s=7.0,
    )
    assert spec.validator is SearchArgs
    assert spec.risk is RiskLevel.WRITE
    assert spec.timeout_s == 7.0
    assert "date" in spec.parameters["properties"]
    assert spec.parameters["required"] == ["date"]


# --------------------------------------------------------------------------
# ToolExecutor
# --------------------------------------------------------------------------
def build_executor(
    spec: ToolSpec,
    *,
    decision: PermissionDecision = PermissionDecision.ALLOW,
) -> tuple[ToolExecutor, InMemoryStateStore, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    def handler(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return "ok"

    wrapped = ToolSpec(
        name=spec.name,
        description=spec.description,
        parameters=spec.parameters,
        risk=spec.risk,
        timeout_s=spec.timeout_s,
        requires_confirmation=spec.requires_confirmation,
        handler=handler,
        validator=spec.validator,
    )
    store = InMemoryStateStore()
    executor = ToolExecutor(
        registry=StubRegistry([wrapped]),
        permission=FixedPermission(decision),
        store=store,
    )
    return executor, store, calls


def call(name: str = "echo", **arguments: Any) -> ToolCall:
    return ToolCall(call_id="call_1", tool=name, arguments=arguments)


def test_execute_allow_runs_handler_and_returns_payload() -> None:
    executor, _, calls = build_executor(make_spec())
    outcome = executor.execute(agent="a", run_id="r1", call=call())
    assert outcome.decision is PermissionDecision.ALLOW
    assert outcome.executed is True
    assert outcome.result.ok is True
    assert outcome.result.payload == "ok"
    assert len(calls) == 1


def test_execute_normalizes_non_string_payload() -> None:
    spec = make_spec(handler=lambda **kwargs: {"count": 2})
    executor = ToolExecutor(
        registry=StubRegistry([spec]),
        permission=FixedPermission(),
        store=InMemoryStateStore(),
    )
    outcome = executor.execute(agent="a", run_id="r1", call=call())
    assert outcome.result.payload == '{"count": 2}'


def test_execute_validation_error_skips_handler() -> None:
    spec = make_spec(validator=SearchArgs)
    executor, _, calls = build_executor(spec)
    outcome = executor.execute(agent="a", run_id="r1", call=call())
    assert outcome.executed is False
    assert outcome.result.ok is False
    assert (outcome.result.error or "").startswith("validation:")
    assert calls == []


def test_execute_required_field_check_without_validator() -> None:
    spec = make_spec(parameters={"type": "object", "required": ["date"]})
    executor, _, calls = build_executor(spec)
    outcome = executor.execute(agent="a", run_id="r1", call=call())
    assert outcome.result.ok is False
    assert (outcome.result.error or "").startswith("validation:")
    assert calls == []


def test_execute_deny_does_not_run_handler() -> None:
    executor, _, calls = build_executor(make_spec(), decision=PermissionDecision.DENY)
    outcome = executor.execute(agent="a", run_id="r1", call=call())
    assert outcome.decision is PermissionDecision.DENY
    assert outcome.executed is False
    assert outcome.result.error == "permission_denied"
    assert calls == []


def test_execute_confirm_without_preapproval_defers() -> None:
    spec = make_spec(requires_confirmation=True)
    executor, _, calls = build_executor(spec, decision=PermissionDecision.CONFIRM)
    outcome = executor.execute(agent="a", run_id="r1", call=call())
    assert outcome.needs_confirmation is True
    assert outcome.result.error == "pending_confirmation"
    assert calls == []


def test_execute_confirm_with_preapproval_runs() -> None:
    spec = make_spec(requires_confirmation=True)
    executor, _, calls = build_executor(spec, decision=PermissionDecision.CONFIRM)
    outcome = executor.execute(agent="a", run_id="r1", call=call(), preapproved=True)
    assert outcome.executed is True
    assert outcome.result.ok is True
    assert len(calls) == 1


def test_execute_wraps_handler_exception() -> None:
    def boom(**kwargs: Any) -> Any:
        raise RuntimeError("炸了")

    spec = make_spec(handler=boom)
    executor = ToolExecutor(
        registry=StubRegistry([spec]),
        permission=FixedPermission(),
        store=InMemoryStateStore(),
    )
    outcome = executor.execute(agent="a", run_id="r1", call=call())
    assert outcome.result.ok is False
    assert (outcome.result.error or "").startswith("execution:")
    assert "炸了" in (outcome.result.error or "")


def test_execute_reports_timeout() -> None:
    def slow(**kwargs: Any) -> Any:
        time.sleep(0.2)
        return "late"

    spec = make_spec(handler=slow, timeout_s=0.02)
    executor = ToolExecutor(
        registry=StubRegistry([spec]),
        permission=FixedPermission(),
        store=InMemoryStateStore(),
    )
    outcome = executor.execute(agent="a", run_id="r1", call=call())
    assert outcome.result.ok is False
    assert (outcome.result.error or "").startswith("timeout:")


def test_execute_writes_tool_event() -> None:
    executor, store, _ = build_executor(make_spec())
    executor.execute(agent="a", run_id="r1", call=call())
    events = store.list_events(kind="tool")
    assert len(events) == 1
    payload = dict(events[0].payload)
    assert payload["tool"] == "echo"
    assert payload["decision"] == PermissionDecision.ALLOW.value
    assert payload["ok"] is True
    assert "duration_ms" in payload


def test_execute_unknown_tool_raises() -> None:
    executor = ToolExecutor(
        registry=StubRegistry([]),
        permission=FixedPermission(),
        store=InMemoryStateStore(),
    )
    with pytest.raises(ToolNotFoundError):
        executor.execute(agent="a", run_id="r1", call=call("absent"))
