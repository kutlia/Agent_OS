"""模型接入单体测试（模块 A）。"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from agentos.core.errors import LLMError
from agentos.core.models import ChatMessage, ToolSchema
from agentos.exec.llm import OpenAICompatibleClient


class FakeCompletions:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self._response = response
        self._error = error
        self.kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if self._error is not None:
            raise self._error
        return self._response


class FakeSDKClient:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.completions = FakeCompletions(response, error)
        self.chat = SimpleNamespace(completions=self.completions)


def make_response(
    *,
    content: str | None = None,
    tool_calls: tuple[Any, ...] = (),
    usage: Any | None = None,
) -> Any:
    message = SimpleNamespace(content=content, tool_calls=list(tool_calls))
    return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage)


def make_tool_call(
    *, name: str = "search_papers", arguments: str = '{"date": "2026-11-08"}', call_id: str = "call_1"
) -> Any:
    return SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=arguments))


def build_client(response: Any = None, error: Exception | None = None) -> tuple[Any, FakeSDKClient]:
    fake = FakeSDKClient(response, error)
    client = OpenAICompatibleClient(model="test-model", client=fake)
    return client, fake


def test_missing_api_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(LLMError):
        OpenAICompatibleClient(model="test-model")


def test_injected_client_skips_api_key_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    fake = FakeSDKClient(make_response(content="hi"))
    OpenAICompatibleClient(model="test-model", client=fake)


def test_complete_returns_final_text() -> None:
    client, _ = build_client(make_response(content="done"))
    response = client.complete(messages=[ChatMessage(role="user", content="go")])
    assert response.final == "done"
    assert response.tool_calls == ()


def test_complete_parses_tool_calls() -> None:
    client, _ = build_client(make_response(tool_calls=(make_tool_call(),)))
    response = client.complete(messages=[ChatMessage(role="user", content="go")])
    assert len(response.tool_calls) == 1
    call = response.tool_calls[0]
    assert call.tool == "search_papers"
    assert call.arguments == {"date": "2026-11-08"}
    assert call.call_id == "call_1"


def test_complete_fills_missing_call_id() -> None:
    client, _ = build_client(make_response(tool_calls=(make_tool_call(call_id=""),)))
    response = client.complete(messages=[ChatMessage(role="user", content="go")])
    assert response.tool_calls[0].call_id.startswith("call_")


def test_complete_converts_tool_schemas() -> None:
    client, fake = build_client(make_response(content="done"))
    schema = ToolSchema(name="search", description="检索", parameters={"type": "object"})
    client.complete(messages=[ChatMessage(role="user", content="go")], tools=[schema])
    tools = fake.completions.kwargs["tools"]
    assert tools[0]["function"]["name"] == "search"
    assert tools[0]["type"] == "function"


def test_complete_omits_tools_when_empty() -> None:
    client, fake = build_client(make_response(content="done"))
    client.complete(messages=[ChatMessage(role="user", content="go")])
    assert "tools" not in fake.completions.kwargs


def test_complete_forwards_model_and_temperature() -> None:
    client, fake = build_client(make_response(content="done"))
    client.complete(messages=[ChatMessage(role="user", content="go")], temperature=0.5, max_tokens=64)
    assert fake.completions.kwargs["model"] == "test-model"
    assert fake.completions.kwargs["temperature"] == 0.5
    assert fake.completions.kwargs["max_tokens"] == 64


def test_malformed_arguments_raise_llm_error() -> None:
    client, _ = build_client(make_response(tool_calls=(make_tool_call(arguments="{oops"),)))
    with pytest.raises(LLMError):
        client.complete(messages=[ChatMessage(role="user", content="go")])


def test_tool_calls_take_precedence_over_text() -> None:
    client, _ = build_client(make_response(content="我先检索", tool_calls=(make_tool_call(),)))
    response = client.complete(messages=[ChatMessage(role="user", content="go")])
    assert response.final is None
    assert len(response.tool_calls) == 1


def test_empty_response_raises_llm_error() -> None:
    client, _ = build_client(make_response(content=""))
    with pytest.raises(LLMError):
        client.complete(messages=[ChatMessage(role="user", content="go")])


def test_sdk_error_is_wrapped() -> None:
    client, _ = build_client(error=TimeoutError("超时"))
    with pytest.raises(LLMError) as excinfo:
        client.complete(messages=[ChatMessage(role="user", content="go")])
    assert "超时" in str(excinfo.value)


def test_usage_is_mapped() -> None:
    usage = SimpleNamespace(prompt_tokens=5, completion_tokens=7)
    client, _ = build_client(make_response(content="done", usage=usage))
    response = client.complete(messages=[ChatMessage(role="user", content="go")])
    assert response.usage.prompt_tokens == 5
    assert response.usage.completion_tokens == 7


def test_missing_usage_defaults_to_zero() -> None:
    client, _ = build_client(make_response(content="done"))
    response = client.complete(messages=[ChatMessage(role="user", content="go")])
    assert response.usage.total_tokens == 0
