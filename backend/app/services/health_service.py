"""健康检查服务：PG / Redis / 旧引擎 / AI 熔断态（docs/02 第 7 节、6.8 /health）。"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from sqlalchemy import text

from app.core.config import Settings
from app.core.metrics import Metrics
from app.services.ai.service import AIService
from app.services.cache_service import CacheService
from app.services.legacy_client import LegacyClient


class HealthService:
    """依赖健康探测（结果轻量、带超时）。"""

    def __init__(
        self,
        settings: Settings,
        *,
        engine,
        redis_client,
        cache: CacheService,
        legacy: LegacyClient,
        legacy_admin: LegacyClient,
        ai: AIService,
        metrics: Metrics,
    ) -> None:
        self.settings = settings
        self.engine = engine
        self.redis = redis_client
        self.cache = cache
        self.legacy = legacy
        self.legacy_admin = legacy_admin
        self.ai = ai
        self.metrics = metrics

    # ------------------------------------------------------------------ 单项检查
    async def check_postgres(self) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            async with self.engine.connect() as conn:
                await asyncio.wait_for(conn.execute(text("SELECT 1")), timeout=3.0)
            latency = int((time.perf_counter() - started) * 1000)
            return {"ok": True, "status": "ok", "latency_ms": latency}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "status": "error", "detail": str(exc)[:200]}

    async def check_redis(self) -> dict[str, Any]:
        started = time.perf_counter()
        if self.redis is None:
            return {
                "ok": False,
                "status": "not_configured" if not self.settings.CACHE_ENABLED else "error",
                "detail": "缓存未启用",
            }
        try:
            await asyncio.wait_for(self.redis.ping(), timeout=2.0)
            latency = int((time.perf_counter() - started) * 1000)
            return {"ok": True, "status": "ok", "latency_ms": latency}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "status": "degraded", "detail": str(exc)[:200]}

    async def check_legacy(self, client: LegacyClient | None = None) -> dict[str, Any]:
        client = client or self.legacy
        if not client.configured:
            return {
                "ok": False,
                "status": "not_configured",
                "configured": False,
                "degraded": False,
                "detail": "未配置旧引擎服务账号",
            }
        try:
            result = await asyncio.wait_for(
                client.health(),
                timeout=min(5.0, float(self.settings.LEGACY_HEALTH_TIMEOUT_SECONDS) + 1.0),
            )
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "degraded": True, "detail": str(exc)[:200]}
        status = client.status()
        return {
            "ok": bool(result.get("ok")),
            "status": "ok" if result.get("ok") else "degraded",
            "configured": True,
            "degraded": bool(result.get("degraded") and not result.get("ok")),
            "last_error": status.get("last_error", ""),
            "latency_ms": None,
        }

    def check_ai(self) -> dict[str, Any]:
        health = self.ai.health()
        circuits = health.get("circuits", {})
        return {
            "ok": bool(health.get("ok")),
            "status": health.get("status", ""),
            "enabled": health.get("enabled", False),
            "configured": health.get("configured", False),
            "circuits": {name: item.get("state") for name, item in circuits.items()},
            "circuit_detail": circuits,
        }

    # ------------------------------------------------------------------ 汇总
    async def dependencies(self) -> dict[str, Any]:
        postgres = await self.check_postgres()
        redis = await self.check_redis()
        legacy = await self.check_legacy()
        ai = self.check_ai()
        return {"postgres": postgres, "redis": redis, "legacy": legacy, "ai": ai}

    async def readyz(self) -> tuple[int, dict[str, Any]]:
        """就绪探针：PG 不可用 503；Redis/旧引擎异常只标记 degraded。"""
        dependencies = await self.dependencies()
        postgres_ok = bool(dependencies["postgres"].get("ok"))
        degraded = (
            not dependencies["redis"].get("ok")
            or not dependencies["legacy"].get("ok")
            or dependencies["ai"].get("status") in ("degraded",)
        )
        payload = {
            "ok": postgres_ok,
            "status": "ready" if postgres_ok and not degraded else ("degraded" if postgres_ok else "not_ready"),
            "degraded": bool(postgres_ok and degraded),
            "dependencies": {
                "postgres": {
                    "ok": postgres_ok,
                    "status": dependencies["postgres"].get("status"),
                },
                "redis": {
                    "ok": dependencies["redis"].get("ok"),
                    "status": dependencies["redis"].get("status"),
                },
                "legacy": {
                    "ok": dependencies["legacy"].get("ok"),
                    "status": dependencies["legacy"].get("status"),
                    "degraded": dependencies["legacy"].get("degraded", False),
                },
                "ai": {
                    "ok": dependencies["ai"].get("ok"),
                    "status": dependencies["ai"].get("status"),
                    "circuits": dependencies["ai"].get("circuits", {}),
                },
            },
        }
        return (200 if postgres_ok else 503), payload
