"""轻量进程内指标（/metrics 文本输出，新增）。"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Iterable


class Metrics:
    """线程安全计数器：name + label → value。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self.started_at = time.time()

    def inc(self, name: str, label: str = "", value: int = 1) -> None:
        with self._lock:
            self._counters[name][label] += value

    def get(self, name: str, label: str = "") -> int:
        with self._lock:
            return self._counters.get(name, {}).get(label, 0)

    def snapshot(self) -> dict[str, dict[str, int]]:
        with self._lock:
            return {name: dict(labels) for name, labels in self._counters.items()}

    def render(self, uptime_seconds: float | None = None) -> str:
        """Prometheus 文本格式（手写，无第三方依赖）。"""
        uptime = time.time() - self.started_at if uptime_seconds is None else uptime_seconds
        lines: list[str] = [
            "# HELP mh_uptime_seconds 服务运行时长（秒）",
            "# TYPE mh_uptime_seconds gauge",
            f"mh_uptime_seconds {uptime:.0f}",
        ]
        snapshot = self.snapshot()
        descriptions: dict[str, str] = {
            "requests_total": "HTTP 请求数（按状态码）",
            "searches_total": "搜索请求数",
            "search_source_total": "搜索命中来源分布",
            "cache_hits_total": "缓存命中数",
            "cache_misses_total": "缓存未命中数",
            "ai_attempts_total": "AI 兜底调用数",
            "ai_failures_total": "AI 兜底失败数",
            "rate_limited_total": "限流次数",
            "errors_total": "未处理异常数",
        }
        for name, labels in snapshot.items():
            description = descriptions.get(name, name)
            lines.append(f"# HELP mh_{name} {description}")
            lines.append(f"# TYPE mh_{name} counter")
            if not labels:
                continue
            for label, value in sorted(labels.items()):
                suffix = f'{{label="{label}"}}' if label else ""
                lines.append(f"mh_{name}{suffix} {value}")
        return "\n".join(lines) + "\n"


def render_text(metrics: Metrics, uptime_seconds: float | None = None) -> str:
    return metrics.render(uptime_seconds)
