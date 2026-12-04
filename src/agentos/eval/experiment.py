"""评测汇总与条件对比（模块 C）。

指标定义见 docx/02-系统评价方案.md 第 3 节，实验方法见第 4 节。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from agentos.core.models import RunOutcome, RunStatus
from agentos.eval.suite import EvalSuite


@dataclass(frozen=True)
class SuiteReport:
    """一次评测的汇总结果。"""

    total: int
    succeeded: int
    success_rate: float
    progress_rate: float
    tier_success_rate: Mapping[str, float]


def _case_progress(achieved: int, total: int) -> float:
    if total <= 0:
        raise ValueError("子目标数量必须为正")
    return min(max(achieved, 0), total) / total


def score(
    suite: EvalSuite,
    outcomes: Mapping[str, RunOutcome],
    achieved: Mapping[str, int],
) -> SuiteReport:
    """按用例集计算成功率与进度完成率。

    outcomes 缺少某条用例时抛出 ValueError；achieved 缺省按 0 处理并截断到子目标总数。
    """
    missing = [item.case_id for item in suite.cases if item.case_id not in outcomes]
    if missing:
        raise ValueError(f"缺少用例结果: {', '.join(missing)}")

    per_case: list[float] = []
    tier_hits: dict[str, list[bool]] = {}
    succeeded = 0
    for case in suite.cases:
        outcome = outcomes[case.case_id]
        passed = outcome.status is RunStatus.SUCCEEDED
        succeeded += int(passed)
        tier_hits.setdefault(case.tier, []).append(passed)
        per_case.append(_case_progress(achieved.get(case.case_id, 0), len(case.subgoals)))

    total = len(suite)
    return SuiteReport(
        total=total,
        succeeded=succeeded,
        success_rate=succeeded / total if total else 0.0,
        progress_rate=sum(per_case) / total if total else 0.0,
        tier_success_rate={tier: sum(hits) / len(hits) for tier, hits in sorted(tier_hits.items())},
    )


def compare(base: SuiteReport, variant: SuiteReport) -> dict[str, float]:
    """返回实验组相对基线的指标差。"""
    return {
        "success_rate_delta": variant.success_rate - base.success_rate,
        "progress_rate_delta": variant.progress_rate - base.progress_rate,
    }


def condition_table(reports: Mapping[str, SuiteReport]) -> list[dict[str, Any]]:
    """把多个实验条件整理为按名称升序的表格行。"""
    rows: list[dict[str, Any]] = []
    for name in sorted(reports):
        report = reports[name]
        rows.append(
            {
                "condition": name,
                "total": report.total,
                "succeeded": report.succeeded,
                "success_rate": round(report.success_rate, 4),
                "progress_rate": round(report.progress_rate, 4),
            }
        )
    return rows
