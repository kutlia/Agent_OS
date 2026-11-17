"""简报流水线命令行入口（模块 C，负责人：成员 C）。"""

from __future__ import annotations

from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """解析命令行并执行一次简报生成。

    实现要求：

    1. 参数固定为：--date（必需，YYYY-MM-DD）、--topic（默认空字符串）、
       --config（默认 configs/kernel.yaml）、--output（默认 data/digest）、
       --corpus（默认 configs/demo/papers.json）、--model（默认取环境变量
       AGENTOS_MODEL，未设置时为 deepseek-chat）。
    2. 构建 OpenAICompatibleClient 与 AgentOS，调用 DigestPipeline.run。
    3. 成功时向 stdout 输出单行 JSON，字段为 run_ids、output_path、paper_count、status，
       返回 0。
    4. 参数非法返回 2；执行期异常向 stderr 输出错误码与消息，返回 1。
    """
    raise NotImplementedError("cli.main")
