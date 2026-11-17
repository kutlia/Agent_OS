"""协作通信：消息总线与共享状态（模块 B，负责人：成员 B）。

接口来源：docx/04-接口规范.md 第 4.3 节。端口定义：agentos.core.ports.MessageBusPort。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agentos.core.models import Message, MessageKind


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

    def publish(
        self,
        *,
        sender: str,
        receiver: str,
        kind: MessageKind,
        payload: Mapping[str, Any] | None = None,
    ) -> Message:
        raise NotImplementedError("SharedMessageBus.publish")

    def fetch(self, *, receiver: str, limit: int = 10) -> list[Message]:
        raise NotImplementedError("SharedMessageBus.fetch")

    def set_shared(self, *, scope: str, key: str, value: Any) -> None:
        raise NotImplementedError("SharedMessageBus.set_shared")

    def get_shared(self, *, scope: str, key: str) -> Any:
        raise NotImplementedError("SharedMessageBus.get_shared")

    def close(self) -> None:
        raise NotImplementedError("SharedMessageBus.close")
