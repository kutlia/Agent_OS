"""评测用例集（模块 C）。

用例集定义见 docx/02-系统评价方案.md 第 4.2 节：四类用例，合计 45 条。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TIERS: tuple[str, ...] = ("U1", "U2", "U3", "U4")


@dataclass(frozen=True)
class EvalCase:
    """单条评测用例。subgoals 为可检查的子目标名称序列。"""

    case_id: str
    tier: str
    subgoals: tuple[str, ...]


@dataclass(frozen=True)
class EvalSuite:
    """完整评测用例集。"""

    cases: tuple[EvalCase, ...]

    def __len__(self) -> int:
        return len(self.cases)

    def case(self, case_id: str) -> EvalCase:
        for item in self.cases:
            if item.case_id == case_id:
                return item
        raise KeyError(case_id)

    def tier_counts(self) -> dict[str, int]:
        counts = {tier: 0 for tier in TIERS}
        for item in self.cases:
            counts[item.tier] += 1
        return counts


def parse_suite(payload: Mapping[str, Any]) -> EvalSuite:
    """解析用例集。结构非法或编号重复时抛出 ValueError。"""
    raw_cases = payload.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise ValueError("用例集必须包含非空的 cases 列表")

    cases: list[EvalCase] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_cases):
        section = f"cases[{index}]"
        if not isinstance(raw, Mapping):
            raise ValueError(f"{section} 必须是映射")
        case_id = raw.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError(f"{section}.case_id 必须是非空字符串")
        if case_id in seen:
            raise ValueError(f"{section}.case_id 重复: {case_id}")
        tier = raw.get("tier")
        if tier not in TIERS:
            raise ValueError(f"{section}.tier 必须是 {', '.join(TIERS)} 之一")
        raw_subgoals = raw.get("subgoals")
        if not isinstance(raw_subgoals, list) or not raw_subgoals:
            raise ValueError(f"{section}.subgoals 必须是非空列表")
        subgoals: list[str] = []
        for position, subgoal in enumerate(raw_subgoals):
            if not isinstance(subgoal, str) or not subgoal.strip():
                raise ValueError(f"{section}.subgoals[{position}] 必须是非空字符串")
            subgoals.append(subgoal)
        seen.add(case_id)
        cases.append(EvalCase(case_id=case_id, tier=tier, subgoals=tuple(subgoals)))

    return EvalSuite(cases=tuple(cases))


def load_suite(path: str | Path) -> EvalSuite:
    """从 JSON 文件加载用例集。文件不存在抛出 FileNotFoundError，内容非法抛出 ValueError。"""
    file = Path(path)
    text = file.read_text(encoding="utf-8")
    try:
        payload: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"用例集不是合法 JSON: {exc}") from exc
    if not isinstance(payload, Mapping):
        raise ValueError("用例集顶层必须是映射")
    return parse_suite(payload)
