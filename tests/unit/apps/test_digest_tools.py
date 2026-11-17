"""简报工具单体测试（模块 C）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agentos.apps.digest.tools import build_digest_tools
from agentos.core.models import RiskLevel, ToolSpec


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    data = {
        "papers": [
            {
                "paper_id": "P-001",
                "title": "Graph Net",
                "abstract": "入侵检测",
                "date": "2026-11-08",
                "url": "u1",
                "authors": [],
            },
            {
                "paper_id": "P-002",
                "title": "Federated",
                "abstract": "联邦学习",
                "date": "2026-11-08",
                "url": "u2",
                "authors": [],
            },
            {
                "paper_id": "P-003",
                "title": "Archive",
                "abstract": "旧论文",
                "date": "2026-11-07",
                "url": "u3",
                "authors": [],
            },
        ]
    }
    path = tmp_path / "papers.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def specs(corpus: Path) -> list[ToolSpec]:
    return build_digest_tools(corpus_path=corpus)


def by_name(corpus: Path) -> dict[str, ToolSpec]:
    return {spec.name: spec for spec in specs(corpus)}


def invoke(spec: ToolSpec, **kwargs: Any) -> Any:
    assert spec.handler is not None
    return spec.handler(**kwargs)


def test_build_returns_three_tools_in_fixed_order(corpus: Path) -> None:
    assert [s.name for s in specs(corpus)] == ["search_papers", "read_paper", "save_digest"]


def test_search_filters_by_date(corpus: Path) -> None:
    result = invoke(by_name(corpus)["search_papers"], date="2026-11-08", topic="")
    assert {item["paper_id"] for item in result} == {"P-001", "P-002"}


def test_search_filters_by_topic(corpus: Path) -> None:
    result = invoke(by_name(corpus)["search_papers"], date="2026-11-08", topic="联邦")
    assert [item["paper_id"] for item in result] == ["P-002"]


def test_search_returns_sorted_by_title(corpus: Path) -> None:
    result = invoke(by_name(corpus)["search_papers"], date="2026-11-08", topic="")
    assert [item["title"] for item in result] == ["Federated", "Graph Net"]


def test_read_paper_returns_full_record(corpus: Path) -> None:
    record = invoke(by_name(corpus)["read_paper"], paper_id="P-001")
    assert record["title"] == "Graph Net"
    assert record["url"] == "u1"


def test_read_paper_missing_raises_key_error(corpus: Path) -> None:
    with pytest.raises(KeyError):
        invoke(by_name(corpus)["read_paper"], paper_id="P-999")


def test_save_digest_writes_file(corpus: Path, tmp_path: Path) -> None:
    target = tmp_path / "out" / "digest.md"
    written = invoke(by_name(corpus)["save_digest"], path=str(target), content="# 简报\n")
    assert written == len("# 简报\n".encode())
    assert target.read_text(encoding="utf-8") == "# 简报\n"


def test_save_digest_declares_write_risk(corpus: Path) -> None:
    spec = by_name(corpus)["save_digest"]
    assert spec.risk is RiskLevel.WRITE
    assert spec.requires_confirmation is False


def test_missing_corpus_raises_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        build_digest_tools(corpus_path=tmp_path / "absent.json")


def test_invalid_corpus_json_raises_value_error(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError):
        build_digest_tools(corpus_path=path)
