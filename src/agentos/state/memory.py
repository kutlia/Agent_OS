"""三层记忆管理（模块 B，负责人：成员 B）。

接口来源：docx/04-接口规范.md 第 4.2 节。端口定义：agentos.core.ports.MemoryPort。
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from agentos.core.models import MemoryItem, MemoryLayer, new_id, utc_now

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS memory_items (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id TEXT NOT NULL UNIQUE,
        owner TEXT NOT NULL,
        layer TEXT NOT NULL,
        key TEXT NOT NULL,
        value TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_memory_owner ON memory_items(owner, layer, seq)",
    "CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(item_id UNINDEXED, body)",
)


def _is_cjk(char: str) -> bool:
    code = ord(char)
    return 0x3400 <= code <= 0x4DBF or 0x4E00 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF


def _segment(text: str) -> str:
    """把中日韩字符逐字分隔，使 FTS5 的 token 粒度降到单字。"""
    parts: list[str] = []
    for char in text:
        if _is_cjk(char):
            parts.append(f" {char} ")
        else:
            parts.append(char)
    return "".join(parts)


def _phrase(query: str) -> str:
    tokens = _segment(query).split()
    escaped = " ".join(token.replace('"', '""') for token in tokens)
    return f'"{escaped}"'


def _dump_dt(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _load_dt(text: str) -> datetime:
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


class LayeredMemory:
    """工作记忆、会话记忆、长期记忆的统一入口。

    实现要求：

    1. 构造时创建 memory_items 表与 FTS5 虚拟表 memory_fts，写入与删除时同步索引。
    2. add 写入一条记录并同步索引，返回完整条目。
    3. recall 在 query 非空时走 FTS5，按相关度降序返回。
    4. recall 在 query 为空时按 created_at 降序返回。
    5. layer 非空时只返回该层条目；limit 必须为正整数，否则抛出 ValueError。
    6. 会话记忆条目数超过 limit_items 时淘汰最旧的条目，长期记忆不参与淘汰。
    7. forget 返回实际删除条数；layer 为空时删除该 owner 的全部记忆。
    8. 所有写操作在单个事务内提交。
    """

    def __init__(self, db_path: str = ":memory:", *, limit_items: int = 1000) -> None:
        self._db_path = db_path
        self._limit_items = limit_items
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(db_path, timeout=10.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._write() as cursor:
            for statement in _SCHEMA:
                cursor.execute(statement)

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Cursor]:
        with self._lock:
            cursor = self._conn.cursor()
            try:
                yield cursor
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                cursor.close()

    def _read(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, params).fetchall())

    def add(self, *, owner: str, layer: MemoryLayer, key: str, value: str) -> MemoryItem:
        item = MemoryItem(
            item_id=new_id("mem"),
            owner=owner,
            layer=layer,
            key=key,
            value=value,
            created_at=utc_now(),
        )
        with self._write() as cursor:
            cursor.execute(
                "INSERT INTO memory_items (item_id, owner, layer, key, value, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    item.item_id,
                    item.owner,
                    item.layer.value,
                    item.key,
                    item.value,
                    _dump_dt(item.created_at),
                ),
            )
            cursor.execute(
                "INSERT INTO memory_fts (item_id, body) VALUES (?, ?)",
                (item.item_id, _segment(f"{key} {value}")),
            )
            self._evict_sessions(cursor, owner=owner)
        return item

    def _evict_sessions(self, cursor: sqlite3.Cursor, *, owner: str) -> None:
        cursor.execute(
            "SELECT item_id FROM memory_items WHERE owner = ? AND layer = ? ORDER BY seq ASC",
            (owner, MemoryLayer.SESSION.value),
        )
        rows = cursor.fetchall()
        excess = len(rows) - self._limit_items
        if excess <= 0:
            return
        stale = [row["item_id"] for row in rows[:excess]]
        placeholders = ",".join("?" for _ in stale)
        cursor.execute(f"DELETE FROM memory_items WHERE item_id IN ({placeholders})", stale)
        cursor.execute(f"DELETE FROM memory_fts WHERE item_id IN ({placeholders})", stale)

    def recall(
        self,
        *,
        owner: str,
        query: str = "",
        layer: MemoryLayer | None = None,
        limit: int = 5,
    ) -> list[MemoryItem]:
        if limit <= 0:
            raise ValueError("limit 必须为正整数")

        if query.strip():
            return self._recall_ranked(owner=owner, query=query, layer=layer, limit=limit)
        return self._recall_recent(owner=owner, layer=layer, limit=limit)

    def _recall_recent(self, *, owner: str, layer: MemoryLayer | None, limit: int) -> list[MemoryItem]:
        sql = "SELECT * FROM memory_items WHERE owner = ?"
        params: list[Any] = [owner]
        if layer is not None:
            sql += " AND layer = ?"
            params.append(layer.value)
        sql += " ORDER BY created_at DESC, seq DESC LIMIT ?"
        params.append(limit)
        return [self._row_to_item(row) for row in self._read(sql, tuple(params))]

    def _recall_ranked(
        self, *, owner: str, query: str, layer: MemoryLayer | None, limit: int
    ) -> list[MemoryItem]:
        sql = (
            "SELECT m.* FROM memory_fts"
            " JOIN memory_items AS m ON m.item_id = memory_fts.item_id"
            " WHERE memory_fts MATCH ? AND m.owner = ?"
        )
        params: list[Any] = [_phrase(query), owner]
        if layer is not None:
            sql += " AND m.layer = ?"
            params.append(layer.value)
        sql += " ORDER BY bm25(memory_fts) ASC, m.seq DESC LIMIT ?"
        params.append(limit)
        return [self._row_to_item(row) for row in self._read(sql, tuple(params))]

    def forget(self, *, owner: str, layer: MemoryLayer | None = None) -> int:
        sql = "SELECT item_id FROM memory_items WHERE owner = ?"
        params: list[Any] = [owner]
        if layer is not None:
            sql += " AND layer = ?"
            params.append(layer.value)
        rows = self._read(sql, tuple(params))
        if not rows:
            return 0
        item_ids = [row["item_id"] for row in rows]
        placeholders = ",".join("?" for _ in item_ids)
        with self._write() as cursor:
            cursor.execute(f"DELETE FROM memory_items WHERE item_id IN ({placeholders})", item_ids)
            cursor.execute(f"DELETE FROM memory_fts WHERE item_id IN ({placeholders})", item_ids)
        return len(item_ids)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.close()
            self._closed = True

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> MemoryItem:
        return MemoryItem(
            item_id=row["item_id"],
            owner=row["owner"],
            layer=MemoryLayer(row["layer"]),
            key=row["key"],
            value=row["value"],
            created_at=_load_dt(row["created_at"]),
        )
