"""模型接入（模块 A，负责人：成员 A）。

接口来源：docx/04-接口规范.md 第 3.1 节。端口定义：agentos.core.ports.LLMPort。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from agentos.core.models import ChatMessage, LLMResponse, ToolSchema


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
    6. tool_calls 为空且文本内容为空时抛出 LLMError。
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
        self._client = client

    def complete(
        self,
        *,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSchema] = (),
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        raise NotImplementedError("OpenAICompatibleClient.complete")
