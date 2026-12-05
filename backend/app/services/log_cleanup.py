"""日志自动清理（docs/03 第 4 节）：分批删除 search_logs / ai_fallback_records /
client_versions，写 audit_events。每批独立事务，避免长事务；可被 worker 或管理端手动触发。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.utils import to_local_iso, utcnow
from app.db.models import AIFallbackRecord, AuditEvent, ClientVersion, SearchLog

logger = get_logger("log_cleanup")

SessionFactory = async_sessionmaker[AsyncSession]


@dataclass
class CleanupResult:
    """一次清理任务结果。"""

    search_logs: int = 0
    ai_records: int = 0
    client_versions: int = 0
    batches: int = 0
    duration_ms: int = 0
    retention_days: int = 0
    ai_retention_days: int = 0
    client_retention_days: int = 0
    cutoff: str = ""

    @property
    def total(self) -> int:
        return self.search_logs + self.ai_records + self.client_versions

    def as_dict(self) -> dict[str, Any]:
        return {
            "search_logs": self.search_logs,
            "ai_records": self.ai_records,
            "client_versions": self.client_versions,
            "total": self.total,
            "batches": self.batches,
            "duration_ms": self.duration_ms,
            "retention_days": self.retention_days,
        }


def build_expired_ids_query(
    model,
    time_column,
    cutoff: datetime,
    *,
    extra_conditions: list | None = None,
    batch_size: int = 5000,
):
    """构造「过期 id」查询（纯函数便于单测断言 SQL 与批次）。"""
    stmt = select(model.id).where(time_column < cutoff)
    for condition in extra_conditions or []:
        stmt = stmt.where(condition)
    return stmt.order_by(time_column.asc()).limit(int(batch_size))


async def delete_expired_in_batches(
    session_factory: SessionFactory,
    model,
    time_column,
    cutoff: datetime,
    *,
    batch_size: int = 5000,
    max_batches: int = 200,
    extra_conditions: list | None = None,
) -> tuple[int, int]:
    """按批删除过期行，返回 (删除行数, 批次数)。"""
    deleted = 0
    batches = 0
    while batches < max_batches:
        async with session_factory() as session:
            ids = (
                await session.execute(
                    build_expired_ids_query(
                        model,
                        time_column,
                        cutoff,
                        extra_conditions=extra_conditions,
                        batch_size=batch_size,
                    )
                )
            ).scalars().all()
            if not ids:
                await session.rollback()
                break
            await session.execute(delete(model).where(model.id.in_(list(ids))))
            await session.commit()
        deleted += len(ids)
        batches += 1
        if len(ids) < batch_size:
            break
    return deleted, batches


async def cleanup_once(
    session_factory: SessionFactory,
    settings: Settings,
    *,
    now: datetime | None = None,
    retention_days: int | None = None,
    ai_retention_days: int | None = None,
    client_retention_days: int | None = None,
    batch_size: int | None = None,
    max_batches: int | None = None,
    actor: str = "log_cleanup_worker",
) -> CleanupResult:
    """执行一次清理：search_logs / 未审核 AI 记录 / 客户端心跳，并写审计。"""
    started = time.perf_counter()
    now = now or utcnow()
    retention_days = int(retention_days if retention_days is not None else settings.LOG_RETENTION_DAYS)
    ai_retention_days = int(
        ai_retention_days if ai_retention_days is not None else settings.AI_RECORD_RETENTION_DAYS
    )
    client_retention_days = int(
        client_retention_days
        if client_retention_days is not None
        else settings.CLIENT_REPORT_RETENTION_DAYS
    )
    batch_size = max(1, int(batch_size or settings.LOG_CLEANUP_BATCH_SIZE))
    max_batches = max(1, int(max_batches or settings.LOG_CLEANUP_MAX_BATCHES))

    search_cutoff = now - timedelta(days=max(1, retention_days))
    ai_cutoff = now - timedelta(days=max(1, ai_retention_days))
    client_cutoff = now - timedelta(days=max(1, client_retention_days))

    # 1) search_logs（保留天数按运行时设置）
    search_deleted, search_batches = await delete_expired_in_batches(
        session_factory,
        SearchLog,
        SearchLog.created_at,
        search_cutoff,
        batch_size=batch_size,
        max_batches=max_batches,
    )
    # 2) ai_fallback_records（只删未审核记录，已审核记录长期保留用于审计）
    ai_deleted, ai_batches = await delete_expired_in_batches(
        session_factory,
        AIFallbackRecord,
        AIFallbackRecord.created_at,
        ai_cutoff,
        batch_size=batch_size,
        max_batches=max_batches,
        extra_conditions=[AIFallbackRecord.status != "approved"],
    )
    # 3) client_versions（心跳保留）
    client_deleted = 0
    client_batches = 0
    while client_batches < max_batches:
        async with session_factory() as session:
            device_ids = (
                await session.execute(
                    select(ClientVersion.device_id)
                    .where(ClientVersion.last_seen < client_cutoff)
                    .order_by(ClientVersion.last_seen.asc())
                    .limit(batch_size)
                )
            ).scalars().all()
            if not device_ids:
                await session.rollback()
                break
            await session.execute(
                delete(ClientVersion).where(ClientVersion.device_id.in_(list(device_ids)))
            )
            await session.commit()
        client_deleted += len(device_ids)
        client_batches += 1
        if len(device_ids) < batch_size:
            break

    result = CleanupResult(
        search_logs=search_deleted,
        ai_records=ai_deleted,
        client_versions=client_deleted,
        batches=search_batches + ai_batches + client_batches,
        duration_ms=int((time.perf_counter() - started) * 1000),
        retention_days=retention_days,
        ai_retention_days=ai_retention_days,
        client_retention_days=client_retention_days,
        cutoff=to_local_iso(search_cutoff) or "",
    )

    # 审计（单独事务，即使清理失败也尽量记录）
    try:
        async with session_factory() as session:
            session.add(
                AuditEvent(
                    actor=actor,
                    action="cleanup_logs",
                    target="search_logs,ai_fallback_records,client_versions",
                    detail=result.as_dict(),
                    client_ip="",
                )
            )
            await session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.warning("写清理审计失败：%s", exc)

    logger.info(
        "日志清理完成 search_logs=%s ai_records=%s client_versions=%s batches=%s duration_ms=%s",
        search_deleted,
        ai_deleted,
        client_deleted,
        result.batches,
        result.duration_ms,
    )
    return result
