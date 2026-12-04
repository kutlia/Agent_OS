"""状态存储（模块 B，负责人：成员 B）。

接口来源：docx/04-接口规范.md 第 4.1 节。端口定义：agentos.core.ports.StateStorePort。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from agentos.core.errors import RunNotFoundError
from agentos.core.models import (
    Checkpoint,
    Event,
    RunRecord,
    RunStatus,
    StepRecord,
    TerminationReason,
    new_id,
    utc_now,
)

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS runs (
        run_id TEXT PRIMARY KEY,
        agent TEXT NOT NULL,
        goal TEXT NOT NULL,
        status TEXT NOT NULL,
        params TEXT NOT NULL,
        step_count INTEGER NOT NULL,
        termination TEXT,
        error TEXT,
        result TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_runs_created ON runs(created_at)",
    """
    CREATE TABLE IF NOT EXISTS steps (
        run_id TEXT NOT NULL,
        step_no INTEGER NOT NULL,
        action TEXT NOT NULL,
        arguments TEXT NOT NULL,
        observation TEXT NOT NULL,
        ok INTEGER NOT NULL,
        state_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (run_id, step_no)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS checkpoints (
        run_id TEXT NOT NULL,
        step_no INTEGER NOT NULL,
        state_hash TEXT NOT NULL,
        payload TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_checkpoints_run ON checkpoints(run_id, step_no)",
    """
    CREATE TABLE IF NOT EXISTS events (
        event_id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        run_id TEXT,
        payload TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id)",
    "CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind)",
)


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _loads(text: str) -> Any:
    return json.loads(text)


def _dump_dt(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def _load_dt(text: str) -> datetime:
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


class SQLiteStateStore:
    """基于 SQLite 的状态存储实现。

    实现要求：

    1. 构造时创建 runs、steps、checkpoints、events 四张表并建立索引。
    2. 每次写操作在单个事务内提交，异常时回滚。
    3. 时间字段以 ISO 8601 字符串存储，读回时补齐 UTC 时区。
    4. get_run 查不到记录时抛出 RunNotFoundError。
    5. latest_checkpoint 取 step_no 最大的一条；无检查点返回 None。
    6. list_runs 按 created_at 升序返回。
    """

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._closed = False
        self._conn = sqlite3.connect(db_path, timeout=10.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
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

    def create_run(self, *, agent: str, goal: str, params: Mapping[str, Any] | None = None) -> RunRecord:
        now = utc_now()
        record = RunRecord(
            run_id=new_id("run"),
            agent=agent,
            goal=goal,
            params=dict(params or {}),
            created_at=now,
            updated_at=now,
        )
        with self._write() as cursor:
            cursor.execute(
                "INSERT INTO runs (run_id, agent, goal, status, params, step_count, termination,"
                " error, result, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record.run_id,
                    record.agent,
                    record.goal,
                    record.status.value,
                    _dumps(record.params),
                    record.step_count,
                    None,
                    None,
                    None,
                    _dump_dt(record.created_at),
                    _dump_dt(record.updated_at),
                ),
            )
        return record

    def get_run(self, run_id: str) -> RunRecord:
        rows = self._read("SELECT * FROM runs WHERE run_id = ?", (run_id,))
        if not rows:
            raise RunNotFoundError(f"run 不存在: {run_id}", detail={"run_id": run_id})
        return self._row_to_run(rows[0])

    def save_run(self, record: RunRecord) -> None:
        with self._write() as cursor:
            cursor.execute(
                "UPDATE runs SET agent = ?, goal = ?, status = ?, params = ?, step_count = ?,"
                " termination = ?, error = ?, result = ?, created_at = ?, updated_at = ?"
                " WHERE run_id = ?",
                (
                    record.agent,
                    record.goal,
                    record.status.value,
                    _dumps(record.params),
                    record.step_count,
                    record.termination.value if record.termination else None,
                    record.error,
                    record.result,
                    _dump_dt(record.created_at),
                    _dump_dt(record.updated_at),
                    record.run_id,
                ),
            )
            if cursor.rowcount == 0:
                raise RunNotFoundError(f"run 不存在: {record.run_id}", detail={"run_id": record.run_id})

    def list_runs(self, status: RunStatus | None = None) -> list[RunRecord]:
        if status is None:
            rows = self._read("SELECT * FROM runs ORDER BY created_at ASC, rowid ASC")
        else:
            rows = self._read(
                "SELECT * FROM runs WHERE status = ? ORDER BY created_at ASC, rowid ASC",
                (status.value,),
            )
        return [self._row_to_run(row) for row in rows]

    def append_step(self, step: StepRecord) -> None:
        with self._write() as cursor:
            cursor.execute(
                "INSERT INTO steps (run_id, step_no, action, arguments, observation, ok, state_hash,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    step.run_id,
                    step.step_no,
                    step.action,
                    _dumps(dict(step.arguments)),
                    step.observation,
                    int(step.ok),
                    step.state_hash,
                    _dump_dt(step.created_at),
                ),
            )

    def list_steps(self, run_id: str) -> list[StepRecord]:
        rows = self._read("SELECT * FROM steps WHERE run_id = ? ORDER BY step_no ASC", (run_id,))
        return [self._row_to_step(row) for row in rows]

    def save_checkpoint(self, checkpoint: Checkpoint) -> None:
        with self._write() as cursor:
            cursor.execute(
                "INSERT INTO checkpoints (run_id, step_no, state_hash, payload, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    checkpoint.run_id,
                    checkpoint.step_no,
                    checkpoint.state_hash,
                    _dumps(dict(checkpoint.payload)),
                    _dump_dt(checkpoint.created_at),
                ),
            )

    def latest_checkpoint(self, run_id: str) -> Checkpoint | None:
        rows = self._read(
            "SELECT * FROM checkpoints WHERE run_id = ? ORDER BY step_no DESC, rowid DESC LIMIT 1",
            (run_id,),
        )
        if not rows:
            return None
        row = rows[0]
        return Checkpoint(
            run_id=row["run_id"],
            step_no=int(row["step_no"]),
            state_hash=row["state_hash"],
            payload=_loads(row["payload"]),
            created_at=_load_dt(row["created_at"]),
        )

    def append_event(self, event: Event) -> None:
        with self._write() as cursor:
            cursor.execute(
                "INSERT INTO events (event_id, kind, run_id, payload, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    event.event_id,
                    event.kind,
                    event.run_id,
                    _dumps(dict(event.payload)),
                    _dump_dt(event.created_at),
                ),
            )

    def list_events(self, *, run_id: str | None = None, kind: str | None = None) -> list[Event]:
        clauses: list[str] = []
        params: list[Any] = []
        if run_id is not None:
            clauses.append("run_id = ?")
            params.append(run_id)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        sql = "SELECT * FROM events"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at ASC, rowid ASC"
        rows = self._read(sql, tuple(params))
        return [
            Event(
                event_id=row["event_id"],
                kind=row["kind"],
                run_id=row["run_id"],
                payload=_loads(row["payload"]),
                created_at=_load_dt(row["created_at"]),
            )
            for row in rows
        ]

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._conn.close()
            self._closed = True

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> RunRecord:
        termination = row["termination"]
        return RunRecord(
            run_id=row["run_id"],
            agent=row["agent"],
            goal=row["goal"],
            status=RunStatus(row["status"]),
            params=_loads(row["params"]),
            step_count=int(row["step_count"]),
            termination=TerminationReason(termination) if termination else None,
            error=row["error"],
            result=row["result"],
            created_at=_load_dt(row["created_at"]),
            updated_at=_load_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_step(row: sqlite3.Row) -> StepRecord:
        return StepRecord(
            run_id=row["run_id"],
            step_no=int(row["step_no"]),
            action=row["action"],
            arguments=_loads(row["arguments"]),
            observation=row["observation"],
            ok=bool(row["ok"]),
            state_hash=row["state_hash"],
            created_at=_load_dt(row["created_at"]),
        )
