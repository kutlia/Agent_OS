"""三层记忆单体测试（模块 B）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentos.core.models import MemoryLayer
from agentos.state.memory import LayeredMemory


@pytest.fixture
def mem(tmp_path: Path) -> LayeredMemory:
    return LayeredMemory(str(tmp_path / "memory.db"))


def test_add_returns_item_with_layer(mem: LayeredMemory) -> None:
    item = mem.add(owner="search_agent", layer=MemoryLayer.SESSION, key="processed", value="P-001")
    assert item.owner == "search_agent"
    assert item.layer is MemoryLayer.SESSION
    assert item.key == "processed"
    assert item.value == "P-001"
    assert item.item_id


def test_recall_filters_by_owner(mem: LayeredMemory) -> None:
    mem.add(owner="a", layer=MemoryLayer.SESSION, key="k", value="v")
    mem.add(owner="b", layer=MemoryLayer.SESSION, key="k", value="v")
    assert [i.owner for i in mem.recall(owner="a")] == ["a"]


def test_recall_empty_query_returns_newest_first(mem: LayeredMemory) -> None:
    mem.add(owner="a", layer=MemoryLayer.SESSION, key="first", value="1")
    mem.add(owner="a", layer=MemoryLayer.SESSION, key="second", value="2")
    keys = [i.key for i in mem.recall(owner="a")]
    assert keys == ["second", "first"]


def test_recall_with_query_matches_key_or_value(mem: LayeredMemory) -> None:
    mem.add(owner="a", layer=MemoryLayer.PERSISTENT, key="paper P-001", value="图神经网络")
    mem.add(owner="a", layer=MemoryLayer.PERSISTENT, key="paper P-002", value="联邦学习")
    hits = mem.recall(owner="a", query="联邦")
    assert [i.key for i in hits] == ["paper P-002"]


def test_recall_without_match_returns_empty(mem: LayeredMemory) -> None:
    mem.add(owner="a", layer=MemoryLayer.SESSION, key="k", value="v")
    assert mem.recall(owner="a", query="不存在") == []


def test_recall_respects_layer(mem: LayeredMemory) -> None:
    mem.add(owner="a", layer=MemoryLayer.SESSION, key="s", value="1")
    mem.add(owner="a", layer=MemoryLayer.PERSISTENT, key="p", value="2")
    session = mem.recall(owner="a", layer=MemoryLayer.SESSION)
    assert [i.key for i in session] == ["s"]


def test_recall_respects_limit(mem: LayeredMemory) -> None:
    for index in range(5):
        mem.add(owner="a", layer=MemoryLayer.SESSION, key=f"k{index}", value="v")
    assert len(mem.recall(owner="a", limit=2)) == 2


@pytest.mark.parametrize("limit", [0, -1])
def test_recall_rejects_non_positive_limit(mem: LayeredMemory, limit: int) -> None:
    with pytest.raises(ValueError):
        mem.recall(owner="a", limit=limit)


def test_forget_returns_removed_count(mem: LayeredMemory) -> None:
    mem.add(owner="a", layer=MemoryLayer.SESSION, key="k1", value="v")
    mem.add(owner="a", layer=MemoryLayer.SESSION, key="k2", value="v")
    mem.add(owner="b", layer=MemoryLayer.SESSION, key="k3", value="v")
    assert mem.forget(owner="a", layer=MemoryLayer.SESSION) == 2
    assert mem.recall(owner="a") == []


def test_forget_all_layers_for_owner(mem: LayeredMemory) -> None:
    mem.add(owner="a", layer=MemoryLayer.SESSION, key="k1", value="v")
    mem.add(owner="a", layer=MemoryLayer.PERSISTENT, key="k2", value="v")
    assert mem.forget(owner="a") == 2


def test_session_items_are_evicted_beyond_limit(tmp_path: Path) -> None:
    mem = LayeredMemory(str(tmp_path / "memory.db"), limit_items=3)
    for index in range(5):
        mem.add(owner="a", layer=MemoryLayer.SESSION, key=f"k{index}", value="v")
    remaining = mem.recall(owner="a", layer=MemoryLayer.SESSION, limit=100)
    assert len(remaining) == 3
    assert {i.key for i in remaining} == {"k2", "k3", "k4"}


def test_persistent_items_are_not_evicted(tmp_path: Path) -> None:
    mem = LayeredMemory(str(tmp_path / "memory.db"), limit_items=2)
    mem.add(owner="a", layer=MemoryLayer.PERSISTENT, key="keep", value="v")
    for index in range(4):
        mem.add(owner="a", layer=MemoryLayer.SESSION, key=f"k{index}", value="v")
    persistent = mem.recall(owner="a", layer=MemoryLayer.PERSISTENT, limit=10)
    assert [i.key for i in persistent] == ["keep"]
