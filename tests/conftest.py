"""pytest 公共夹具。"""

from __future__ import annotations

import pytest

from tests.fakes import (
    FakeClock,
    InMemoryBus,
    InMemoryMemory,
    InMemoryStateStore,
    ScriptedLLM,
    StubExecutor,
    StubRegistry,
)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def store() -> InMemoryStateStore:
    return InMemoryStateStore()


@pytest.fixture
def memory() -> InMemoryMemory:
    return InMemoryMemory()


@pytest.fixture
def bus() -> InMemoryBus:
    return InMemoryBus()


@pytest.fixture
def registry() -> StubRegistry:
    return StubRegistry()


@pytest.fixture
def executor() -> StubExecutor:
    return StubExecutor()


@pytest.fixture
def scripted_llm() -> ScriptedLLM:
    return ScriptedLLM([])
