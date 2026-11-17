"""评测指标单体测试（模块 C）。"""

from __future__ import annotations

import pytest

from agentos.core.models import RunOutcome, RunStatus
from agentos.eval.metrics import coefficient_of_variation, percentile, progress_rate, success_rate, summarize


def outcome(status: RunStatus, steps: int = 1) -> RunOutcome:
    return RunOutcome(run_id="r", status=status, steps=steps)


def test_success_rate_counts_only_succeeded() -> None:
    outcomes = [
        outcome(RunStatus.SUCCEEDED, 2),
        outcome(RunStatus.FAILED, 5),
        outcome(RunStatus.CANCELLED, 0),
        outcome(RunStatus.SUCCEEDED, 1),
    ]
    assert success_rate(outcomes) == pytest.approx(0.5)


def test_success_rate_empty_is_zero() -> None:
    assert success_rate([]) == 0.0


def test_progress_rate_basic() -> None:
    assert progress_rate(achieved=2, total=4) == pytest.approx(0.5)


def test_progress_rate_clamps_achieved() -> None:
    assert progress_rate(achieved=9, total=4) == pytest.approx(1.0)
    assert progress_rate(achieved=-3, total=4) == pytest.approx(0.0)


@pytest.mark.parametrize("total", [0, -1])
def test_progress_rate_rejects_non_positive_total(total: int) -> None:
    with pytest.raises(ValueError):
        progress_rate(achieved=1, total=total)


def test_percentile_interpolates() -> None:
    assert percentile([1.0, 2.0, 3.0, 4.0], 50) == pytest.approx(2.5)
    assert percentile([1.0, 2.0, 3.0, 4.0], 0) == pytest.approx(1.0)
    assert percentile([1.0, 2.0, 3.0, 4.0], 100) == pytest.approx(4.0)


def test_percentile_single_value() -> None:
    assert percentile([7.0], 95) == pytest.approx(7.0)


def test_percentile_rejects_empty() -> None:
    with pytest.raises(ValueError):
        percentile([], 50)


@pytest.mark.parametrize("p", [-1.0, 101.0])
def test_percentile_rejects_out_of_range(p: float) -> None:
    with pytest.raises(ValueError):
        percentile([1.0], p)


def test_coefficient_of_variation_basic() -> None:
    assert coefficient_of_variation([2.0, 4.0]) == pytest.approx(0.3333, rel=1e-4)


def test_coefficient_of_variation_degenerate_inputs() -> None:
    assert coefficient_of_variation([]) == 0.0
    assert coefficient_of_variation([3.0]) == 0.0
    assert coefficient_of_variation([0.0, 0.0]) == 0.0


def test_summarize_returns_fixed_keys() -> None:
    outcomes = [outcome(RunStatus.SUCCEEDED, 3), outcome(RunStatus.FAILED, 7)]
    summary = summarize(outcomes)
    assert set(summary) == {"run_count", "success_rate", "mean_steps", "max_steps"}
    assert summary["run_count"] == 2
    assert summary["success_rate"] == pytest.approx(0.5)
    assert summary["mean_steps"] == pytest.approx(5.0)
    assert summary["max_steps"] == 7


def test_summarize_empty_returns_zeros() -> None:
    summary = summarize([])
    assert summary == {"run_count": 0, "success_rate": 0.0, "mean_steps": 0.0, "max_steps": 0}
