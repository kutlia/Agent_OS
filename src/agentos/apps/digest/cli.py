"""简报流水线命令行入口（模块 C，负责人：成员 C）。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from contextlib import closing
from dataclasses import asdict
from datetime import date

from agentos.apps.digest.pipeline import DigestPipeline
from agentos.core.config import load_config
from agentos.core.errors import AgentOSError
from agentos.core.models import RunStatus
from agentos.exec.kernel import AgentOS
from agentos.exec.llm import OpenAICompatibleClient


def _parse_date(value: str) -> str:
    message = "日期必须使用 YYYY-MM-DD 格式，且为有效日期"
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(message) from exc
    if parsed.isoformat() != value:
        raise argparse.ArgumentTypeError(message)
    return value


def main(argv: Sequence[str] | None = None) -> int:
    """解析命令行并执行一次简报生成。"""
    parser = argparse.ArgumentParser(prog="agentos-digest", description="生成论文简报")
    parser.add_argument("--date", required=True, type=_parse_date, metavar="YYYY-MM-DD")
    parser.add_argument("--topic", default="")
    parser.add_argument("--config", default="configs/kernel.yaml")
    parser.add_argument("--output", default="data/digest")
    parser.add_argument("--corpus", default="configs/demo/papers.json")
    parser.add_argument("--model", default=os.environ.get("AGENTOS_MODEL") or "deepseek-chat")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2

    try:
        config = load_config(args.config)
        llm = OpenAICompatibleClient(model=args.model)
        with closing(AgentOS(llm=llm, config=config)) as kernel:
            pipeline = DigestPipeline(kernel, bus=kernel.bus, output_dir=args.output, corpus_path=args.corpus)
            result = pipeline.run(date=args.date, topic=args.topic)
    except AgentOSError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"execution_error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(asdict(result), ensure_ascii=False))
    return 0 if result.status == RunStatus.SUCCEEDED else 1
