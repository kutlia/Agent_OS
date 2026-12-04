"""评测结果绘图（模块 C，可选依赖 [plots]）。

绘图仅用于汇报材料，不参与判定；未安装 matplotlib 时不导入本模块的函数。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agentos.eval.experiment import SuiteReport


def plot_success_rates(reports: Mapping[str, SuiteReport], path: str | Path) -> Path:
    """把各实验条件的成功率绘制为柱状图并保存 PNG。

    reports 为空时抛出 ValueError；缺少 matplotlib 时导入错误向上传播。
    返回保存后的绝对路径。
    """
    if not reports:
        raise ValueError("没有可绘制的实验条件")

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = sorted(reports)
    values = [reports[name].success_rate for name in names]

    figure, axes = plt.subplots(figsize=(max(4.0, 1.2 * len(names)), 3.6))
    bars = axes.bar(names, values, color="#4C72B0")
    axes.set_ylim(0.0, 1.0)
    axes.set_ylabel("Success rate")
    axes.set_title("Success rate by condition")
    for bar, value in zip(bars, values, strict=True):
        axes.annotate(
            f"{value:.2f}",
            (bar.get_x() + bar.get_width() / 2, value),
            ha="center",
            va="bottom",
        )
    figure.tight_layout()

    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(target, dpi=120)
    plt.close(figure)
    return target
