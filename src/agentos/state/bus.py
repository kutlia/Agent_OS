"""协作通信：消息总线与共享状态（模块 B，负责人：成员 B）。

接口来源：docx/04-接口规范.md 第 4.3 节。端口定义：agentos.core.ports.MessageBusPort。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from agentos.core.models import Message, MessageKind, new_id, utc_now

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS messages (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        msg_id TEXT NOT NULL UNIQUE,
        sender TEXT NOT NULL,
        receiver TEXT NOT NULL,
        kind TEXT NOT NULL,
        payload TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_messages_receiver ON messages(receiver, seq)",
    """
    CREATE TABLE IF NOT EXISTS shared_state (
        scope TEXT NOT NULL,
        key TEXT NOT NULL,
        value TEXT NOT NULL,
        PRIMARY KEY (scope, key)
    )
    """,
)


def _dump_dt(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _load_dt(text: str) -> datetime:
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


class SharedMessageBus:
    """基于 SQLite 的消息总线与共享状态实现。

    实现要求：

    1. 构造时创建 messages 与 shared_state 两张表。
    2. publish 持久化一条消息并返回完整记录；payload 以 JSON 存储。
    3. fetch 按 created_at 升序取出该接收者的消息，取出后删除，保证只投递一次。
    4. fetch 的 limit 必须为正整数，否则抛出 ValueError。
    5. set_shared 以 (scope, key) 为唯一键覆盖写入。
    6. get_shared 键不存在时抛出 KeyError。
    """

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path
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

    def publish(
        self,
        *,
        sender: str,
        receiver: str,
        kind: MessageKind,
        payload: Mapping[str, Any] | None = None,
    ) -> Message:
        message = Message(
            msg_id=new_id("msg"),
            sender=sender,
            receiver=receiver,
            kind=kind,
            payload=dict(payload or {}),
            created_at=utc_now(),
        )
        with self._write() as cursor:
            cursor.execute(
                "INSERT INTO messages (msg_id, sender, receiver, kind, payload, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    message.msg_id,
                    message.sender,
                    message.receiver,
                    message.kind.value,
                    json.dumps(dict(message.payload), ensure_ascii=False),
                    _dump_dt(message.created_at),
                ),
            )
        return message

    def fetch(self, *, receiver: str, limit: int = 10) -> list[Message]:
        if limit <= 0:
            raise ValueError("limit 必须为正整数")
        with self._write() as cursor:
            cursor.execute(
                "SELECT * FROM messages WHERE receiver = ? ORDER BY seq ASC LIMIT ?",
                (receiver, limit),
            )
            rows = cursor.fetchall()
            if not rows:
                return []
            msg_ids = [row["msg_id"] for row in rows]
            placeholders = ",".join("?" for _ in msg_ids)
            cursor.execute(f"DELETE FROM messages WHERE msg_id IN ({placeholders})", msg_ids)
        return [
            Message(
                msg_id=row["msg_id"],
                sender=row["sender"],
                receiver=row["receiver"],
                kind=MessageKind(row["kind"]),
                payload=json.loads(row["payload"]),
                created_at=_load_dt(row["created_at"]),
            )
            for row in rows
        ]

    def set_shared(self, *, scope: str, key: str, value: Any) -> None:
        encoded = json.dumps(value, ensure_ascii=False)
        with self._write() as cursor:
            cursor.execute(
                "INSERT INTO shared_state (scope, key, value) VALUES (?, ?, ?)"
                " ON CONFLICT(scope, key) DO UPDATE SET value = excluded.value",
                (scope, key, encoded),
            )

    def get_shared(self, *, scope: str, key: str) -> Any:
        rows = self._read(
            "SELECT value FROM shared_state WHERE scope = ? AND key = ?",
            (scope, key),
        )
        if not rows:
            raise KeyError(f"共享状态不存在: scope={scope}, key={key}")
        return json.loads(rows[0]["value"])

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.close()
            self._closed = True
