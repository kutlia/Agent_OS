"""论文简报流水线（模块 C，负责人：成员 C）。

四个角色依次执行：搜索、筛选、阅读、写作。角色之间通过共享状态传递中间结果，
通过消息总线传递阶段完成通知。
"""

from __future__ import annotations

from dataclasses import dataclass

from agentos.core.ports import KernelPort, MessageBusPort

AGENT_SEARCH = "search_agent"
AGENT_FILTER = "filter_agent"
AGENT_READ = "read_agent"
AGENT_WRITE = "write_agent"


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
        self._kernel = kernel
        self._bus = bus
        self._output_dir = output_dir
        self._corpus_path = corpus_path

    def run(self, *, date: str, topic: str) -> DigestResult:
        raise NotImplementedError("DigestPipeline.run")
