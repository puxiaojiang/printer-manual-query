"""AI 熔断器：closed / open / half-open（进程内，按主/备模型分别计数）。"""

from __future__ import annotations

import time
from enum import Enum
from typing import Callable


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """连续失败 N 次熔断，恢复窗口后半开，允许单个探测请求。

    - closed：正常放行；失败累计达到阈值 → open。
    - open：拒绝请求；超过 recovery_seconds → half_open。
    - half_open：仅放行一个探测；成功 → closed，失败 → open（重新计时）。
    """

    def __init__(
        self,
        name: str = "primary",
        *,
        failure_threshold: int = 5,
        recovery_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.name = name
        self.failure_threshold = max(1, int(failure_threshold))
        self.recovery_seconds = max(0.1, float(recovery_seconds))
        self._clock = clock
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at: float | None = None
        self._half_open_in_flight = False
        self._last_error = ""

    # ------------------------------------------------------------------ 属性
    @property
    def state(self) -> CircuitState:
        # 惰性推进：open 且恢复窗口到期 → half_open
        if self._state == CircuitState.OPEN and self._opened_at is not None:
            if self._clock() - self._opened_at >= self.recovery_seconds:
                self._state = CircuitState.HALF_OPEN
                self._half_open_in_flight = False
        return self._state

    @property
    def failures(self) -> int:
        return self._failures

    def snapshot(self) -> dict:
        elapsed = None
        if self._opened_at is not None:
            elapsed = round(self._clock() - self._opened_at, 3)
        return {
            "name": self.name,
            "state": self.state.value,
            "failures": self._failures,
            "threshold": self.failure_threshold,
            "recovery_seconds": self.recovery_seconds,
            "opened_ago_seconds": elapsed,
            "last_error": self._last_error,
        }

    # ------------------------------------------------------------------ 判定
    def allow_request(self) -> bool:
        state = self.state
        if state is CircuitState.CLOSED:
            return True
        if state is CircuitState.OPEN:
            return False
        # half_open：只放行一个探测
        if self._half_open_in_flight:
            return False
        self._half_open_in_flight = True
        return True

    # ------------------------------------------------------------------ 记录
    def record_success(self) -> None:
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at = None
        self._half_open_in_flight = False
        self._last_error = ""

    def record_failure(self, error: str = "") -> None:
        self._last_error = str(error or "")[:300]
        if self.state is CircuitState.HALF_OPEN:
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
            self._half_open_in_flight = False
            return
        self._failures += 1
        if self._failures >= self.failure_threshold:
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
            self._half_open_in_flight = False

    def reset(self) -> None:
        self.record_success()
