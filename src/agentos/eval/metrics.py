"""评测指标（模块 C，负责人：成员 C）。

指标定义来源：docx/02-系统评价方案.md 第 3 节。
全部函数为纯函数，只接受内存数据，不读取文件、不调用模型。
"""

from __future__ import annotations

from collections.abc import Sequence
from math import ceil, floor
from statistics import mean, pstdev

from agentos.core.models import RunOutcome, RunStatus


def success_rate(outcomes: Sequence[RunOutcome]) -> float:
    """任务成功率。空输入返回 0.0。"""
    if not outcomes:
        return 0.0
    return sum(outcome.status == RunStatus.SUCCEEDED for outcome in outcomes) / len(outcomes)


def progress_rate(*, achieved: int, total: int) -> float:
    """进度完成率。total 不为正时抛出 ValueError；achieved 截断到 0 至 total。"""
    if total <= 0:
        raise ValueError("total must be positive")
    return min(max(achieved, 0), total) / total


def percentile(values: Sequence[float], p: float) -> float:
    """线性插值分位数。values 为空时抛出 ValueError，p 不在 0 到 100 之间时抛出 ValueError。"""
    if not values:
        raise ValueError("values must not be empty")
    if not 0 <= p <= 100:
        raise ValueError("p must be between 0 and 100")

    ordered = sorted(values)
    rank = (p / 100) * (len(ordered) - 1)
    lower = floor(rank)
    upper = ceil(rank)
    if lower == upper:
        return ordered[lower]

    fraction = rank - lower
    return (1 - fraction) * ordered[lower] + fraction * ordered[upper]


def coefficient_of_variation(values: Sequence[float]) -> float:
    """变异系数：总体标准差除以均值。样本少于 2 个或均值为 0 时返回 0.0。"""
    if len(values) < 2:
        return 0.0
    average = mean(values)
    if average == 0:
        return 0.0
    return pstdev(values) / average


def summarize(outcomes: Sequence[RunOutcome]) -> dict[str, float]:
    """汇总核心指标。

    返回键固定为 run_count、success_rate、mean_steps、max_steps。
    """
    steps = [outcome.steps for outcome in outcomes]
    return {
        "run_count": float(len(outcomes)),
        "success_rate": success_rate(outcomes),
        "mean_steps": mean(steps) if steps else 0.0,
        "max_steps": float(max(steps, default=0)),
    }
