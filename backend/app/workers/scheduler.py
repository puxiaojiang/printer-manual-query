"""日志清理后台 worker（asyncio 周期任务，新增）。"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.services.log_cleanup import CleanupResult, cleanup_once

logger = get_logger("worker")


class CleanupScheduler:
    """按 LOG_CLEANUP_INTERVAL_SECONDS 周期执行日志清理。"""

    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        cache: Any | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.cache = cache
        self._task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()
        self.last_result: CleanupResult | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        if self.running:
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="mh-log-cleanup")
        logger.info(
            "日志清理 worker 已启动 interval=%ss initial_delay=%ss",
            self.settings.LOG_CLEANUP_INTERVAL_SECONDS,
            self.settings.LOG_CLEANUP_INITIAL_DELAY_SECONDS,
        )

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stop_event.set()
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self._task
        self._task = None
        logger.info("日志清理 worker 已停止")

    async def _wait(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=max(1.0, float(seconds)))
        except asyncio.TimeoutError:
            return

    async def _loop(self) -> None:
        try:
            await self._wait(self.settings.LOG_CLEANUP_INITIAL_DELAY_SECONDS)
            while not self._stop_event.is_set():
                await self.run_once()
                await self._wait(self.settings.LOG_CLEANUP_INTERVAL_SECONDS)
        except asyncio.CancelledError:  # pragma: no cover - 正常停止
            raise
        except Exception:  # noqa: BLE001
            logger.exception("日志清理 worker 异常退出")

    async def run_once(self) -> CleanupResult:
        try:
            result = await cleanup_once(self.session_factory, self.settings)
            self.last_result = result
            # 顺带清理缓存索引里已随 TTL 过期的条目（B5）；失败不影响清理任务。
            if self.cache is not None:
                try:
                    await self.cache.prune_index()
                except Exception:  # noqa: BLE001
                    logger.warning("缓存索引清理失败（忽略）", exc_info=True)
            return result
        except Exception:  # noqa: BLE001
            logger.exception("日志清理任务执行失败")
            raise
