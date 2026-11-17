"""冻结时钟契约：执行管理依赖时钟判断超时，测试通过替换时钟获得确定性。"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Protocol, runtime_checkable

from agentos.core.models import utc_now


@runtime_checkable
class ClockPort(Protocol):
    """时钟端口。now 用于时间戳，monotonic 用于超时计算。"""

    def now(self) -> datetime: ...

    def monotonic(self) -> float: ...


class SystemClock:
    """默认时钟实现。"""

    def now(self) -> datetime:
        return utc_now()

    def monotonic(self) -> float:
        return time.monotonic()
