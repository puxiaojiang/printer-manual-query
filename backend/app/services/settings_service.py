"""运行时设置服务（system_settings + 环境变量默认值，30 秒缓存）。

优先级：数据库 system_settings（白名单键） > 环境变量默认值 > 代码默认值。
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.utils import sha256_hex
from app.db.models import FaultCard, SystemSetting
from app.services.cache_service import TTL_AI, TTL_NEGATIVE, TTL_STABLE

logger = get_logger("settings")

CACHE_SECONDS = 30.0
CORPUS_SECONDS = 60.0

# 允许运行时修改的白名单键（docs/08 第 9 节）
WRITABLE_KEYS = (
    "slow_query_threshold_ms",
    "log_retention_days",
    "alert_ai_failure_rate",
    "alert_slow_surge_factor",
    "alert_ai_volume_surge_factor",
    "cache_ttl_stable_seconds",
    "cache_ttl_ai_seconds",
    "cache_ttl_negative_seconds",
)


class SettingsService:
    """环境变量默认值 + 数据库覆盖值。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._cache: dict[str, Any] | None = None
        self._loaded_at = 0.0
        self._corpus: dict[str, int] | None = None
        self._corpus_at = 0.0
        self._library_version: str | None = None
        self._library_version_at = 0.0

    # ------------------------------------------------------------------ 默认值
    def defaults(self) -> dict[str, Any]:
        s = self.settings
        return {
            "slow_query_threshold_ms": int(s.SLOW_QUERY_THRESHOLD_MS),
            "log_retention_days": int(s.LOG_RETENTION_DAYS),
            "alert_ai_failure_rate": float(s.ALERT_AI_FAILURE_RATE),
            "alert_slow_surge_factor": float(s.ALERT_SLOW_SURGE_FACTOR),
            "alert_ai_volume_surge_factor": float(s.ALERT_AI_VOLUME_SURGE_FACTOR),
            "cache_ttl_stable_seconds": int(s.CACHE_TTL_STABLE),
            "cache_ttl_ai_seconds": int(s.CACHE_TTL_AI),
            "cache_ttl_negative_seconds": int(s.CACHE_TTL_NEGATIVE),
        }

    def invalidate(self) -> None:
        self._cache = None
        self._loaded_at = 0.0
        self._corpus = None
        self._corpus_at = 0.0
        self._library_version = None
        self._library_version_at = 0.0

    # ------------------------------------------------------------------ 读取
    async def get_runtime(self, db: AsyncSession, *, force: bool = False) -> dict[str, Any]:
        """返回当前生效设置（30 秒内存缓存）。"""
        now = time.monotonic()
        if not force and self._cache is not None and (now - self._loaded_at) < CACHE_SECONDS:
            return dict(self._cache)
        values = self.defaults()
        try:
            rows = (await db.execute(select(SystemSetting))).scalars().all()
            for row in rows:
                if row.key in values and row.value is not None:
                    values[row.key] = self._coerce(values[row.key], row.value)
        except Exception as exc:  # noqa: BLE001 - 设置读取失败不阻塞
            logger.warning("读取运行时设置失败，使用环境变量默认值：%s", exc)
        self._cache = dict(values)
        self._loaded_at = now
        return dict(values)

    @staticmethod
    def _coerce(default: Any, raw: Any) -> Any:
        try:
            if isinstance(default, bool):
                return bool(raw)
            if isinstance(default, int):
                return int(raw)
            if isinstance(default, float):
                return float(raw)
            return raw
        except (TypeError, ValueError):
            return default

    async def get_value(self, db: AsyncSession, key: str) -> Any:
        return (await self.get_runtime(db)).get(key)

    async def get_slow_threshold(self, db: AsyncSession) -> int:
        return int(await self.get_value(db, "slow_query_threshold_ms"))

    async def get_log_retention_days(self, db: AsyncSession) -> int:
        return int(await self.get_value(db, "log_retention_days"))

    async def get_cache_ttls(self, db: AsyncSession) -> dict[str, int]:
        runtime = await self.get_runtime(db)
        return {
            TTL_STABLE: int(runtime["cache_ttl_stable_seconds"]),
            TTL_AI: int(runtime["cache_ttl_ai_seconds"]),
            TTL_NEGATIVE: int(runtime["cache_ttl_negative_seconds"]),
        }

    # ------------------------------------------------------------------ 写入
    async def update(
        self,
        db: AsyncSession,
        updates: dict[str, Any],
        *,
        actor: str,
    ) -> dict[str, Any]:
        """更新白名单设置并失效缓存（调用方 commit）。"""
        for key, value in updates.items():
            if key not in WRITABLE_KEYS or value is None:
                continue
            row = await db.get(SystemSetting, key)
            if row is None:
                row = SystemSetting(key=key, value=value, updated_by=actor)
                db.add(row)
            else:
                row.value = value
                row.updated_by = actor
        await db.flush()
        self.invalidate()
        return await self.get_runtime(db, force=True)

    # ------------------------------------------------------------------ 数据版本（缓存键）
    async def get_library_version(self, db: AsyncSession) -> str:
        """正式库数据版本：max(updated_at)+published 数量哈希（30 秒缓存）。

        缓存键拼入该版本，避免 ETL/审核入库后 7 天稳定缓存长期不失效；
        后台审核/编辑仍会立即主动失效相关键（双保险）。
        """
        now = time.monotonic()
        if self._library_version is not None and (now - self._library_version_at) < CACHE_SECONDS:
            return self._library_version
        try:
            row = (
                await db.execute(
                    select(func.max(FaultCard.updated_at), func.count())
                    .select_from(FaultCard)
                    .where(FaultCard.review_status == "published")
                )
            ).one()
            max_updated = row[0]
            count = int(row[1] or 0)
            basis = f"{max_updated.isoformat() if max_updated else ''}|{count}"
            version = sha256_hex(basis)[:16]
        except Exception as exc:  # noqa: BLE001 - 读取失败退化为空版本（仍靠主动失效+TTL）
            logger.warning("读取数据版本失败：%s", exc)
            version = ""
        self._library_version = version
        self._library_version_at = now
        return version

    # ------------------------------------------------------------------ 语料统计
    async def get_corpus_stats(self, db: AsyncSession) -> dict[str, int]:
        """返回 stats.manual_count/page_count（PG 正式库，60 秒缓存）。"""
        now = time.monotonic()
        if self._corpus is not None and (now - self._corpus_at) < CORPUS_SECONDS:
            return dict(self._corpus)
        try:
            manual_count = int(
                (
                    await db.execute(
                        select(func.count()).select_from(FaultCard).where(
                            FaultCard.review_status == "published"
                        )
                    )
                ).scalar_one()
                or 0
            )
        except Exception:  # noqa: BLE001
            manual_count = 0
        self._corpus = {"manual_count": manual_count, "page_count": 0}
        self._corpus_at = now
        return dict(self._corpus)
