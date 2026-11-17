"""工具注册与工具运行时（模块 C，负责人：成员 C）。

接口来源：docx/04-接口规范.md 第 5.1 节。
端口定义：agentos.core.ports.ToolRegistryPort、ToolExecutorPort。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agentos.core.models import (
    RiskLevel,
    ToolCall,
    ToolOutcome,
    ToolSchema,
    ToolSpec,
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
    raise NotImplementedError("tool_spec_from_model")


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

    def register(self, spec: ToolSpec) -> None:
        raise NotImplementedError("ToolRegistry.register")

    def get(self, name: str) -> ToolSpec:
        raise NotImplementedError("ToolRegistry.get")

    def names(self) -> list[str]:
        raise NotImplementedError("ToolRegistry.names")

    def schemas(self) -> list[ToolSchema]:
        raise NotImplementedError("ToolRegistry.schemas")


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
        self._max_workers = max_workers

    def execute(
        self,
        *,
        agent: str,
        run_id: str,
        call: ToolCall,
        preapproved: bool = False,
    ) -> ToolOutcome:
        raise NotImplementedError("ToolExecutor.execute")
