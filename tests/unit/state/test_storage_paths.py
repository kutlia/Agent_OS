"""存储路径处理单体测试（模块 B）。"""

from __future__ import annotations

from pathlib import Path

from agentos.state.bus import SharedMessageBus
from agentos.state.memory import LayeredMemory
from agentos.state.store import SQLiteStateStore


def test_store_creates_parent_directory(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "data" / "store.db"
    store = SQLiteStateStore(str(target))
    try:
        store.create_run(agent="a", goal="g")
        assert target.parent.is_dir()
        assert target.is_file()
    finally:
        store.close()


def test_memory_creates_parent_directory(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "data" / "memory.db"
    memory = LayeredMemory(str(target))
    try:
        assert target.parent.is_dir()
        assert target.is_file()
    finally:
        memory.close()


def test_bus_creates_parent_directory(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "data" / "bus.db"
    bus = SharedMessageBus(str(target))
    try:
        bus.set_shared(scope="s", key="k", value=1)
        assert target.parent.is_dir()
        assert target.is_file()
    finally:
        bus.close()
