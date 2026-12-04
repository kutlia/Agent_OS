"""只读状态面板（模块 C，负责人：成员 C，可选依赖 [server]）。

接口来源：docx/04-接口规范.md 第 7.3 节。
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from agentos import __version__
from agentos.core.errors import RunNotFoundError
from agentos.core.models import RunRecord
from agentos.core.ports import KernelPort, StateStorePort


class _RunRequest(BaseModel):
    agent: str
    goal: str
    params: dict[str, Any] | None = None


def _run_summary(record: RunRecord) -> dict[str, str]:
    return {"run_id": record.run_id, "agent": record.agent, "status": record.status.value}


def create_app(kernel: KernelPort) -> FastAPI:
    """构造用于提交任务和查看状态的 FastAPI 应用。"""
    app = FastAPI(title="AgentOS", version=__version__)
    store: StateStorePort | None = getattr(kernel, "store", None)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/runs")
    def list_runs() -> list[dict[str, str]]:
        if store is None:
            return []
        return [_run_summary(record) for record in store.list_runs()]

    @app.post("/runs")
    def submit_run(request: _RunRequest) -> dict[str, str]:
        run_id = kernel.submit(agent=request.agent, goal=request.goal, params=request.params)
        return {"run_id": run_id}

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, str]:
        if store is not None:
            try:
                return _run_summary(store.get_run(run_id))
            except RunNotFoundError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
        raise HTTPException(status_code=404, detail=f"找不到运行记录 {run_id}")

    return app
