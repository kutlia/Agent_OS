"""论文简报工具集（模块 C，负责人：成员 C）。

为简报流水线提供检索、读取与落盘三个工具。检索数据来自离线语料文件，
用于排除网络波动。
"""

from __future__ import annotations

from datetime import date as calendar_date
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from agentos.control.tools import tool_spec_from_model
from agentos.core.models import RiskLevel, ToolSpec


class _SearchArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: str
    topic: str = ""

    @field_validator("date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        if calendar_date.fromisoformat(value).isoformat() != value:
            raise ValueError("日期必须使用 YYYY-MM-DD 格式")
        return value


class _ReadArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paper_id: str


class _SaveArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    content: str

    @field_validator("path")
    @classmethod
    def canonicalize_path(cls, value: str) -> str:
        path = Path(value)
        try:
            resolved = path.resolve()
            cwd = Path.cwd().resolve()
        except (OSError, RuntimeError) as exc:
            raise ValueError(f"无法解析简报保存路径: {value}") from exc
        if not path.is_absolute() and resolved.is_relative_to(cwd):
            return resolved.relative_to(cwd).as_posix()
        return resolved.as_posix()


class _Paper(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)

    paper_id: str
    title: str
    abstract: str
    date: str


class _Corpus(BaseModel):
    papers: list[_Paper]


def _save_digest(*, path: str, content: str) -> int:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temporary_dir:
        temporary_path = Path(temporary_dir) / "digest"
        written = temporary_path.write_bytes(content.encode("utf-8"))
        temporary_path.replace(destination)
    return written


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
    path = Path(corpus_path)
    try:
        corpus = _Corpus.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as exc:
        raise ValueError(f"无法加载论文语料 {path}: {exc}") from exc

    papers = sorted(corpus.papers, key=lambda paper: paper.title)
    papers_by_id = {paper.paper_id: paper for paper in papers}

    def search_papers(*, date: str, topic: str = "") -> list[dict[str, Any]]:
        keyword = topic.casefold()
        return [
            paper.model_dump()
            for paper in papers
            if paper.date == date
            and (keyword in paper.title.casefold() or keyword in paper.abstract.casefold())
        ]

    def read_paper(*, paper_id: str) -> dict[str, Any]:
        return papers_by_id[paper_id].model_dump()

    return [
        tool_spec_from_model(
            name="search_papers",
            description="从离线语料按日期及主题搜索论文",
            model=_SearchArguments,
            handler=search_papers,
        ),
        tool_spec_from_model(
            name="read_paper",
            description="按论文编号读取完整记录",
            model=_ReadArguments,
            handler=read_paper,
        ),
        tool_spec_from_model(
            name="save_digest",
            description="把 Markdown 简报写入指定路径",
            model=_SaveArguments,
            handler=_save_digest,
            risk=RiskLevel.WRITE,
        ),
    ]
