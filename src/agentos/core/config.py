"""冻结配置契约：默认值、取值范围校验与 YAML 加载。

本文件属于冻结接口层（见 docx/04-接口规范.md），三个模块均不得修改。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from agentos.core.errors import ConfigError


@dataclass(frozen=True)
class RuntimeConfig:
    """执行管理参数。"""

    max_steps: int = 20
    timeout_s: float = 300.0
    max_repeat_actions: int = 3
    context_token_budget: int = 6000
    temperature: float = 0.2
    max_tokens: int | None = None
    confirm_timeout_s: float = 300.0

    def __post_init__(self) -> None:
        if self.max_steps <= 0:
            raise ConfigError("runtime.max_steps 必须为正整数")
        if self.timeout_s <= 0:
            raise ConfigError("runtime.timeout_s 必须为正数")
        if self.max_repeat_actions <= 0:
            raise ConfigError("runtime.max_repeat_actions 必须为正整数")
        if self.context_token_budget <= 0:
            raise ConfigError("runtime.context_token_budget 必须为正整数")
        if not 0.0 <= self.temperature <= 2.0:
            raise ConfigError("runtime.temperature 必须在 0 到 2 之间")
        if self.max_tokens is not None and self.max_tokens <= 0:
            raise ConfigError("runtime.max_tokens 必须为正整数")
        if self.confirm_timeout_s <= 0:
            raise ConfigError("runtime.confirm_timeout_s 必须为正数")


@dataclass(frozen=True)
class SchedulerConfig:
    """任务调度参数。"""

    max_concurrent_runs: int = 4
    max_llm_concurrency: int = 4
    max_tool_concurrency: int = 4
    retry_limit: int = 2
    retry_backoff_s: tuple[float, ...] = (2.0, 8.0)
    starvation_ticks: int = 3

    def __post_init__(self) -> None:
        for name in ("max_concurrent_runs", "max_llm_concurrency", "max_tool_concurrency"):
            if getattr(self, name) <= 0:
                raise ConfigError(f"scheduler.{name} 必须为正整数")
        if self.retry_limit < 0:
            raise ConfigError("scheduler.retry_limit 不能为负")
        if len(self.retry_backoff_s) < self.retry_limit:
            raise ConfigError("scheduler.retry_backoff_s 长度不足 retry_limit")
        if self.starvation_ticks <= 0:
            raise ConfigError("scheduler.starvation_ticks 必须为正整数")


@dataclass(frozen=True)
class KernelConfig:
    """内核整体配置。"""

    runtime: RuntimeConfig = field(default_factory=RuntimeConfig)
    scheduler: SchedulerConfig = field(default_factory=SchedulerConfig)
    db_path: str = ":memory:"
    policy_path: str | None = None
    data_dir: str = "data"


def default_config() -> KernelConfig:
    """返回全部使用默认值的配置。"""
    return KernelConfig()


def _reject_unknown(section: str, data: Mapping[str, Any], allowed: set[str]) -> None:
    unknown = set(data) - allowed
    if unknown:
        raise ConfigError(f"{section} 包含未知配置项: {sorted(unknown)}")


def _build_runtime(data: Mapping[str, Any]) -> RuntimeConfig:
    allowed = {
        "max_steps",
        "timeout_s",
        "max_repeat_actions",
        "context_token_budget",
        "temperature",
        "max_tokens",
        "confirm_timeout_s",
    }
    _reject_unknown("runtime", data, allowed)
    return RuntimeConfig(**data)


def _build_scheduler(data: Mapping[str, Any]) -> SchedulerConfig:
    allowed = {
        "max_concurrent_runs",
        "max_llm_concurrency",
        "max_tool_concurrency",
        "retry_limit",
        "retry_backoff_s",
        "starvation_ticks",
    }
    _reject_unknown("scheduler", data, allowed)
    raw = dict(data)
    if "retry_backoff_s" in raw:
        raw["retry_backoff_s"] = tuple(float(x) for x in raw["retry_backoff_s"])
    return SchedulerConfig(**raw)


def load_config(path: str | Path | None = None) -> KernelConfig:
    """从 YAML 加载配置。路径为空时返回默认配置。

    异常：文件不存在、YAML 语法错误、顶层不是映射、存在未知键、取值越界，
    统一抛出 ConfigError。
    """
    if path is None:
        return default_config()

    file = Path(path)
    if not file.is_file():
        raise ConfigError(f"配置文件不存在: {file}")
    try:
        loaded = yaml.safe_load(file.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"配置文件 YAML 解析失败: {exc}") from exc

    if loaded is None:
        return default_config()
    if not isinstance(loaded, Mapping):
        raise ConfigError("配置文件顶层必须是映射")

    data: Mapping[str, Any] = loaded
    _reject_unknown("顶层", data, {"runtime", "scheduler", "db_path", "policy_path", "data_dir"})
    kwargs: dict[str, Any] = {}
    if "runtime" in data:
        if not isinstance(data["runtime"], Mapping):
            raise ConfigError("runtime 必须是映射")
        kwargs["runtime"] = _build_runtime(data["runtime"])
    if "scheduler" in data:
        if not isinstance(data["scheduler"], Mapping):
            raise ConfigError("scheduler 必须是映射")
        kwargs["scheduler"] = _build_scheduler(data["scheduler"])
    for key in ("db_path", "policy_path", "data_dir"):
        if key in data:
            kwargs[key] = data[key]
    return KernelConfig(**kwargs)
