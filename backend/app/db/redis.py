"""Redis 客户端（缓存/限流/额度；连接失败不影响服务，按 fail-open 处理）。"""

from __future__ import annotations

from typing import Any

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger("redis")


def create_redis(settings: Settings) -> Any | None:
    """创建异步 Redis 客户端；未启用缓存或初始化失败返回 None。"""
    if not settings.CACHE_ENABLED:
        logger.info("缓存已关闭（CACHE_ENABLED=false）")
        return None
    try:
        from redis.asyncio import Redis

        client = Redis.from_url(
            settings.REDIS_URL,
            password=settings.REDIS_PASSWORD or None,
            max_connections=settings.REDIS_MAX_CONNECTIONS,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry_on_timeout=False,
        )
        return client
    except Exception as exc:  # noqa: BLE001
        logger.warning("Redis 客户端初始化失败，缓存/限流降级：%s", exc)
        return None


async def ping_redis(client: Any) -> bool:
    if client is None:
        return False
    try:
        return bool(await client.ping())
    except Exception:  # noqa: BLE001
        return False


async def close_redis(client: Any) -> None:
    if client is None:
        return
    try:
        close = getattr(client, "aclose", None) or getattr(client, "close", None)
        if close is not None:
            result = close()
            if hasattr(result, "__await__"):
                await result
    except Exception:  # noqa: BLE001
        pass
