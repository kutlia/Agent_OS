"""评测汇总与对比单体测试（模块 C）。"""

from __future__ import annotations

import pytest

from agentos.core.models import RunOutcome, RunStatus
from agentos.eval.experiment import SuiteReport, compare, condition_table, score
from agentos.eval.suite import EvalCase, EvalSuite


def suite() -> EvalSuite:
    return EvalSuite(
        cases=(
            EvalCase(case_id="a", tier="U1", subgoals=("x", "y")),
            EvalCase(case_id="b", tier="U1", subgoals=("x",)),
            EvalCase(case_id="c", tier="U2", subgoals=("x", "y", "z", "w")),
        )
    )


def outcome(status: RunStatus) -> RunOutcome:
    return RunOutcome(run_id="r", status=status, steps=1)


def outcomes(a: RunStatus, b: RunStatus, c: RunStatus) -> dict[str, RunOutcome]:
    return {"a": outcome(a), "b": outcome(b), "c": outcome(c)}


def test_score_all_succeeded() -> None:
    report = score(
        suite(),
        outcomes=outcomes(RunStatus.SUCCEEDED, RunStatus.SUCCEEDED, RunStatus.SUCCEEDED),
        achieved={"a": 2, "b": 1, "c": 4},
    )
    assert report.total == 3
    assert report.succeeded == 3
    assert report.success_rate == pytest.approx(1.0)
    assert report.progress_rate == pytest.approx(1.0)
    assert report.tier_success_rate == {"U1": 1.0, "U2": 1.0}


def test_score_partial_success_and_progress() -> None:
    report = score(
        suite(),
        outcomes=outcomes(RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.FAILED),
        achieved={"a": 1, "b": 0},
    )
    assert report.succeeded == 1
    assert report.success_rate == pytest.approx(1 / 3)
    assert report.progress_rate == pytest.approx((0.5 + 0.0 + 0.0) / 3)
    assert report.tier_success_rate == {"U1": 0.5, "U2": 0.0}


def test_score_clamps_achieved() -> None:
    report = score(
        suite(),
        outcomes=outcomes(RunStatus.SUCCEEDED, RunStatus.SUCCEEDED, RunStatus.SUCCEEDED),
        achieved={"a": 99, "b": -5, "c": 2},
    )
    assert report.progress_rate == pytest.approx((1.0 + 0.0 + 0.5) / 3)


def test_score_requires_all_outcomes() -> None:
    with pytest.raises(ValueError, match="缺少用例结果"):
        score(suite(), outcomes={"a": outcome(RunStatus.SUCCEEDED)}, achieved={})


def test_compare_returns_deltas() -> None:
    base = SuiteReport(
        total=4, succeeded=1, success_rate=0.25, progress_rate=0.4, tier_success_rate={"U1": 0.25}
    )
    variant = SuiteReport(
        total=4, succeeded=3, success_rate=0.75, progress_rate=0.8, tier_success_rate={"U1": 0.75}
    )
    delta = compare(base, variant)
    assert delta["success_rate_delta"] == pytest.approx(0.5)
    assert delta["progress_rate_delta"] == pytest.approx(0.4)


def test_condition_table_sorted_and_rounded() -> None:
    reports = {
        "E1": SuiteReport(3, 2, 2 / 3, 0.666666, {"U1": 2 / 3}),
        "B0": SuiteReport(3, 1, 1 / 3, 0.333333, {"U1": 1 / 3}),
    }
    rows = condition_table(reports)
    assert [row["condition"] for row in rows] == ["B0", "E1"]
    assert rows[0]["success_rate"] == pytest.approx(0.3333)
    assert rows[1]["progress_rate"] == pytest.approx(0.6667)
    assert set(rows[0]) == {"condition", "total", "succeeded", "success_rate", "progress_rate"}
