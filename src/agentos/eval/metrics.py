"""评测指标（模块 C，负责人：成员 C）。

指标定义来源：docx/02-系统评价方案.md 第 3 节。
全部函数为纯函数，只接受内存数据，不读取文件、不调用模型。
"""

from __future__ import annotations

from collections.abc import Sequence

from agentos.core.models import RunOutcome


def success_rate(outcomes: Sequence[RunOutcome]) -> float:
    """任务成功率。空输入返回 0.0。"""
    raise NotImplementedError("success_rate")


def progress_rate(*, achieved: int, total: int) -> float:
    """进度完成率。total 不为正时抛出 ValueError；achieved 截断到 0 至 total。"""
    raise NotImplementedError("progress_rate")


def percentile(values: Sequence[float], p: float) -> float:
    """线性插值分位数。values 为空时抛出 ValueError，p 不在 0 到 100 之间时抛出 ValueError。"""
    raise NotImplementedError("percentile")


def coefficient_of_variation(values: Sequence[float]) -> float:
    """变异系数：标准差除以均值。样本少于 2 个或均值为 0 时返回 0.0。"""
    raise NotImplementedError("coefficient_of_variation")


def summarize(outcomes: Sequence[RunOutcome]) -> dict[str, float]:
    """汇总核心指标。

    返回键固定为 run_count、success_rate、mean_steps、max_steps。
    """
    raise NotImplementedError("summarize")
