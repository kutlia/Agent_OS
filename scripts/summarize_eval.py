"""汇总多轮测评结果。

读取 eval-results/digest-quality/<round>/<case>/summary.json，输出聚合 JSON。

用法：

    python scripts/summarize_eval.py --root eval-results/digest-quality \
        --output eval-results/digest-quality/aggregate.json
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def load_round(round_dir: Path) -> dict[str, Any]:
    cases: dict[str, Any] = {}
    for case_dir in sorted(path for path in round_dir.iterdir() if path.is_dir()):
        summary_path = case_dir / "summary.json"
        if not summary_path.is_file():
            continue
        payload: dict[str, Any] = json.loads(summary_path.read_text(encoding="utf-8"))
        cases[case_dir.name] = {
            "overall": payload["overall"],
            "metrics": {
                item["key"]: {"score": item["score"], "score_5": item["score_5"]}
                for item in payload["metrics"]
            },
            "target": payload["target"],
        }
    if not cases:
        raise ValueError(f"目录下没有可用结果: {round_dir}")
    count = len(cases)
    return {
        "cases": cases,
        "mean": {
            "overall_score": round(sum(item["overall"]["score"] for item in cases.values()) / count, 4),
            "overall_score_5": round(
                sum(item["overall"]["score_5"] for item in cases.values()) / count, 2
            ),
            "metrics": {
                key: round(
                    sum(case["metrics"][key]["score"] for case in cases.values()) / count, 4
                )
                for key in next(iter(cases.values()))["metrics"]
            },
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="汇总多轮测评结果")
    parser.add_argument("--root", default="eval-results/digest-quality")
    parser.add_argument("--output", default="eval-results/digest-quality/aggregate.json")
    args = parser.parse_args()

    root = Path(args.root)
    rounds = {
        path.name: load_round(path)
        for path in sorted(root.iterdir())
        if path.is_dir() and any(child.is_dir() for child in path.iterdir())
    }
    if not rounds:
        raise SystemExit("没有可汇总的测评轮次")

    baseline = rounds.get("baseline", {}).get("mean", {})
    optimized = rounds.get("optimized", {}).get("mean", {})
    delta = {}
    if baseline and optimized:
        delta = {
            "overall_score": round(optimized["overall_score"] - baseline["overall_score"], 4),
            "overall_score_5": round(optimized["overall_score_5"] - baseline["overall_score_5"], 2),
        }

    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "rounds": rounds,
        "delta": delta,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, data in rounds.items():
        print(f"{name}: cases={len(data['cases'])} mean={data['mean']['overall_score_5']}/5")
    if delta:
        print(f"delta: {delta['overall_score_5']:+.2f}/5")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
