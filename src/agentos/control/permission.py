"""权限控制（模块 C，负责人：成员 C）。

接口来源：docx/04-接口规范.md 第 5.2 节。端口定义：agentos.core.ports.PermissionPort。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from agentos.core.models import PermissionPolicy, PermissionVerdict


def load_policy(path: str | Path) -> PermissionPolicy:
    """从 YAML 加载权限策略。

    文件格式见 configs/permission.yaml。异常统一抛出 ConfigError：
    文件不存在、YAML 语法错误、角色缺少 default、decision 取值非法、存在未知字段。
    """
    raise NotImplementedError("load_policy")


class PolicyPermissionEngine:
    """三条规则匹配的权限引擎。

    实现要求：

    1. 把 evaluate 的 agent 参数视为角色名，按角色取出 RolePolicy；
       角色不存在时直接返回 DENY。
    2. 规则匹配条件：工具名相同，且规则的 path 为空，或工具参数中的 path
       满足 fnmatch.fnmatchcase(参数值, 规则通配)。
    3. 按规则声明顺序取第一条命中的规则；无命中时使用 RolePolicy.default。
    4. 返回的 PermissionVerdict.rule_id 记录命中规则的 rule_id，无命中时为空。
    5. 不修改传入参数，不产生副作用；arguments 缺少 path 参数时带 path 的规则不命中。
    """

    def __init__(self, policy: PermissionPolicy) -> None:
        self._policy = policy

    def evaluate(self, *, agent: str, tool: str, arguments: Mapping[str, Any]) -> PermissionVerdict:
        raise NotImplementedError("PolicyPermissionEngine.evaluate")
