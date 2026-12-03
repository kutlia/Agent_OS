"""工具注册与工具运行时（模块 C，负责人：成员 C）。

接口来源：docx/04-接口规范.md 第 3.5 节。
端口定义：agentos.core.ports.ToolRegistryPort、ToolExecutorPort。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import replace
from threading import Lock
from time import monotonic
from typing import Any

from agentos.core.errors import ToolNotFoundError
from agentos.core.models import (
    Event,
    PermissionDecision,
    RiskLevel,
    ToolCall,
    ToolOutcome,
    ToolResult,
    ToolSchema,
    ToolSpec,
    new_id,
)
from agentos.core.ports import PermissionPort, StateStorePort, ToolRegistryPort


def tool_spec_from_model(
    *,
    name: str,
    description: str,
    model: type[Any],
    handler: Callable[..., Any],
    risk: RiskLevel = RiskLevel.READ,
    timeout_s: float = 30.0,
    requires_confirmation: bool = False,
) -> ToolSpec:
    """由 pydantic 模型生成 ToolSpec，parameters 取 model_json_schema()。"""
    return ToolSpec(
        name=name,
        description=description,
        parameters=model.model_json_schema(),
        risk=risk,
        timeout_s=timeout_s,
        requires_confirmation=requires_confirmation,
        handler=handler,
        validator=model,
    )


class ToolRegistry:
    """内存工具注册表。

    实现要求：

    1. register 遇到同名工具抛出 ValueError。
    2. register 要求 spec.handler 非空，否则抛出 ValueError。
    3. get 查不到时抛出 ToolNotFoundError。
    4. names 按注册顺序返回；schemas 与 names 顺序一致。
    """

    def __init__(self) -> None:
        self._specs: dict[str, ToolSpec] = {}
        self._lock = Lock()

    def register(self, spec: ToolSpec) -> None:
        if not callable(spec.handler):
            raise ValueError(f"工具缺少可调用的处理器: {spec.name}")
        with self._lock:
            if spec.name in self._specs:
                raise ValueError(f"工具已注册: {spec.name}")
            self._specs[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        with self._lock:
            try:
                return self._specs[name]
            except KeyError as exc:
                raise ToolNotFoundError(f"工具不存在: {name}") from exc

    def names(self) -> list[str]:
        with self._lock:
            return list(self._specs)

    def schemas(self) -> list[ToolSchema]:
        with self._lock:
            return [spec.schema() for spec in self._specs.values()]


class ToolExecutor:
    """工具运行时：权限判定与执行在此唯一收口。

    实现要求：

    1. 处理顺序固定为：查注册表、参数校验、权限判定、执行、结果归一化、写事件日志。
    2. 参数校验规则：spec.validator 非空时用 pydantic 的 model_validate 校验；
       为空时按 spec.parameters 中的 required 列表检查键是否齐全。
       校验失败时不调用 handler，返回 ok=False，error 以 "validation:" 开头。
    3. 权限判定为 DENY 时不调用 handler，executed=False，result.ok=False，
       result.error 为 "permission_denied"。
    4. 权限判定为 CONFIRM，或判定为 ALLOW 但 spec.requires_confirmation 为真，
       且 preapproved 为假时，executed=False，result.error 为 "pending_confirmation"。
    5. handler 抛出异常时捕获，返回 ok=False，error 以 "execution:" 开头，不向上抛出。
    6. handler 返回非字符串时以 json.dumps 归一化后作为 payload；返回字符串时原样作为 payload。
    7. 每次调用写一条 kind="tool" 的事件，payload 至少包含 tool、decision、ok、duration_ms。
    8. 执行超过 spec.timeout_s 时返回 ok=False，error 以 "timeout:" 开头。
    9. 工具未注册时直接向上抛出 ToolNotFoundError，不写事件。
    """

    def __init__(
        self,
        *,
        registry: ToolRegistryPort,
        permission: PermissionPort,
        store: StateStorePort,
        max_workers: int = 4,
    ) -> None:
        self._registry = registry
        self._permission = permission
        self._store = store
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="agentos-tool")

    def execute(
        self,
        *,
        agent: str,
        run_id: str,
        call: ToolCall,
        preapproved: bool = False,
    ) -> ToolOutcome:
        started_at = monotonic()
        spec = self._registry.get(call.tool)
        outcome = self._dispatch(spec, agent=agent, arguments=call.arguments, preapproved=preapproved)
        duration_ms = int((monotonic() - started_at) * 1000)
        result = replace(outcome.result, duration_ms=duration_ms)
        self._store.append_event(
            Event(
                event_id=new_id("event"),
                kind="tool",
                run_id=run_id,
                payload={
                    "tool": call.tool,
                    "decision": outcome.decision.value,
                    "rule_id": outcome.rule_id,
                    "executed": outcome.executed,
                    "ok": result.ok,
                    "duration_ms": duration_ms,
                },
            )
        )
        return replace(outcome, result=result)

    def _dispatch(
        self,
        spec: ToolSpec,
        *,
        agent: str,
        arguments: Mapping[str, Any],
        preapproved: bool,
    ) -> ToolOutcome:
        try:
            validated = _validate_arguments(spec, arguments)
        except (TypeError, ValueError) as exc:
            return ToolOutcome(
                decision=PermissionDecision.DENY,
                executed=False,
                result=ToolResult(ok=False, error=f"validation: {exc}"),
            )

        verdict = self._permission.evaluate(agent=agent, tool=spec.name, arguments=validated)
        if verdict.decision is PermissionDecision.DENY:
            return ToolOutcome(
                decision=PermissionDecision.DENY,
                executed=False,
                result=ToolResult(ok=False, error="permission_denied"),
                rule_id=verdict.rule_id,
            )
        if not preapproved and (verdict.decision is PermissionDecision.CONFIRM or spec.requires_confirmation):
            return ToolOutcome(
                decision=PermissionDecision.CONFIRM,
                executed=False,
                result=ToolResult(ok=False, error="pending_confirmation"),
                rule_id=verdict.rule_id,
            )

        executed, result = self._run_handler(spec, validated)
        return ToolOutcome(
            decision=PermissionDecision.ALLOW,
            executed=executed,
            result=result,
            rule_id=verdict.rule_id,
        )

    def _run_handler(self, spec: ToolSpec, arguments: dict[str, Any]) -> tuple[bool, ToolResult]:
        if spec.handler is None:
            return False, ToolResult(ok=False, error="execution: 工具缺少处理器")

        future = self._pool.submit(spec.handler, **arguments)
        done, _ = wait((future,), timeout=spec.timeout_s)
        if not done:
            # 只取消排队中的任务。运行中的处理器结束前仍占用工作线程。
            cancelled = future.cancel()
            return not cancelled, ToolResult(ok=False, error=f"timeout: 工具超过 {spec.timeout_s:g} 秒")

        try:
            raw = future.result()
            payload = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
        except Exception as exc:
            return True, ToolResult(ok=False, error=f"execution: {exc}")
        return True, ToolResult(ok=True, payload=payload)


def _validate_arguments(spec: ToolSpec, arguments: Mapping[str, Any]) -> dict[str, Any]:
    if spec.validator is not None:
        return dict(spec.validator.model_validate(arguments).model_dump())

    missing = [name for name in spec.parameters.get("required", ()) if name not in arguments]
    if missing:
        raise ValueError(f"缺少必需参数: {', '.join(missing)}")
    return dict(arguments)
