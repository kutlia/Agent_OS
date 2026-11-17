"""执行管理（模块 A，负责人：成员 A）。

接口来源：docx/04-接口规范.md 第 3.2 节。端口定义：agentos.core.ports.RuntimePort。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agentos.core.clock import ClockPort
from agentos.core.config import RuntimeConfig
from agentos.core.models import RunOutcome
from agentos.core.ports import (
    LLMPort,
    MemoryPort,
    StateStorePort,
    ToolExecutorPort,
    ToolRegistryPort,
)


class Runtime:
    """Runtime：驱动一次 run 的四步循环。

    实现要求：

    1. start 在 run_id 为空时经 store.create_run 建记录；非空时复用已有记录，
       记录不存在由 store 抛出 RunNotFoundError。
    2. 进入循环前把状态置为 RUNNING，写一条 kind="run"、payload.action="start" 的事件。
    3. 每轮依次执行：
       a. 组装上下文：系统提示、目标、最近若干步的动作与观察，
          以及 memory.recall(owner=agent) 召回的条目；
       b. 调用 llm.complete，tools 取 registry.schemas()，温度与最大长度取自配置；
       c. 返回 final 非空时成功终止，termination=GOAL_DONE，result 为 final；
       d. tool_calls 与 final 同时为空时抛出 LLMError；
       e. 按顺序执行本次返回的全部工具调用；
       f. 遇到 needs_confirmation 为真的调用时，把 run 置为 WAITING_CONFIRM，
          写检查点，剩余调用（含当前调用）写入检查点 payload 的 pending_calls，
          本次不记录步骤，返回当前 outcome；
       g. 否则把全部观察拼接为一条观察写入 steps 并保存检查点。
    4. 终止判定顺序固定为 GOAL_DONE、ERROR、TIMEOUT、MAX_STEPS、REPEATED_ACTION。
    5. 连续 max_repeat_actions 次出现工具名与参数完全相同的调用时终止，
       termination=REPEATED_ACTION，status=FAILED。
    6. 步数达到 max_steps 时 termination=MAX_STEPS，status=FAILED。
    7. 自开始时刻起累计耗时超过 timeout_s 时 termination=TIMEOUT，status=FAILED。
    8. 上述终止均不抛异常，原因写入 RunOutcome.error。模型调用异常与工具未注册等
       执行期异常统一终止为 ERROR、status=FAILED。
    9. resume 读取最近检查点；无检查点时从第 1 步重跑。已记录的步骤不重复执行。
       检查点 payload 的 pending_calls 非空时先恢复待确认调用，为空时直接继续模型循环。
       对终态 run 调用 resume 直接返回当前 outcome，不产生模型调用。
    10. confirm 仅在 WAITING_CONFIRM 状态可用，否则抛出 ConfirmationError。
        approved 为真时以 preapproved=True 执行挂起调用并继续循环；
        approved 为假时把该调用记为被拒绝的观察并继续循环。
    11. cancel 对终态 run 抛出 InvalidTransitionError；否则置为 CANCELLED 并返回。
    12. 每一步写入一条 state_hash：对 "run_id:step_no" 做 SHA-256 并取前 16 位。
    """

    def __init__(
        self,
        *,
        store: StateStorePort,
        memory: MemoryPort,
        llm: LLMPort,
        registry: ToolRegistryPort,
        executor: ToolExecutorPort,
        clock: ClockPort,
        config: RuntimeConfig | None = None,
    ) -> None:
        self._store = store
        self._memory = memory
        self._llm = llm
        self._registry = registry
        self._executor = executor
        self._clock = clock
        self._config = config or RuntimeConfig()

    def start(
        self,
        *,
        agent: str,
        goal: str,
        params: Mapping[str, Any] | None = None,
        run_id: str | None = None,
    ) -> RunOutcome:
        raise NotImplementedError("Runtime.start")

    def resume(self, *, run_id: str) -> RunOutcome:
        raise NotImplementedError("Runtime.resume")

    def confirm(self, *, run_id: str, approved: bool) -> RunOutcome:
        raise NotImplementedError("Runtime.confirm")

    def cancel(self, *, run_id: str) -> RunOutcome:
        raise NotImplementedError("Runtime.cancel")
