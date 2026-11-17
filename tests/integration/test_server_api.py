"""只读状态面板集成测试（可选依赖 [server]）。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from agentos.apps.server import create_app
from agentos.core.models import RunOutcome, RunRecord
from tests.fakes import InMemoryStateStore


class FakeKernel:
    def __init__(self) -> None:
        self.store = InMemoryStateStore()

    def submit(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        priority: int = 0,
    ) -> str:
        record: RunRecord = self.store.create_run(agent=agent, goal=goal, params=params)
        return record.run_id

    def run(self, *, agent: str, goal: str, params: Mapping[str, Any] | None = None) -> RunOutcome:
        raise NotImplementedError

    def resume(self, *, run_id: str) -> RunOutcome:
        raise NotImplementedError

    def confirm(self, *, run_id: str, approved: bool) -> RunOutcome:
        raise NotImplementedError

    def tick(self, *, now: datetime | None = None) -> list[RunOutcome]:
        raise NotImplementedError

    def close(self) -> None:
        return None


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(FakeKernel()))


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_create_run_returns_identifier(client: TestClient) -> None:
    response = client.post("/runs", json={"agent": "search_agent", "goal": "生成简报"})
    assert response.status_code == 200
    assert response.json()["run_id"]


def test_create_run_requires_fields(client: TestClient) -> None:
    response = client.post("/runs", json={"agent": "search_agent"})
    assert response.status_code == 422


def test_list_runs_returns_created_run(client: TestClient) -> None:
    created = client.post("/runs", json={"agent": "search_agent", "goal": "生成简报"}).json()
    response = client.get("/runs")
    assert response.status_code == 200
    assert created["run_id"] in [item["run_id"] for item in response.json()]


def test_get_unknown_run_returns_404(client: TestClient) -> None:
    assert client.get("/runs/run_missing").status_code == 404
