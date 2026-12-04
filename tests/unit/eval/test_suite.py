"""评测用例集单体测试（模块 C）。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agentos.eval.suite import TIERS, EvalCase, load_suite, parse_suite

SUITE_PATH = Path("configs/eval/suite.json")


def payload(case_id: str = "C-1", tier: str = "U1", subgoals: list[str] | None = None) -> dict[str, Any]:
    items = ["步骤一", "步骤二"] if subgoals is None else subgoals
    return {"cases": [{"case_id": case_id, "tier": tier, "subgoals": items}]}


def test_parse_suite_returns_cases() -> None:
    suite = parse_suite(payload())
    assert len(suite) == 1
    assert suite.cases[0] == EvalCase(case_id="C-1", tier="U1", subgoals=("步骤一", "步骤二"))


def test_case_lookup_and_missing() -> None:
    suite = parse_suite(payload())
    assert suite.case("C-1").tier == "U1"
    with pytest.raises(KeyError):
        suite.case("absent")


def test_tier_counts_cover_all_tiers() -> None:
    suite = parse_suite(
        {
            "cases": [
                {"case_id": "a", "tier": "U1", "subgoals": ["x"]},
                {"case_id": "b", "tier": "U3", "subgoals": ["x"]},
                {"case_id": "c", "tier": "U3", "subgoals": ["x"]},
            ]
        }
    )
    assert suite.tier_counts() == {"U1": 1, "U2": 0, "U3": 2, "U4": 0}


def test_parse_rejects_duplicate_case_id() -> None:
    raw = {
        "cases": [
            {"case_id": "a", "tier": "U1", "subgoals": ["x"]},
            {"case_id": "a", "tier": "U2", "subgoals": ["x"]},
        ]
    }
    with pytest.raises(ValueError, match="重复"):
        parse_suite(raw)


@pytest.mark.parametrize("tier", ["U5", "", "u1"])
def test_parse_rejects_invalid_tier(tier: str) -> None:
    with pytest.raises(ValueError, match="tier"):
        parse_suite(payload(tier=tier))


@pytest.mark.parametrize("subgoals", [[], [""], ["ok", 1]])
def test_parse_rejects_invalid_subgoals(subgoals: list[Any]) -> None:
    with pytest.raises(ValueError):
        parse_suite(payload(subgoals=subgoals))


def test_parse_rejects_missing_cases() -> None:
    with pytest.raises(ValueError, match="cases"):
        parse_suite({})


def test_parse_rejects_non_mapping_case() -> None:
    with pytest.raises(ValueError, match="映射"):
        parse_suite({"cases": ["not-a-mapping"]})


def test_parse_rejects_blank_case_id() -> None:
    with pytest.raises(ValueError, match="case_id"):
        parse_suite(payload(case_id="  "))


def test_load_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_suite(tmp_path / "absent.json")


def test_load_invalid_json_raises(tmp_path: Path) -> None:
    file = tmp_path / "suite.json"
    file.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON"):
        load_suite(file)


def test_load_non_mapping_raises(tmp_path: Path) -> None:
    file = tmp_path / "suite.json"
    file.write_text(json.dumps([1, 2]), encoding="utf-8")
    with pytest.raises(ValueError, match="顶层"):
        load_suite(file)


def test_shipped_suite_matches_design_counts() -> None:
    suite = load_suite(SUITE_PATH)
    assert len(suite) == 45
    assert suite.tier_counts() == {"U1": 20, "U2": 10, "U3": 5, "U4": 10}


def test_shipped_suite_uses_known_tiers() -> None:
    suite = load_suite(SUITE_PATH)
    assert {case.tier for case in suite.cases} <= set(TIERS)
