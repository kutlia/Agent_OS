"""评测绘图单体测试（模块 C，可选依赖 [plots]）。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("matplotlib")

from agentos.eval.experiment import SuiteReport
from agentos.eval.plots import plot_success_rates


def report(rate: float) -> SuiteReport:
    return SuiteReport(
        total=4,
        succeeded=int(rate * 4),
        success_rate=rate,
        progress_rate=rate,
        tier_success_rate={"U1": rate},
    )


def test_plot_writes_png(tmp_path: Path) -> None:
    target = tmp_path / "charts" / "success.png"
    path = plot_success_rates({"B0": report(0.25), "E1": report(0.75)}, target)
    assert path == target.resolve()
    assert path.is_file()
    assert path.stat().st_size > 0


def test_plot_requires_reports(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        plot_success_rates({}, tmp_path / "empty.png")
