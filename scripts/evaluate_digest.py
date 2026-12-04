"""论文简报质量测评脚本。

使用 DeepEval 的 G-Eval 指标，对指定简报按覆盖度、准确性、结构、可读性四项打分。

用法：

    python scripts/evaluate_digest.py --digest data/digest/digest-2026-11-08.md \
        --corpus configs/demo/papers.json --output eval-results/digest-quality/run/summary.json \
        --model deepseek-v4-pro

环境变量：OPENAI_API_KEY、OPENAI_BASE_URL。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from deepeval.metrics import GEval
from deepeval.models import DeepEvalBaseLLM
from deepeval.test_case import LLMTestCase, SingleTurnParams
from openai import OpenAI

REPO_ROOT = Path(__file__).resolve().parents[1]

METRICS: tuple[tuple[str, str, str, tuple[SingleTurnParams, ...]], ...] = (
    (
        "coverage",
        "覆盖度",
        "评估简报对源论文的覆盖程度。要求简报列出全部源论文，每篇包含标题、作者、原文链接与摘要。"
        "全部覆盖且信息完整得高分；遗漏论文、缺少摘要或缺少链接按比例扣分。",
        (SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT),
    ),
    (
        "accuracy",
        "准确性",
        "评估简报摘要与源论文摘要的事实一致性。摘要中的方法、数据、结论必须能在源摘要中找到依据。"
        "出现原文没有的主张、数字或结论时显著扣分；只做概括且不改变含义得高分。",
        (
            SingleTurnParams.INPUT,
            SingleTurnParams.ACTUAL_OUTPUT,
            SingleTurnParams.RETRIEVAL_CONTEXT,
        ),
    ),
    (
        "structure",
        "结构",
        "评估简报版式结构。要求包含标题、日期与主题等元信息、论文清单、逐篇摘要分节、生成状态。"
        "层次清晰、清单与分节齐备得高分；缺少元信息或分节混乱按比例扣分。",
        (SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT),
    ),
    (
        "readability",
        "可读性",
        "评估简报语言质量。要求中文表达通顺、术语一致、无重复段落、无空泛套话。"
        "表达自然、信息密度适当得高分；语句生硬、重复或堆砌空话按比例扣分。",
        (SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT),
    ),
)


class OpenAICompatJudge(DeepEvalBaseLLM):
    """把 OpenAI 兼容接口包装为 DeepEval 可用的评判模型。"""

    def __init__(self, *, model: str, api_key: str, base_url: str) -> None:
        self._model = model
        self._client = OpenAI(api_key=api_key, base_url=base_url)

    def load_model(self) -> Any:
        return self._client

    def generate(self, prompt: str, schema: Any = None) -> Any:
        if schema is not None:
            response = self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0,
            )
            return schema.model_validate_json(response.choices[0].message.content or "{}")
        response = self._client.chat.completions.create(
            model=self._model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
        )
        return response.choices[0].message.content or ""

    async def a_generate(self, prompt: str, schema: Any = None) -> Any:
        return self.generate(prompt, schema)

    def get_model_name(self) -> str:
        return self._model


def load_corpus(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    papers = payload.get("papers")
    if not isinstance(papers, list):
        raise ValueError("语料文件缺少 papers 列表")
    return [paper for paper in papers if isinstance(paper, dict)]


def select_scope(
    papers: list[dict[str, Any]], *, date: str | None, topic: str | None
) -> list[dict[str, Any]]:
    """按任务日期与主题筛选应被简报覆盖的论文，口径与检索工具一致。"""
    scoped = papers
    if date:
        scoped = [paper for paper in scoped if paper.get("date") == date]
    if topic:
        scoped = [
            paper
            for paper in scoped
            if topic in str(paper.get("title", "")) or topic in str(paper.get("abstract", ""))
        ]
    return scoped


def build_context(
    papers: list[dict[str, Any]], *, date: str | None = None, topic: str | None = None
) -> tuple[str, list[str]]:
    scope = f"日期：{date or '全部'}；主题：{topic or '全部'}"
    task = (
        "任务：根据给定论文生成中文简报。\n"
        f"范围：{scope}\n"
        "要求：覆盖范围内全部论文；摘要忠实于原文；结构包含标题、元信息、论文清单、"
        "逐篇摘要、原文链接与生成状态。\n"
        "源论文：\n"
    )
    retrieval: list[str] = []
    for index, paper in enumerate(papers, start=1):
        line = (
            f"{index}. 编号：{paper.get('paper_id', '')}；标题：{paper.get('title', '')}；"
            f"作者：{', '.join(paper.get('authors', []))}；发表日期：{paper.get('date', '')}；"
            f"链接：{paper.get('url', '')}；摘要：{paper.get('abstract', '')}"
        )
        task += line + "\n"
        retrieval.append(line)
    return task, retrieval


def score_digest(
    *,
    digest: str,
    task: str,
    retrieval: list[str],
    judge: OpenAICompatJudge,
    threshold: float,
) -> list[dict[str, Any]]:
    test_case = LLMTestCase(input=task, actual_output=digest, retrieval_context=retrieval)
    results: list[dict[str, Any]] = []
    for key, name, criteria, params in METRICS:
        metric = GEval(
            name=name,
            criteria=criteria,
            evaluation_params=list(params),
            model=judge,
            threshold=threshold,
        )
        try:
            metric.measure(test_case)
            raw = float(metric.score or 0.0)
            results.append(
                {
                    "key": key,
                    "name": name,
                    "score": round(raw, 4),
                    "score_5": round(1 + 4 * raw, 2),
                    "passed": raw >= threshold,
                    "reason": (metric.reason or "").strip()[:800],
                }
            )
        except Exception as exc:  # 单个指标失败不影响其余指标
            results.append(
                {
                    "key": key,
                    "name": name,
                    "score": 0.0,
                    "score_5": 0.0,
                    "passed": False,
                    "reason": f"评价失败: {type(exc).__name__}: {exc}"[:800],
                }
            )
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="论文简报质量测评")
    parser.add_argument("--digest", required=True)
    parser.add_argument("--corpus", default=str(REPO_ROOT / "configs/demo/papers.json"))
    parser.add_argument("--output", required=True)
    parser.add_argument("--date", default=None, help="任务日期，用于筛选应覆盖的论文")
    parser.add_argument("--topic", default=None, help="任务主题，用于筛选应覆盖的论文")
    parser.add_argument("--model", default=os.environ.get("AGENTOS_JUDGE_MODEL", "deepseek-v4-pro"))
    parser.add_argument("--threshold", type=float, default=0.5)
    args = parser.parse_args(argv)

    api_key = os.environ.get("OPENAI_API_KEY")
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.deepseek.com/v1")
    if not api_key:
        print("缺少 OPENAI_API_KEY", file=sys.stderr)
        return 2

    digest_path = Path(args.digest)
    corpus_path = Path(args.corpus)
    digest = digest_path.read_text(encoding="utf-8")
    papers = select_scope(load_corpus(corpus_path), date=args.date, topic=args.topic)
    if not papers:
        print("没有符合任务范围的源论文", file=sys.stderr)
        return 2
    task, retrieval = build_context(papers, date=args.date, topic=args.topic)

    judge = OpenAICompatJudge(model=args.model, api_key=api_key, base_url=base_url)
    metrics = score_digest(
        digest=digest,
        task=task,
        retrieval=retrieval,
        judge=judge,
        threshold=args.threshold,
    )

    overall_raw = sum(item["score"] for item in metrics) / len(metrics)
    summary = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "platform": {"name": "DeepEval", "method": "G-Eval", "judge_model": args.model},
        "target": {
            "digest": str(digest_path),
            "digest_sha256": hashlib.sha256(digest.encode("utf-8")).hexdigest()[:16],
            "corpus": str(corpus_path),
            "scope": {"date": args.date, "topic": args.topic},
            "paper_count": len(papers),
        },
        "threshold": args.threshold,
        "metrics": metrics,
        "overall": {
            "score": round(overall_raw, 4),
            "score_5": round(1 + 4 * overall_raw, 2),
            "passed": all(item["passed"] for item in metrics),
        },
    }

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary["overall"], ensure_ascii=False))
    for item in metrics:
        print(f"{item['name']}: {item['score']:.3f} ({item['score_5']:.2f}/5)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
