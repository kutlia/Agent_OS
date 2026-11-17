"""只读状态面板（模块 C，负责人：成员 C，可选依赖 [server]）。

接口来源：docx/04-接口规范.md 第 6.1 节。
"""

from __future__ import annotations

from typing import Any

from agentos.core.ports import KernelPort


def create_app(kernel: KernelPort) -> Any:
    """构造 FastAPI 应用。

    实现要求：

    1. 返回 FastAPI 实例，路由前缀为空。
    2. GET /health 返回 {"status": "ok", "version": "1.0.0"}。
    3. GET /runs 返回该内核 store 中全部 run 的摘要，字段为 run_id、agent、status。
       内核未暴露 store 时返回空列表。
    4. POST /runs 接收 JSON 体 {"agent": str, "goal": str, "params": object}，
       调用 kernel.submit 并返回 {"run_id": ...}；字段缺失返回 422。
    5. GET /runs/{run_id} 返回该 run 的状态；不存在返回 404。
    6. 未安装 fastapi 时导入本模块抛出 ImportError，由调用方提示安装 [server]。
    """
    raise NotImplementedError("create_app")
