"""模型接入（模块 A，负责人：成员 A）。

接口来源：docx/04-接口规范.md 第 3.1 节。端口定义：agentos.core.ports.LLMPort。
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from typing import Any

from agentos.core.errors import LLMError
from agentos.core.models import ChatMessage, LLMResponse, TokenUsage, ToolCall, ToolSchema, new_id


class OpenAICompatibleClient:
    """基于 openai SDK 的 OpenAI 兼容客户端。

    实现要求：

    1. 构造函数保留全部参数。client 为空时按 api_key 与 base_url 自建 SDK 客户端：
       api_key 参数优先、环境变量 OPENAI_API_KEY 次之，都为空时抛出 LLMError；
       base_url 参数优先、环境变量 OPENAI_BASE_URL 次之，都为空时用 SDK 默认地址。
    2. client 非空时直接使用注入对象，不读取环境变量，用于测试。
    3. complete 把 messages 转换为 SDK 的 role/content 列表。
    4. tools 非空时转换为 SDK 的 function calling 结构；为空时不传该字段。
    5. 返回的每个 tool_call 组装为 ToolCall，arguments 用 json.loads 解析；
       解析失败或缺少 function.name 时抛出 LLMError。
    6. tool_calls 为空且文本内容为空时抛出 LLMError；二者同时存在时以工具调用为准，
       文本忽略，避免同时构造终止信号与工具调用。
    7. SDK 抛出的任何异常包装为 LLMError，原始信息写入 detail。
    8. TokenUsage 取自 usage 字段，缺失时按 0 处理。
    9. tool_call 的 id 为空时由 new_id("call") 补齐。
    """

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_s: float = 60.0,
        client: Any | None = None,
    ) -> None:
        self._model = model
        self._api_key = api_key
        self._base_url = base_url
        self._timeout_s = timeout_s
        if client is not None:
            self._client = client
            return

        resolved_key = api_key or os.getenv("OPENAI_API_KEY")
        if not resolved_key:
            raise LLMError("缺少 OPENAI_API_KEY")

        from openai import OpenAI

        resolved_url = base_url or os.getenv("OPENAI_BASE_URL")
        kwargs: dict[str, Any] = {"api_key": resolved_key, "timeout": timeout_s}
        if resolved_url:
            kwargs["base_url"] = resolved_url
        self._client = OpenAI(**kwargs)

    def complete(
        self,
        *,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSchema] = (),
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        request: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": message.role, "content": message.content} for message in messages],
            "temperature": temperature,
        }
        if max_tokens is not None:
            request["max_tokens"] = max_tokens
        if tools:
            request["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": schema.name,
                        "description": schema.description,
                        "parameters": schema.parameters,
                    },
                }
                for schema in tools
            ]

        try:
            response = self._client.chat.completions.create(**request)
            message = response.choices[0].message
            tool_calls = tuple(self._parse_tool_call(call) for call in (message.tool_calls or ()))
            final = None if tool_calls else (message.content or None)
            if not tool_calls and final is None:
                raise LLMError("模型返回空响应")

            usage = response.usage
            return LLMResponse(
                tool_calls=tool_calls,
                final=final,
                usage=TokenUsage(
                    prompt_tokens=getattr(usage, "prompt_tokens", 0) if usage else 0,
                    completion_tokens=getattr(usage, "completion_tokens", 0) if usage else 0,
                ),
            )
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(f"模型调用失败：{exc}", detail={"error": str(exc)}) from exc

    @staticmethod
    def _parse_tool_call(raw: Any) -> ToolCall:
        name = getattr(raw.function, "name", None)
        if not name:
            raise LLMError("模型工具调用缺少 function.name")
        try:
            arguments = json.loads(raw.function.arguments)
        except (TypeError, json.JSONDecodeError) as exc:
            raise LLMError("模型工具参数不是合法 JSON", detail={"error": str(exc)}) from exc
        if not isinstance(arguments, dict):
            raise LLMError("模型工具参数必须是 JSON 对象")
        return ToolCall(call_id=raw.id or new_id("call"), tool=name, arguments=arguments)
