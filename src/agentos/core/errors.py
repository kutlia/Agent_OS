"""冻结异常契约：全部模块抛出的异常基类与固定错误码。

本文件属于冻结接口层（见 docx/04-接口规范.md），三个模块均不得修改。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class AgentOSError(Exception):
    """全部自定义异常的基类。code 为稳定的错误码，供测试与日志匹配。"""

    code: str = "agentos_error"

    def __init__(self, message: str, *, detail: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail: dict[str, Any] = dict(detail or {})


class ConfigError(AgentOSError):
    """配置或策略文件缺失、格式错误、取值非法。"""

    code = "config_error"


class RunNotFoundError(AgentOSError):
    """指定的 run_id 不存在。"""

    code = "run_not_found"


class InvalidTransitionError(AgentOSError):
    """run 状态迁移非法，例如对已终止的 run 再次启动。"""

    code = "invalid_transition"


class ToolNotFoundError(AgentOSError):
    """工具未注册。"""

    code = "tool_not_found"


class ToolValidationError(AgentOSError):
    """工具参数校验失败。"""

    code = "tool_validation_error"


class ToolExecutionError(AgentOSError):
    """工具处理器执行抛出异常。"""

    code = "tool_execution_error"


class PermissionDeniedError(AgentOSError):
    """权限判定为拒绝。"""

    code = "permission_denied"


class ConfirmationError(AgentOSError):
    """确认流程异常，例如对非等待确认状态调用确认接口。"""

    code = "confirmation_error"


class CheckpointError(AgentOSError):
    """检查点缺失、损坏或与 run 不匹配。"""

    code = "checkpoint_error"


class LLMError(AgentOSError):
    """模型调用失败，包含超时、协议错误与返回格式非法。"""

    code = "llm_error"


class SchedulerError(AgentOSError):
    """调度器配置或运行异常。"""

    code = "scheduler_error"
