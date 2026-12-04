"""简报流水线单体测试（模块 C）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from agentos.apps.digest import pipeline as pipeline_module
from agentos.apps.digest.pipeline import DigestPipeline
from agentos.core.models import RunOutcome, RunStatus, ToolSpec
from tests.fakes import InMemoryBus, StubRegistry


class FakeKernel:
    """按脚本返回状态的内核替身。"""

    def __init__(self, statuses: Sequence[RunStatus]) -> None:
        self.registry = StubRegistry([])
        self._statuses = list(statuses)
        self.runs: list[str] = []
        self._counter = 0

    def _next(self, agent: str) -> RunOutcome:
        self.runs.append(agent)
        self._counter += 1
        status = self._statuses.pop(0)
        return RunOutcome(run_id=f"run_{self._counter}", status=status, steps=1)

    def run(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
    ) -> RunOutcome:
        return self._next(agent)

    def submit(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        priority: int = 0,
    ) -> str:
        raise NotImplementedError

    def resume(self, *, run_id: str) -> RunOutcome:
        raise NotImplementedError

    def confirm(self, *, run_id: str, approved: bool) -> RunOutcome:
        raise NotImplementedError

    def tick(self, *, now: datetime | None = None) -> list[RunOutcome]:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


def write_corpus(tmp_path: Path) -> Path:
    path = tmp_path / "papers.json"
    path.write_text('{"papers": []}', encoding="utf-8")
    return path


def build(statuses: Sequence[RunStatus], tmp_path: Path) -> tuple[DigestPipeline, FakeKernel, InMemoryBus]:
    kernel = FakeKernel(statuses)
    bus = InMemoryBus()
    pipeline = DigestPipeline(
        kernel,
        bus=bus,
        output_dir=str(tmp_path / "out"),
        corpus_path=str(write_corpus(tmp_path)),
    )
    return pipeline, kernel, bus


def test_constructor_registers_three_tools(tmp_path: Path) -> None:
    _, kernel, _ = build([RunStatus.SUCCEEDED], tmp_path)
    assert sorted(kernel.registry.names()) == ["read_paper", "save_digest", "search_papers"]


def test_run_executes_four_agents_in_order(tmp_path: Path) -> None:
    pipeline, kernel, _ = build([RunStatus.SUCCEEDED] * 4, tmp_path)
    result = pipeline.run(date="2026-11-08", topic="")
    assert kernel.runs == [
        pipeline_module.AGENT_SEARCH,
        pipeline_module.AGENT_FILTER,
        pipeline_module.AGENT_READ,
        pipeline_module.AGENT_WRITE,
    ]
    assert result.run_ids == ("run_1", "run_2", "run_3", "run_4")
    assert result.status == RunStatus.SUCCEEDED.value


def test_run_stops_when_stage_fails(tmp_path: Path) -> None:
    pipeline, kernel, _ = build([RunStatus.SUCCEEDED, RunStatus.FAILED], tmp_path)
    result = pipeline.run(date="2026-11-08", topic="")
    assert len(kernel.runs) == 2
    assert result.run_ids == ("run_1", "run_2")
    assert result.status == RunStatus.FAILED.value


def test_run_creates_output_directory(tmp_path: Path) -> None:
    pipeline, _, _ = build([RunStatus.SUCCEEDED] * 4, tmp_path)
    result = pipeline.run(date="2026-11-08", topic="")
    assert Path(result.output_path).parent.exists()
    assert result.output_path.endswith(".md")


def test_run_sends_notice_between_stages(tmp_path: Path) -> None:
    pipeline, _, bus = build([RunStatus.SUCCEEDED] * 4, tmp_path)
    pipeline.run(date="2026-11-08", topic="")
    notices = bus.fetch(receiver=pipeline_module.AGENT_WRITE, limit=10)
    assert notices
    assert any(m.kind.value == "notice" for m in notices)


def test_run_without_shared_state_reports_zero_papers(tmp_path: Path) -> None:
    pipeline, _, _ = build([RunStatus.SUCCEEDED] * 4, tmp_path)
    result = pipeline.run(date="2026-11-08", topic="")
    assert result.paper_count == 0


def test_duplicate_tool_registration_propagates(tmp_path: Path) -> None:
    kernel = FakeKernel([RunStatus.SUCCEEDED])
    kernel.registry = StubRegistry(
        [ToolSpec(name="search_papers", description="已存在", handler=lambda **_: None)]
    )
    with pytest.raises(ValueError, match="search_papers"):
        DigestPipeline(
            kernel,
            bus=InMemoryBus(),
            output_dir=str(tmp_path / "out"),
            corpus_path=str(write_corpus(tmp_path)),
        )


def test_parse_records_accepts_plain_json() -> None:
    assert pipeline_module._parse_records('[{"paper_id": "P-1"}]') == [{"paper_id": "P-1"}]


def test_parse_records_accepts_fenced_json() -> None:
    raw = '```json\n[{"paper_id": "P-1"}]\n```'
    assert pipeline_module._parse_records(raw) == [{"paper_id": "P-1"}]


def test_parse_records_accepts_surrounded_json() -> None:
    raw = '没有候选论文，结果如下：\n```json\n[{"paper_id": "P-1"}]\n```\n以上。'
    assert pipeline_module._parse_records(raw) == [{"paper_id": "P-1"}]


@pytest.mark.parametrize("raw", ["没有结果", '[{"paper_id": }]', '{"paper_id": "P-1"}'])
def test_parse_records_rejects_invalid_payload(raw: str) -> None:
    with pytest.raises(ValueError):
        pipeline_module._parse_records(raw)
