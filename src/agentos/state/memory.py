"""三层记忆管理（模块 B，负责人：成员 B）。

接口来源：docx/04-接口规范.md 第 4.2 节。端口定义：agentos.core.ports.MemoryPort。
"""

from __future__ import annotations

from agentos.core.models import MemoryItem, MemoryLayer


class LayeredMemory:
    """工作记忆、会话记忆、长期记忆的统一入口。

    实现要求：

    1. 构造时创建 memory_items 表与 FTS5 虚拟表 memory_fts，并建立同步触发器。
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

    def add(self, *, owner: str, layer: MemoryLayer, key: str, value: str) -> MemoryItem:
        raise NotImplementedError("LayeredMemory.add")

    def recall(
        self,
        *,
        owner: str,
        query: str = "",
        layer: MemoryLayer | None = None,
        limit: int = 5,
    ) -> list[MemoryItem]:
        raise NotImplementedError("LayeredMemory.recall")

    def forget(self, *, owner: str, layer: MemoryLayer | None = None) -> int:
        raise NotImplementedError("LayeredMemory.forget")

    def close(self) -> None:
        raise NotImplementedError("LayeredMemory.close")
