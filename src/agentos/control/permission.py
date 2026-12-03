"""权限控制（模块 C，负责人：成员 C）。

接口来源：docx/04-接口规范.md 第 3.6 节。端口定义：agentos.core.ports.PermissionPort。
"""

from __future__ import annotations

from collections.abc import Mapping
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import yaml

from agentos.core.errors import ConfigError
from agentos.core.models import (
    PermissionDecision,
    PermissionPolicy,
    PermissionRule,
    PermissionVerdict,
    RolePolicy,
)


def load_policy(path: str | Path) -> PermissionPolicy:
    """从 YAML 加载权限策略。

    文件格式见 configs/permission.yaml。异常统一抛出 ConfigError：
    文件不存在、YAML 语法错误、角色缺少 default、decision 取值非法、存在未知字段。
    """
    file = Path(path)
    try:
        raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigError(f"无法读取权限策略 {file}: {exc}") from exc

    data = _fields(raw, "权限策略", {"roles"})
    raw_roles = data.get("roles")
    if not isinstance(raw_roles, Mapping):
        raise ConfigError("权限策略的 roles 必须是映射")

    roles: dict[str, RolePolicy] = {}
    for name, raw_role in raw_roles.items():
        if not isinstance(name, str) or not name.strip():
            raise ConfigError("权限策略的角色名必须是非空字符串")
        section = f"roles.{name}"
        role = _fields(raw_role, section, {"default", "rules"})
        default = _decision(role.get("default"), f"{section}.default")
        raw_rules = role.get("rules", [])
        if not isinstance(raw_rules, list):
            raise ConfigError(f"{section}.rules 必须是列表")
        rules = tuple(_parse_rule(rule, f"{section}.rules[{index}]") for index, rule in enumerate(raw_rules))
        roles[name] = RolePolicy(role=name, default=default, rules=rules)
    return PermissionPolicy(roles=roles)


def _fields(value: object, section: str, allowed: set[str]) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ConfigError(f"{section} 必须是映射")
    unknown = value.keys() - allowed
    if unknown:
        raise ConfigError(f"{section} 包含未知配置项: {sorted(map(str, unknown))}")
    return value


def _decision(value: object, field: str) -> PermissionDecision:
    message = f"{field} 必须是 allow、confirm 或 deny"
    if not isinstance(value, str):
        raise ConfigError(message)
    try:
        return PermissionDecision(value)
    except ValueError as exc:
        raise ConfigError(message) from exc


def _parse_rule(value: object, section: str) -> PermissionRule:
    rule = _fields(value, section, {"tool", "decision", "path", "rule_id"})
    tool = rule.get("tool")
    if not isinstance(tool, str) or not tool.strip():
        raise ConfigError(f"{section}.tool 必须是非空字符串")
    path = rule.get("path")
    if path is not None and not isinstance(path, str):
        raise ConfigError(f"{section}.path 必须是字符串")
    rule_id = rule.get("rule_id", "")
    if not isinstance(rule_id, str):
        raise ConfigError(f"{section}.rule_id 必须是字符串")
    return PermissionRule(
        tool=tool, decision=_decision(rule.get("decision"), f"{section}.decision"), path=path, rule_id=rule_id
    )


class PolicyPermissionEngine:
    """按声明顺序匹配角色策略的权限引擎。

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
        role = self._policy.roles.get(agent)
        if role is None:
            return PermissionVerdict(decision=PermissionDecision.DENY)

        path = arguments.get("path")
        for rule in role.rules:
            if rule.tool == tool and (
                not rule.path or (isinstance(path, str) and fnmatchcase(path, rule.path))
            ):
                return PermissionVerdict(decision=rule.decision, rule_id=rule.rule_id)
        return PermissionVerdict(decision=role.default)
