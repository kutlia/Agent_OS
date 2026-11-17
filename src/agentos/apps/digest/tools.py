"""论文简报工具集（模块 C，负责人：成员 C）。

为简报流水线提供检索、读取与落盘三个工具。检索数据来自离线语料文件，
用于排除网络波动。
"""

from __future__ import annotations

from pathlib import Path

from agentos.core.models import ToolSpec


def build_digest_tools(*, corpus_path: str | Path) -> list[ToolSpec]:
    """构造简报流水线所需的工具注册项。

    实现要求：

    1. 返回 search_papers、read_paper、save_digest 三个 ToolSpec，顺序固定。
    2. search_papers 参数为 date（YYYY-MM-DD）与 topic（可空字符串），
       返回语料中匹配日期且标题或摘要包含主题词的条目列表，按标题升序。
    3. read_paper 参数为 paper_id，返回该论文的完整记录；
       不存在时抛出 KeyError，由工具运行时归一化为执行失败。
    4. save_digest 参数为 path 与 content，把内容写入文件并返回字节数；
       risk 为 RiskLevel.WRITE，requires_confirmation 为 False。
    5. 三个工具均使用 pydantic 模型声明参数并通过 tool_spec_from_model 生成。
    6. 语料文件不存在或 JSON 非法时抛出 ValueError。
    """
    raise NotImplementedError("build_digest_tools")
