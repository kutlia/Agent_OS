"""消息总线与共享状态单体测试（模块 B）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentos.core.models import MessageKind
from agentos.state.bus import SharedMessageBus


@pytest.fixture
def bus(tmp_path: Path) -> SharedMessageBus:
    return SharedMessageBus(str(tmp_path / "bus.db"))


def test_publish_returns_message_with_id(bus: SharedMessageBus) -> None:
    message = bus.publish(sender="search_agent", receiver="filter_agent", kind=MessageKind.NOTICE)
    assert message.msg_id
    assert message.sender == "search_agent"
    assert message.receiver == "filter_agent"
    assert message.kind is MessageKind.NOTICE


def test_fetch_returns_only_matching_receiver(bus: SharedMessageBus) -> None:
    bus.publish(sender="a", receiver="x", kind=MessageKind.NOTICE)
    bus.publish(sender="a", receiver="y", kind=MessageKind.NOTICE)
    messages = bus.fetch(receiver="x")
    assert len(messages) == 1
    assert messages[0].receiver == "x"


def test_fetch_consumes_messages_once(bus: SharedMessageBus) -> None:
    bus.publish(sender="a", receiver="x", kind=MessageKind.NOTICE)
    assert len(bus.fetch(receiver="x")) == 1
    assert bus.fetch(receiver="x") == []


def test_fetch_respects_limit_and_keeps_order(bus: SharedMessageBus) -> None:
    for index in range(3):
        bus.publish(sender="a", receiver="x", kind=MessageKind.NOTICE, payload={"i": index})
    first = bus.fetch(receiver="x", limit=2)
    assert [m.payload["i"] for m in first] == [0, 1]
    second = bus.fetch(receiver="x", limit=2)
    assert [m.payload["i"] for m in second] == [2]


@pytest.mark.parametrize("limit", [0, -2])
def test_fetch_rejects_non_positive_limit(bus: SharedMessageBus, limit: int) -> None:
    with pytest.raises(ValueError):
        bus.fetch(receiver="x", limit=limit)


def test_shared_state_set_and_get(bus: SharedMessageBus) -> None:
    bus.set_shared(scope="task-1", key="candidates", value=[1, 2, 3])
    assert bus.get_shared(scope="task-1", key="candidates") == [1, 2, 3]


def test_shared_state_missing_key_raises(bus: SharedMessageBus) -> None:
    with pytest.raises(KeyError):
        bus.get_shared(scope="task-1", key="absent")


def test_shared_state_overwrites_same_key(bus: SharedMessageBus) -> None:
    bus.set_shared(scope="s", key="k", value=1)
    bus.set_shared(scope="s", key="k", value=2)
    assert bus.get_shared(scope="s", key="k") == 2


def test_payload_roundtrips_nested_structure(bus: SharedMessageBus) -> None:
    payload = {"ids": ["P-001"], "meta": {"count": 1, "ok": True}}
    bus.publish(sender="a", receiver="b", kind=MessageKind.REQUEST, payload=payload)
    assert bus.fetch(receiver="b")[0].payload == payload


def test_messages_survive_reopen(tmp_path: Path) -> None:
    path = str(tmp_path / "bus.db")
    first = SharedMessageBus(path)
    first.publish(sender="a", receiver="b", kind=MessageKind.NOTICE, payload={"x": 1})
    first.close()

    second = SharedMessageBus(path)
    messages = second.fetch(receiver="b")
    assert len(messages) == 1
    assert messages[0].payload == {"x": 1}
    second.close()
