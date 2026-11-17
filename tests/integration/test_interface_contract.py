"""接口冻结测试：实现类必须满足端口契约。

本文件在接口版本变更时同步更新；未升版本的签名变化会使测试失败。
"""

from __future__ import annotations

import inspect
from typing import Any

import pytest

from agentos.apps.server import create_app
from agentos.control.permission import PolicyPermissionEngine
from agentos.control.tools import ToolExecutor, ToolRegistry
from agentos.core.ports import (
    KernelPort,
    LLMPort,
    MemoryPort,
    MessageBusPort,
    PermissionPort,
    RuntimePort,
    SchedulerPort,
    StateStorePort,
    ToolExecutorPort,
    ToolRegistryPort,
)
from agentos.exec.kernel import AgentOS
from agentos.exec.llm import OpenAICompatibleClient
from agentos.exec.runtime import Runtime
from agentos.exec.scheduler import Scheduler
from agentos.state.bus import SharedMessageBus
from agentos.state.memory import LayeredMemory
from agentos.state.store import SQLiteStateStore


def protocol_members(protocol: Any) -> dict[str, Any]:
    return {
        name: member
        for name, member in vars(protocol).items()
        if callable(member) and not name.startswith("_")
    }


def implementation_parameters(target: Any, method: str) -> list[str]:
    function = getattr(target, method)
    signature = inspect.signature(function)
    return [name for name in signature.parameters if name != "self"]


PAIRS: list[tuple[Any, Any, str]] = [
    (SQLiteStateStore, StateStorePort, "成员 B"),
    (LayeredMemory, MemoryPort, "成员 B"),
    (SharedMessageBus, MessageBusPort, "成员 B"),
    (ToolRegistry, ToolRegistryPort, "成员 C"),
    (ToolExecutor, ToolExecutorPort, "成员 C"),
    (PolicyPermissionEngine, PermissionPort, "成员 C"),
    (OpenAICompatibleClient, LLMPort, "成员 A"),
    (Runtime, RuntimePort, "成员 A"),
    (Scheduler, SchedulerPort, "成员 A"),
    (AgentOS, KernelPort, "成员 A"),
]


@pytest.mark.parametrize(("implementation", "protocol", "owner"), PAIRS)
def test_implementation_provides_all_protocol_methods(implementation: Any, protocol: Any, owner: str) -> None:
    missing = [name for name in protocol_members(protocol) if not hasattr(implementation, name)]
    assert missing == [], f"{implementation.__name__} 缺少端口方法：{missing}"


@pytest.mark.parametrize(("implementation", "protocol", "owner"), PAIRS)
def test_implementation_parameter_names_match_protocol(
    implementation: Any, protocol: Any, owner: str
) -> None:
    mismatches: list[str] = []
    for name, member in protocol_members(protocol).items():
        expected = [p for p in inspect.signature(member).parameters if p != "self"]
        actual = implementation_parameters(implementation, name)
        if expected != actual:
            mismatches.append(f"{name}: 期望 {expected}，实际 {actual}")
    assert mismatches == [], f"{implementation.__name__} 签名不符：{mismatches}"


def test_server_factory_is_exposed() -> None:
    assert callable(create_app)
