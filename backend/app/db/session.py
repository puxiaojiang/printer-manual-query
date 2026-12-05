"""数据库引擎与会话（async engine / async_sessionmaker）。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.logging import get_logger
from app.db import models as _models  # noqa: F401  # 触发模型注册（create_all 需要）
from app.db.base import Base

logger = get_logger("db")


def make_engine(settings: Settings) -> AsyncEngine:
    """按连接串创建异步引擎：SQLite 测试、PostgreSQL 生产。"""
    url = settings.DATABASE_URL
    kwargs: dict = {"echo": settings.DB_ECHO}
    if url.startswith("sqlite"):
        # SQLite 测试/单机场景，不做连接池参数
        kwargs["pool_pre_ping"] = False
    else:
        kwargs.update(
            pool_pre_ping=True,
            pool_size=settings.DB_POOL_SIZE,
            max_overflow=settings.DB_MAX_OVERFLOW,
            pool_timeout=settings.DB_POOL_TIMEOUT,
            pool_recycle=settings.DB_POOL_RECYCLE,
        )
    logger.info("初始化数据库引擎：%s", url.split("@")[-1] if "@" in url else url)
    return create_async_engine(url, **kwargs)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def init_db(engine: AsyncEngine) -> None:
    """create_all 建表（幂等；测试环境 sqlite 也能建表）。"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def dispose_engine(engine: AsyncEngine) -> None:
    await engine.dispose()
