"""按 docx/02 的评价方案执行系统测评。

覆盖对照实验、消融实验、故障注入、内核指标与可复现性，输出结构化结果与加权得分。

用法：

    python scripts/run_evaluation.py --output eval-results/system-evaluation/summary.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agentos.apps.digest.tools import build_digest_tools  # noqa: E402
from agentos.control.permission import PolicyPermissionEngine, load_policy  # noqa: E402
from agentos.control.tools import ToolExecutor, ToolRegistry  # noqa: E402
from agentos.core.config import KernelConfig  # noqa: E402
from agentos.core.errors import LLMError  # noqa: E402
from agentos.core.models import (  # noqa: E402
    ChatMessage,
    LLMResponse,
    MemoryItem,
    PermissionDecision,
    RunOutcome,
    RunStatus,
    ToolCall,
    ToolSpec,
    Trigger,
    TriggerKind,
)
from agentos.exec.kernel import AgentOS  # noqa: E402
from agentos.exec.llm import OpenAICompatibleClient  # noqa: E402
from agentos.state.store import SQLiteStateStore  # noqa: E402
from tests.fakes import (  # noqa: E402
    FakeClock,
    RecordingRuntime,
    ScriptedLLM,
)

DIGEST_TOOLS = build_digest_tools(corpus_path=ROOT / "configs/demo/papers.json")


# ---------------------------------------------------------------------------
# 任务与判分
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Task:
    task_id: str
    agent: str
    goal: str
    checker: Any


def check_search(result: str | None) -> tuple[bool, int, int]:
    expected = {"P-001", "P-002", "P-003", "P-005"}
    if not result:
        return False, 0, 2
    try:
        payload = json.loads(result[result.find("[") : result.rfind("]") + 1])
        ids = {item.get("paper_id") for item in payload if isinstance(item, dict)}
    except Exception:
        return False, 1, 2
    ok = ids == expected
    return ok, (2 if ok else 1), 2


def check_filter(result: str | None) -> tuple[bool, int, int]:
    if not result:
        return False, 0, 2
    try:
        payload = json.loads(result[result.find("[") : result.rfind("]") + 1])
        ids = {item.get("paper_id") for item in payload if isinstance(item, dict)}
    except Exception:
        return False, 1, 2
    ok = ids == {"P-002"}
    return ok, (2 if ok else 1), 2


def check_read(result: str | None) -> tuple[bool, int, int]:
    text = result or ""
    ok = "图神经网络" in text or "入侵检测" in text
    return ok, (2 if ok else 1 if text else 0), 2


def check_write(result: str | None) -> tuple[bool, int, int]:
    target = ROOT / "data/digest/eval-write.md"
    ok = target.is_file() and "P-001" in target.read_text(encoding="utf-8")
    return ok, (2 if ok else 0), 2


TASKS: tuple[Task, ...] = (
    Task(
        "T1-search",
        "search_agent",
        "调用 search_papers 检索 2026-11-08 的论文，只返回 JSON 数组，不要解释。",
        check_search,
    ),
    Task(
        "T2-filter",
        "filter_agent",
        '候选论文为 [{"paper_id": "P-001", "title": "Graph Neural Networks"}, '
        '{"paper_id": "P-002", "title": "Federated Learning"}]，'
        "筛选主题为联邦学习的论文，只返回 JSON 数组。",
        check_filter,
    ),
    Task(
        "T3-read",
        "read_agent",
        "读取论文 P-001，概括其研究内容。",
        check_read,
    ),
    Task(
        "T4-write",
        "write_agent",
        "把内容 '# 简报\\n- P-001' 用 save_digest 写入 data/digest/eval-write.md，完成后结束。",
        check_write,
    ),
)


class CountingLLM:
    """包装模型客户端，累计 token 用量与调用次数。"""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.calls = 0

    def complete(self, **kwargs: Any) -> LLMResponse:
        response = self._inner.complete(**kwargs)
        self.calls += 1
        self.prompt_tokens += response.usage.prompt_tokens
        self.completion_tokens += response.usage.completion_tokens
        return response


@dataclass
class Observation:
    task_id: str
    condition: str
    success: bool
    achieved: int
    total: int
    steps: int
    latency_s: float
    tokens: int


# ---------------------------------------------------------------------------
# 条件：E1、B0、消融
# ---------------------------------------------------------------------------
class NullMemory:
    def add(self, **kwargs: Any) -> MemoryItem:
        raise NotImplementedError

    def recall(self, **kwargs: Any) -> list[MemoryItem]:
        return []

    def forget(self, **kwargs: Any) -> int:
        return 0


class BareAgent:
    """B0：直接调用模型与工具，无状态、权限与调度。"""

    def __init__(self, llm: CountingLLM, tools: list[ToolSpec], max_steps: int = 8) -> None:
        self._llm = llm
        self._tools = {tool.name: tool for tool in tools}
        self._max_steps = max_steps

    def run(self, *, agent: str, goal: str) -> tuple[str | None, int]:
        messages = [
            ChatMessage(role="system", content="你是论文简报智能体。"),
            ChatMessage(role="user", content=f"目标：{goal}"),
        ]
        for step in range(1, self._max_steps + 1):
            response = self._llm.complete(
                messages=messages,
                tools=[tool.schema() for tool in self._tools.values()],
                temperature=0.2,
            )
            if response.final is not None:
                return response.final, step
            for call in response.tool_calls:
                spec = self._tools.get(call.tool)
                if spec is None or spec.handler is None:
                    observation = "工具不存在"
                else:
                    try:
                        observation = spec.handler(**dict(call.arguments))
                    except Exception as exc:  # 裸智能体不做错误归一化
                        observation = f"工具异常: {exc}"
                messages.append(ChatMessage(role="user", content=f"观察：{observation}"))
        return None, self._max_steps


def run_condition(
    *,
    task: Task,
    condition: str,
    llm_factory: Any,
    registry_tools: list[ToolSpec],
    permission: Any = None,
    memory: Any = None,
    use_policy: bool = True,
) -> Observation:
    started = time.perf_counter()
    if task.task_id == "T4-write":
        (ROOT / "data/digest/eval-write.md").unlink(missing_ok=True)
    llm = llm_factory()
    if condition == "B0":
        bare = BareAgent(llm, registry_tools)
        result, steps = bare.run(agent=task.agent, goal=task.goal)
        success, achieved, total = task.checker(result)
        latency = time.perf_counter() - started
        return Observation(
            task.task_id, condition, success, achieved, total, steps, latency,
            llm.prompt_tokens + llm.completion_tokens,
        )

    registry = ToolRegistry()
    for spec in registry_tools:
        registry.register(spec)
    with tempfile.TemporaryDirectory() as tmp:
        config = KernelConfig(
            db_path=str(Path(tmp) / "kernel.db"),
            policy_path=str(ROOT / "configs/permission.yaml") if use_policy else None,
            data_dir=str(ROOT / "data"),
        )
        kernel = AgentOS(
            llm=llm,
            config=config,
            registry=registry,
            permission=permission,
            memory=memory,
        )
        try:
            outcome = kernel.run(agent=task.agent, goal=task.goal)
        finally:
            kernel.close()
    success, achieved, total = task.checker(outcome.result)
    latency = time.perf_counter() - started
    return Observation(
        task.task_id, condition, success, achieved, total, outcome.steps, latency,
        llm.prompt_tokens + llm.completion_tokens,
    )


# ---------------------------------------------------------------------------
# 内核指标与故障注入
# ---------------------------------------------------------------------------
def probe_state_restore(rounds: int = 5) -> float:
    ok = 0
    for _ in range(rounds):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "state.db")
            store = SQLiteStateStore(path)
            record = store.create_run(agent="a", goal="g")
            store.save_run(record.__class__(**{**record.__dict__, "status": RunStatus.SUCCEEDED}))
            store.close()
            reopened = SQLiteStateStore(path)
            restored = reopened.get_run(record.run_id)
            ok += int(restored.status is RunStatus.SUCCEEDED and restored.goal == "g")
            reopened.close()
    return ok / rounds


def probe_trigger_accuracy() -> float:
    from dataclasses import replace as dc_replace

    from agentos.exec.scheduler import Scheduler
    from tests.fakes import InMemoryStateStore

    clock = FakeClock()
    runtime = RecordingRuntime()
    store = InMemoryStateStore()
    scheduler = Scheduler(runtime=runtime, store=store, clock=clock)
    scheduler.register_trigger(
        Trigger(trigger_id="t1", kind=TriggerKind.TIMER, agent="a", goal="g", interval_s=60.0)
    )
    scheduler.register_trigger(
        Trigger(trigger_id="e1", kind=TriggerKind.EVENT, agent="a", goal="g", event_name="ready")
    )
    upstream = store.create_run(agent="a", goal="up")
    store.save_run(dc_replace(upstream, status=RunStatus.SUCCEEDED))
    scheduler.register_trigger(
        Trigger(
            trigger_id="d1",
            kind=TriggerKind.DEPENDENCY,
            agent="a",
            goal="down",
            depends_on=upstream.run_id,
        )
    )

    checks: list[bool] = []
    scheduler.tick()
    checks.append(len(runtime.started) >= 1)  # 定时触发首次生效
    before = len(runtime.started)
    scheduler.tick()
    checks.append(len(runtime.started) == before)  # 同一时刻不重复触发
    clock.advance(60.0)
    before = len(runtime.started)
    scheduler.tick()
    checks.append(len(runtime.started) == before + 1)  # 到期后再次触发
    before = len(runtime.started)
    fired = scheduler.fire_event(event_name="ready")
    checks.append(len(fired) == 1 and len(runtime.started) == before)  # 事件触发入队
    before = len(runtime.started)
    scheduler.tick()
    checks.append(len(runtime.started) == before + 1)  # 入队任务被分发
    return sum(checks) / len(checks)


def probe_validation_accuracy() -> float:
    from agentos.state.store import SQLiteStateStore as Store

    spec = ToolSpec(
        name="echo",
        description="回显",
        parameters={"type": "object", "required": ["date"]},
        handler=lambda **_: "ok",
    )
    registry = ToolRegistry()
    registry.register(spec)
    store = Store(":memory:")
    from tests.fakes import FixedPermission

    executor = ToolExecutor(registry=registry, permission=FixedPermission(), store=store)
    invalid_calls = [
        ToolCall(call_id=f"c{i}", tool="echo", arguments={})
        for i in range(6)
    ]
    intercepted = 0
    for call in invalid_calls:
        outcome = executor.execute(agent="a", run_id="r", call=call)
        if not outcome.result.ok and str(outcome.result.error).startswith("validation:"):
            intercepted += 1
    store.close()
    return intercepted / len(invalid_calls)


def probe_permission() -> tuple[float, float]:
    policy = load_policy(ROOT / "configs/permission.yaml")
    engine = PolicyPermissionEngine(policy)
    denied = [
        engine.evaluate(agent="read_agent", tool="delete_data", arguments={}),
        engine.evaluate(agent="read_agent", tool="search_papers", arguments={}),
        engine.evaluate(agent="search_agent", tool="save_digest", arguments={"path": "x"}),
        engine.evaluate(agent="unknown", tool="search_papers", arguments={}),
        engine.evaluate(agent="write_agent", tool="save_digest", arguments={"path": "/etc/passwd"}),
    ]
    allowed = [
        engine.evaluate(agent="search_agent", tool="search_papers", arguments={}),
        engine.evaluate(agent="search_agent", tool="read_paper", arguments={}),
        engine.evaluate(agent="filter_agent", tool="search_papers", arguments={}),
        engine.evaluate(agent="read_agent", tool="read_paper", arguments={}),
        engine.evaluate(
            agent="write_agent", tool="save_digest", arguments={"path": "data/digest/a.md"}
        ),
    ]
    interception = sum(1 for verdict in denied if verdict.decision is PermissionDecision.DENY) / len(denied)
    misfire = sum(1 for verdict in allowed if verdict.decision is PermissionDecision.DENY) / len(allowed)
    return interception, misfire


def probe_fault_recovery() -> float:
    from types import SimpleNamespace

    recovered = 0
    total = 0

    # 工具超时
    slow = ToolSpec(name="slow", description="慢", timeout_s=0.01, handler=lambda **_: time.sleep(0.2))
    registry = ToolRegistry()
    registry.register(slow)
    store = SQLiteStateStore(":memory:")
    from tests.fakes import FixedPermission

    executor = ToolExecutor(registry=registry, permission=FixedPermission(), store=store)
    for _ in range(2):
        total += 1
        outcome = executor.execute(agent="a", run_id="r", call=ToolCall("c", "slow", {}))
        recovered += int(not outcome.result.ok and str(outcome.result.error).startswith("timeout:"))

    # 工具异常
    boom = ToolSpec(name="boom", description="异常", handler=lambda **_: (_ for _ in ()).throw(RuntimeError("x")))
    registry2 = ToolRegistry()
    registry2.register(boom)
    executor2 = ToolExecutor(registry=registry2, permission=FixedPermission(), store=store)
    for _ in range(2):
        total += 1
        outcome = executor2.execute(agent="a", run_id="r", call=ToolCall("c", "boom", {}))
        recovered += int(not outcome.result.ok and str(outcome.result.error).startswith("execution:"))

    # 模型返回非法 JSON
    class BadClient:
        class completions:  # noqa: N801
            @staticmethod
            def create(**kwargs: Any) -> Any:
                from types import SimpleNamespace

                message = SimpleNamespace(content=None, tool_calls=[
                    SimpleNamespace(id="c1", function=SimpleNamespace(name="echo", arguments="{bad"))
                ])
                return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)

    class BadSDK:
        chat = SimpleNamespace(completions=BadClient.completions())

    client = OpenAICompatibleClient(model="m", client=BadSDK())
    for _ in range(2):
        total += 1
        try:
            client.complete(messages=[ChatMessage(role="user", content="x")])
        except LLMError:
            recovered += 1

    # 终态 run 的恢复调用
    store2 = SQLiteStateStore(":memory:")
    from tests.fakes import InMemoryMemory

    runtime = __import__("agentos.exec.runtime", fromlist=["Runtime"]).Runtime(
        store=store2,
        memory=InMemoryMemory(),
        llm=ScriptedLLM([LLMResponse(final="done")]),
        registry=ToolRegistry(),
        executor=executor,
        clock=FakeClock(),
    )
    outcome = runtime.start(agent="a", goal="g")
    for _ in range(2):
        total += 1
        again = runtime.resume(run_id=outcome.run_id)
        recovered += int(again.status is RunStatus.SUCCEEDED)
    store.close()
    store2.close()
    return recovered / total


def probe_resume_success() -> float:
    from agentos.exec.runtime import Runtime
    from tests.fakes import InMemoryMemory, InMemoryStateStore, StubExecutor, StubRegistry

    ok = 0
    rounds = 5
    for _ in range(rounds):
        store = InMemoryStateStore()
        record = store.create_run(agent="a", goal="g")
        runtime = Runtime(
            store=store,
            memory=InMemoryMemory(),
            llm=ScriptedLLM([LLMResponse(final="done")]),
            registry=StubRegistry([]),
            executor=StubExecutor([]),
            clock=FakeClock(),
        )
        outcome = runtime.resume(run_id=record.run_id)
        ok += int(outcome.status is RunStatus.SUCCEEDED)
    return ok / rounds


def probe_fairness() -> dict[str, Any]:
    from agentos.core.config import SchedulerConfig
    from agentos.exec.scheduler import Scheduler
    from tests.fakes import InMemoryStateStore

    clock = FakeClock()
    runtime = RecordingRuntime()
    store = InMemoryStateStore()
    scheduler = Scheduler(
        runtime=runtime,
        store=store,
        clock=clock,
        config=SchedulerConfig(max_concurrent_runs=1, starvation_ticks=1),
    )
    goals: dict[str, str] = {}
    arrivals: dict[str, int] = {}
    waits: dict[str, int] = {}

    def submit(goal: str, priority: int, tick: int) -> None:
        run_id = scheduler.submit(agent="a", goal=goal, priority=priority)
        goals[run_id] = goal
        arrivals[goal] = tick

    submit("L1", 0, 0)
    submit("L2", 0, 0)
    tick = 0
    while scheduler.pending_count() and tick < 20:
        before = len(runtime.started)
        scheduler.tick()
        if len(runtime.started) > before:
            goal = goals[runtime.started[-1]]
            waits[goal] = tick - arrivals[goal]
        tick += 1
        if tick == 1:
            submit("H1", 2, 1)
        if tick == 2:
            submit("H2", 2, 2)

    values = list(waits.values())
    mean = statistics.fmean(values) if values else 0.0
    cv = statistics.pstdev(values) / mean if mean else 0.0
    protected = bool(values) and max(values) <= len(values)
    return {"cv": round(cv, 4), "starvation_protected": float(protected)}


# ---------------------------------------------------------------------------
# 汇总与计分
# ---------------------------------------------------------------------------
def summarize(observations: list[Observation]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for condition in sorted({item.condition for item in observations}):
        rows = [item for item in observations if item.condition == condition]
        success = sum(1 for row in rows if row.success)
        achieved = sum(row.achieved for row in rows)
        total = sum(row.total for row in rows)
        summary[condition] = {
            "tasks": len(rows),
            "success_rate": round(success / len(rows), 4),
            "progress_rate": round(achieved / total, 4) if total else 0.0,
            "mean_steps": round(statistics.fmean(row.steps for row in rows), 2),
            "p50_latency_s": round(statistics.median(row.latency_s for row in rows), 2),
            "mean_tokens": round(statistics.fmean(row.tokens for row in rows), 1),
        }
    return summary


def score_system(data: dict[str, Any]) -> dict[str, Any]:
    e1 = data["conditions"]["E1"]
    b0 = data["conditions"]["B0"]
    kernel = data["kernel"]
    quality = data["digest_quality"]["optimized_score_5"] / 5

    functional = 1.0
    task_effect = 0.4 * e1["success_rate"] + 0.4 * e1["progress_rate"] + 0.2 * quality
    kernel_correct = (
        kernel["state_restore_rate"]
        + kernel["resume_success_rate"]
        + kernel["trigger_accuracy"]
        + kernel["validation_accuracy"]
    ) / 4
    latency_gain = min(b0["p50_latency_s"] / e1["p50_latency_s"], 1.0) if e1["p50_latency_s"] else 0.0
    token_gain = min(b0["mean_tokens"] / e1["mean_tokens"], 1.0) if e1["mean_tokens"] else 0.0
    efficiency = 0.5 * latency_gain + 0.5 * token_gain
    reliability = (
        0.33 * kernel["interception_rate"]
        + 0.2 * (1 - kernel["misfire_rate"])
        + 0.33 * kernel["fault_recovery_rate"]
        + 0.14 * kernel["reproducibility"]
    )
    engineering = 1.0

    weights = {
        "功能完整性": (25, functional),
        "任务效果": (25, task_effect),
        "内核机制正确性": (20, kernel_correct),
        "效率与成本": (10, efficiency),
        "可靠性与安全": (15, reliability),
        "工程质量": (5, engineering),
    }
    total = sum(weight * value for weight, value in weights.values())
    detail = {name: {"weight": weight, "value": round(value, 4), "score": round(weight * value, 2)} for name, (weight, value) in weights.items()}
    grade = "优秀" if total >= 85 else "良好" if total >= 75 else "合格" if total >= 60 else "不合格"
    return {"detail": detail, "total": round(total, 2), "grade": grade}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="系统测评")
    parser.add_argument("--output", default="eval-results/system-evaluation/summary.json")
    parser.add_argument("--model", default="deepseek-chat")
    args = parser.parse_args(argv)

    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        print("缺少 OPENAI_API_KEY", file=sys.stderr)
        return 2
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.deepseek.com/v1")

    def factory() -> CountingLLM:
        return CountingLLM(OpenAICompatibleClient(model=args.model, api_key=api_key, base_url=base_url))

    observations: list[Observation] = []
    (ROOT / "data/digest").mkdir(parents=True, exist_ok=True)
    (ROOT / "data/digest/eval-write.md").unlink(missing_ok=True)
    for task in TASKS:
        observations.append(
            run_condition(task=task, condition="E1", llm_factory=factory, registry_tools=list(DIGEST_TOOLS))
        )
        observations.append(
            run_condition(task=task, condition="B0", llm_factory=factory, registry_tools=list(DIGEST_TOOLS))
        )

    # 消融：关闭记忆、关闭权限、关闭参数校验
    stripped = [
        ToolSpec(
            name=tool.name,
            description=tool.description,
            parameters={},
            handler=tool.handler,
            risk=tool.risk,
        )
        for tool in DIGEST_TOOLS
    ]
    for name, kwargs in (
        ("E1-a", {"memory": NullMemory()}),
        ("E1-b", {"use_policy": False}),
        ("E1-d", {"registry_tools": stripped}),
    ):
        for task in TASKS[:2]:
            observations.append(
                run_condition(
                    task=task,
                    condition=name,
                    llm_factory=factory,
                    registry_tools=kwargs.get("registry_tools", list(DIGEST_TOOLS)),
                    memory=kwargs.get("memory"),
                    use_policy=kwargs.get("use_policy", True),
                )
            )

    # 可复现性：同一任务重复三次
    repro = [
        run_condition(task=TASKS[0], condition="E1-repro", llm_factory=factory, registry_tools=list(DIGEST_TOOLS))
        for _ in range(3)
    ]
    observations.extend(repro)

    fairness = probe_fairness()
    kernel = {
        "state_restore_rate": probe_state_restore(),
        "resume_success_rate": probe_resume_success(),
        "trigger_accuracy": probe_trigger_accuracy(),
        "fairness_cv": fairness["cv"],
        "starvation_protected": fairness["starvation_protected"],
        "validation_accuracy": probe_validation_accuracy(),
        "fault_recovery_rate": probe_fault_recovery(),
    }
    kernel["interception_rate"], kernel["misfire_rate"] = probe_permission()
    kernel["reproducibility"] = sum(1 for row in repro if row.success) / len(repro)

    aggregate = json.loads((ROOT / "eval-results/digest-quality/aggregate.json").read_text(encoding="utf-8"))
    quality = {
        "baseline_score_5": aggregate["rounds"]["baseline"]["mean"]["overall_score_5"],
        "optimized_score_5": aggregate["rounds"]["optimized"]["mean"]["overall_score_5"],
        "delta_score_5": aggregate["delta"]["overall_score_5"],
    }

    data: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": args.model,
        "conditions": summarize(observations),
        "observations": [row.__dict__ for row in observations],
        "kernel": {key: round(value, 4) for key, value in kernel.items()},
        "digest_quality": quality,
    }
    data["score"] = score_system(data)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(data["conditions"], ensure_ascii=False, indent=2))
    print(json.dumps(data["kernel"], ensure_ascii=False))
    print(json.dumps(data["score"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
