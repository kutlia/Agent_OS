"""SQLite 连接辅助（模块 B）。

三个存储组件共用同一套连接策略：文件型数据库自动创建父目录，内存数据库直接连接。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path


def connect(db_path: str) -> sqlite3.Connection:
    """建立连接；文件型数据库在父目录不存在时自动创建。"""
    if db_path != ":memory:":
        Path(db_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(db_path, timeout=10.0, check_same_thread=False)
