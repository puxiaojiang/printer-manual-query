"""单元测试：日志清理 SQL/分批删除/已审核 AI 记录保留/审计。"""

from __future__ import annotations

import itertools
from datetime import timedelta

import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.dialects import sqlite
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.utils import utcnow
from app.db.base import Base
from app.db.models import AIFallbackRecord, AuditEvent, ClientVersion, SearchLog
from app.services.log_cleanup import (
    build_expired_ids_query,
    cleanup_once,
    delete_expired_in_batches,
)
from tests.helpers import make_settings

_counter = itertools.count(1)


@pytest_asyncio.fixture
async def cleanup_env(tmp_path):
    engines = []

    async def _make(**overrides):
        index = next(_counter)
        db_dir = tmp_path / f"cleanup-db-{index}"
        db_dir.mkdir(parents=True, exist_ok=True)
        settings = make_settings(db_dir, **overrides)
        engine = create_async_engine(settings.DATABASE_URL)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        engines.append(engine)
        return settings, async_sessionmaker(engine, expire_on_commit=False)

    yield _make
    for engine in reversed(engines):
        await engine.dispose()


def _log(created_at) -> SearchLog:
    return SearchLog(
        request_id="req_test",
        device_id="dev-1",
        query="惠普 M706 报 59",
        normalized_query="惠普 m706 报 59",
        source="database",
        success=True,
        elapsed_ms=100,
        created_at=created_at,
    )


def _ai_record(created_at, status="pending") -> AIFallbackRecord:
    return AIFallbackRecord(
        request_query="惠普 M706 报 59",
        normalized_query="惠普 m706 报 59",
        status=status,
        payload={},
        created_at=created_at,
    )


def _client(last_seen) -> ClientVersion:
    return ClientVersion(
        device_id=f"dev-{last_seen.timestamp()}",
        app_version="2.0.0",
        last_seen=last_seen,
        first_seen=last_seen,
    )


async def test_cleanup_batches_and_retention(cleanup_env):
    settings, sessionmaker = await cleanup_env()
    now = utcnow()
    old = now - timedelta(days=45)
    recent = now - timedelta(days=1)
    async with sessionmaker() as db:
        for _ in range(5):
            db.add(_log(old))
        for _ in range(2):
            db.add(_log(recent))
        db.add(_ai_record(now - timedelta(days=200), status="pending"))  # 超过 180 天且未审核 → 删除
        db.add(_ai_record(now - timedelta(days=200), status="approved"))  # 已审核保留
        db.add(_ai_record(old, status="pending"))  # 45 天 < 180 天保留
        db.add(_ai_record(recent, status="pending"))  # 未过期保留
        db.add(_client(now - timedelta(days=200)))  # 应删除
        db.add(_client(now - timedelta(days=1)))  # 保留
        await db.commit()

    result = await cleanup_once(
        sessionmaker,
        settings,
        now=now,
        retention_days=30,
        ai_retention_days=180,
        client_retention_days=90,
        batch_size=2,
        max_batches=10,
    )
    assert result.search_logs == 5
    assert result.ai_records == 1
    assert result.client_versions == 1
    assert result.total == 7
    assert result.batches >= 3  # search 5 行按批 2 → 3 批

    async with sessionmaker() as db:
        logs = int((await db.execute(select(func.count()).select_from(SearchLog))).scalar_one())
        ai_pending = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(AIFallbackRecord)
                    .where(AIFallbackRecord.status == "pending")
                )
            ).scalar_one()
        )
        ai_approved = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(AIFallbackRecord)
                    .where(AIFallbackRecord.status == "approved")
                )
            ).scalar_one()
        )
        clients = int((await db.execute(select(func.count()).select_from(ClientVersion))).scalar_one())
        audits = (await db.execute(select(AuditEvent).where(AuditEvent.action == "cleanup_logs"))).scalars().all()
    assert logs == 2
    assert ai_pending == 2
    assert ai_approved == 1
    assert clients == 1
    assert len(audits) == 1
    assert audits[0].detail["search_logs"] == 5
    assert audits[0].detail["total"] == 7


async def test_delete_expired_in_batches_stops_at_max_batches(cleanup_env):
    settings, sessionmaker = await cleanup_env()
    now = utcnow()
    old = now - timedelta(days=60)
    async with sessionmaker() as db:
        for _ in range(5):
            db.add(_log(old))
        await db.commit()

    deleted, batches = await delete_expired_in_batches(
        sessionmaker,
        SearchLog,
        SearchLog.created_at,
        now - timedelta(days=30),
        batch_size=2,
        max_batches=1,
    )
    assert deleted == 2
    assert batches == 1

    async with sessionmaker() as db:
        remaining = int((await db.execute(select(func.count()).select_from(SearchLog))).scalar_one())
    assert remaining == 3


def test_expired_ids_query_sql_shape():
    cutoff = utcnow() - timedelta(days=30)
    stmt = build_expired_ids_query(SearchLog, SearchLog.created_at, cutoff, batch_size=5000)
    sql = str(stmt.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
    upper = sql.upper()
    assert "FROM SEARCH_LOGS" in upper
    assert "ORDER BY" in upper
    assert "LIMIT 5000" in upper
    assert "CREATED_AT <" in upper
