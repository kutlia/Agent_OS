"""论文简报流水线（模块 C，负责人：成员 C）。

四个角色依次执行：搜索、筛选、阅读、写作。角色之间通过共享状态传递中间结果，
通过消息总线传递阶段完成通知。
"""

from __future__ import annotations

import hashlib
import json
import stat
from dataclasses import dataclass
from datetime import date as calendar_date
from os import stat_result
from pathlib import Path
from typing import Any

from agentos.apps.digest.tools import build_digest_tools
from agentos.core.models import MessageKind, RunStatus
from agentos.core.ports import KernelPort, MessageBusPort, ToolRegistryPort

AGENT_SEARCH = "search_agent"
AGENT_FILTER = "filter_agent"
AGENT_READ = "read_agent"
AGENT_WRITE = "write_agent"

_STAGES = (
    (
        AGENT_SEARCH,
        None,
        "candidates",
        "按给定日期和主题调用 search_papers，只返回搜索结果的 JSON 数组，不要附加解释文字。",
    ),
    (
        AGENT_FILTER,
        "candidates",
        "selected",
        "从候选论文中筛选主题相关的记录并去重，只返回保留记录的 JSON 数组，不要附加解释文字。",
    ),
    (
        AGENT_READ,
        "selected",
        "notes",
        "用 read_paper 逐篇阅读选中的论文。最终只返回 JSON 数组，每项包含 paper_id、title、url 和 summary。",
    ),
    (
        AGENT_WRITE,
        "notes",
        None,
        "根据阅读笔记撰写 Markdown 简报，包含日期、论文清单、摘要、原文链接和生成状态。"
        "只使用笔记中的信息；不要调用 save_digest 以外的工具；"
        "不要输出作用域、运行编号、权限判定等内部标识；"
        "不要编造生成时间、校验结论或笔记中不存在的内容。"
        "用 save_digest 把内容存到给定的 output_path，保存成功后结束。",
    ),
)


def _parse_records(result: str) -> list[dict[str, Any]]:
    text = result.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.partition("\n")[2][:-3]
    try:
        records: object = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("["), text.rfind("]")
        if start < 0 or end <= start:
            raise ValueError("简报阶段必须返回由论文对象组成的 JSON 数组") from None
        records = json.loads(text[start : end + 1])
    if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
        raise ValueError("简报阶段必须返回由论文对象组成的 JSON 数组")
    return records


def _report_stat(path: Path) -> stat_result | None:
    try:
        metadata = path.stat()
    except FileNotFoundError:
        return None
    return metadata if stat.S_ISREG(metadata.st_mode) else None


@dataclass(frozen=True)
class DigestResult:
    """一次简报生成的汇总结果。"""

    run_ids: tuple[str, ...]
    output_path: str
    paper_count: int
    status: str


class DigestPipeline:
    """简报流水线编排。

    实现要求：

    1. 构造时把简报工具注册到 kernel.registry；同名冲突由 ToolRegistry 抛出异常。
    2. run 依次执行搜索、筛选、阅读、写作四个角色，每个角色一次 kernel.run。
    3. 任一角色状态不是 succeeded 时立即停止，返回已完成部分，status 取该次状态值。
    4. 搜索角色把结果写入共享状态 scope=<date>:<topic>、key="candidates"。
    5. 筛选角色读取 candidates 并回写 key="selected"。
    6. 阅读角色读取 selected，逐个补充摘要后回写 key="notes"。
    7. 写作角色生成 Markdown 并调用 save_digest 落盘。
    8. 每个角色结束后通过 bus 向下一角色发送一条 kind=NOTICE 的消息。
    9. 输出目录不存在时创建；返回的 output_path 为最终报告的绝对路径。
    10. paper_count 取 selected 列表长度；共享状态缺失时按 0 处理。
    """

    def __init__(
        self,
        kernel: KernelPort,
        *,
        bus: MessageBusPort,
        output_dir: str,
        corpus_path: str,
    ) -> None:
        registry = getattr(kernel, "registry", None)
        if not isinstance(registry, ToolRegistryPort):
            raise TypeError("简报内核必须暴露工具注册表")
        tools = build_digest_tools(corpus_path=corpus_path)
        existing = set(registry.names())
        for tool in tools:
            if tool.name in existing:
                raise ValueError(f"工具已注册: {tool.name}")
        for tool in tools:
            registry.register(tool)

        self._kernel = kernel
        self._bus = bus
        self._output_dir = Path(output_dir)

    def run(self, *, date: str, topic: str) -> DigestResult:
        if calendar_date.fromisoformat(date).isoformat() != date:
            raise ValueError("日期必须使用 YYYY-MM-DD 格式")
        scope = f"{date}:{topic}"
        topic_suffix = f"-{hashlib.sha256(topic.encode('utf-8')).hexdigest()[:12]}" if topic else ""
        output_path = (self._output_dir / f"digest-{date}{topic_suffix}.md").resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # 策略用 POSIX 风格的相对路径匹配默认输出目录。
        cwd = Path.cwd().resolve()
        tool_path = output_path.relative_to(cwd) if output_path.is_relative_to(cwd) else output_path
        run_ids: list[str] = []
        status = RunStatus.PENDING
        for key in ("candidates", "selected", "notes"):
            self._bus.set_shared(scope=scope, key=key, value=[])

        for index, (agent, input_key, result_key, instruction) in enumerate(_STAGES):
            params: dict[str, Any] = {"date": date, "topic": topic, "scope": scope}
            previous_report = None
            if input_key is not None:
                params[input_key] = self._shared_list(scope, input_key)
            if agent == AGENT_WRITE:
                params["output_path"] = tool_path.as_posix()
                previous_report = _report_stat(output_path)

            # 内核会向模型传递 goal，params 另用于持久化任务输入。
            goal = f"{instruction}\n输入：{json.dumps(params, ensure_ascii=False)}"
            outcome = self._kernel.run(agent=agent, goal=goal, params=params)
            run_ids.append(outcome.run_id)
            status = outcome.status
            if status is not RunStatus.SUCCEEDED:
                break

            if result_key is not None and outcome.result is not None:
                self._bus.set_shared(scope=scope, key=result_key, value=_parse_records(outcome.result))
            if index + 1 < len(_STAGES):
                self._bus.publish(
                    sender=agent,
                    receiver=_STAGES[index + 1][0],
                    kind=MessageKind.NOTICE,
                    payload={"scope": scope, "run_id": outcome.run_id},
                )
            elif outcome.result is not None:
                report = _report_stat(output_path)
                if report is None or report == previous_report:
                    raise ValueError(f"写作阶段未生成简报: {output_path}")

        return DigestResult(
            run_ids=tuple(run_ids),
            output_path=str(output_path),
            paper_count=len(self._shared_list(scope, "selected")),
            status=status.value,
        )

    def _shared_list(self, scope: str, key: str) -> list[Any]:
        try:
            value: object = self._bus.get_shared(scope=scope, key=key)
        except KeyError:
            return []
        return value if isinstance(value, list) else []
