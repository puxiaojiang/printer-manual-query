"""分布式限流（Redis 令牌桶，Redis 故障 fail-open；新增）。

- 搜索：设备维度 + IP 维度（RATE_LIMIT_SEARCH_PER_MINUTE / RATE_LIMIT_IP_PER_MINUTE）。
- 其它 API：按设备/IP（RATE_LIMIT_API_PER_MINUTE）。
- AI 触发：单设备 AI_RATE_LIMIT_PER_MINUTE。
- 令牌桶突发容量取 max(限流值, RATE_LIMIT_BURST)；每 60 秒按限流速率回填。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.metrics import Metrics

logger = get_logger("rate_limit")


@dataclass
class RateDecision:
    """限流判定结果。"""

    allowed: bool
    limit: int = 0
    remaining: int = 0
    retry_after: int = 0
    reason: str = ""
    degraded: bool = False

    def as_headers(self) -> dict[str, str]:
        headers = {"X-RateLimit-Limit": str(self.limit), "X-RateLimit-Remaining": str(self.remaining)}
        if not self.allowed:
            headers["Retry-After"] = str(self.retry_after)
        return headers


def _allow(limit: int, remaining: int, degraded: bool = False) -> RateDecision:
    return RateDecision(True, limit=limit, remaining=remaining, degraded=degraded)


def _deny(retry_after: int, limit: int, reason: str) -> RateDecision:
    return RateDecision(False, limit=limit, remaining=0, retry_after=max(1, retry_after), reason=reason)


class RateLimiter:
    """基于 Redis hash 的令牌桶实现（非 Lua，单进程内先读后写，容错优先）。"""

    def __init__(self, settings: Settings, redis_client: Any, metrics: Metrics | None = None) -> None:
        self.settings = settings
        self.redis = redis_client
        self.metrics = metrics

    # ------------------------------------------------------------------ 基础能力
    async def _consume(
        self,
        *,
        scope: str,
        identity: str,
        limit_per_minute: int,
        capacity: int | None = None,
        window_key: str | None = None,
    ) -> RateDecision:
        if not self.settings.RATE_LIMIT_ENABLED or limit_per_minute <= 0 or not identity:
            return _allow(limit_per_minute, limit_per_minute)
        if self.redis is None:
            return _allow(limit_per_minute, limit_per_minute, degraded=True)

        capacity = max(1, int(capacity if capacity is not None else max(limit_per_minute, self.settings.RATE_LIMIT_BURST)))
        rate_per_second = limit_per_minute / 60.0
        key = f"{self.settings.CACHE_KEY_PREFIX}rl:{scope}:{window_key or identity}"

        try:
            data = await self.redis.hgetall(key)
            now = time.time()
            tokens = float(data.get("tokens", capacity))
            updated_at = float(data.get("ts", now))
            elapsed = max(0.0, now - updated_at)
            tokens = min(float(capacity), tokens + elapsed * rate_per_second)

            if tokens < 1.0:
                wait_seconds = (1.0 - tokens) / rate_per_second if rate_per_second > 0 else 60
                retry_after = max(1, int(math.ceil(wait_seconds)))
                await self.redis.hset(key, mapping={"tokens": tokens, "ts": now})
                await self.redis.expire(key, max(60, retry_after + 30))
                if self.metrics:
                    self.metrics.inc("rate_limited_total", scope)
                return _deny(retry_after, limit_per_minute, scope)

            tokens -= 1.0
            await self.redis.hset(key, mapping={"tokens": tokens, "ts": now})
            await self.redis.expire(key, 180)
            return _allow(limit_per_minute, int(tokens))
        except Exception as exc:  # noqa: BLE001 - Redis 故障 fail-open
            logger.warning("限流 Redis 异常，按 fail-open 处理：%s", exc)
            if self.settings.RATE_LIMIT_FAIL_OPEN:
                return _allow(limit_per_minute, limit_per_minute, degraded=True)
            return _deny(60, limit_per_minute, scope)

    # ------------------------------------------------------------------ 业务入口
    async def check_search(self, device_id: str, client_ip: str) -> RateDecision:
        """搜索限流：先设备、再 IP；任一超限即拒绝。"""
        device_decision = await self._consume(
            scope="search_device",
            identity=device_id or "",
            limit_per_minute=self.settings.RATE_LIMIT_SEARCH_PER_MINUTE,
        )
        if not device_decision.allowed:
            device_decision.reason = "device"
            return device_decision
        ip_decision = await self._consume(
            scope="search_ip",
            identity=client_ip or "",
            limit_per_minute=self.settings.RATE_LIMIT_IP_PER_MINUTE,
        )
        if not ip_decision.allowed:
            ip_decision.reason = "ip"
        return ip_decision

    async def check_api(self, identity: str) -> RateDecision:
        return await self._consume(
            scope="api",
            identity=identity or "",
            limit_per_minute=self.settings.RATE_LIMIT_API_PER_MINUTE,
        )

    async def check_ai_device(self, device_id: str) -> RateDecision:
        """AI 兜底单设备限流（触发 AI 前调用，超限降级「暂无相关资料」）。"""
        return await self._consume(
            scope="ai_device",
            identity=device_id or "",
            limit_per_minute=self.settings.AI_RATE_LIMIT_PER_MINUTE,
            capacity=max(1, self.settings.AI_RATE_LIMIT_PER_MINUTE),
        )
