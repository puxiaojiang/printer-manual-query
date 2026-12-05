"""单元测试：Redis 令牌桶限流 / 缓存 TTL 与失效 / Redis 故障 fail-open。"""

from __future__ import annotations

from fakeredis.aioredis import FakeRedis

from app.core.rate_limit import RateLimiter
from app.services.cache_service import TTL_AI, TTL_NEGATIVE, TTL_STABLE, CacheService
from tests.helpers import make_settings


class BrokenRedis:
    """所有操作都抛异常的 Redis（验证 fail-open）。"""

    def pipeline(self, *args, **kwargs):
        raise RuntimeError("redis down")

    def __getattr__(self, name):
        async def _fail(*args, **kwargs):
            raise RuntimeError("redis down")

        return _fail


# --------------------------------------------------------------------------- 限流
async def test_token_bucket_allows_then_blocks(tmp_path):
    settings = make_settings(
        tmp_path,
        RATE_LIMIT_SEARCH_PER_MINUTE=2,
        RATE_LIMIT_IP_PER_MINUTE=1000,
        RATE_LIMIT_BURST=2,
    )
    redis = FakeRedis(decode_responses=True)
    limiter = RateLimiter(settings, redis)
    assert (await limiter.check_search("dev-1", "127.0.0.1")).allowed is True
    assert (await limiter.check_search("dev-1", "127.0.0.1")).allowed is True
    denied = await limiter.check_search("dev-1", "127.0.0.1")
    assert denied.allowed is False
    assert denied.retry_after >= 1
    assert denied.reason == "device"
    await redis.aclose()


async def test_ip_limit_applies_after_device_limit(tmp_path):
    settings = make_settings(
        tmp_path,
        RATE_LIMIT_SEARCH_PER_MINUTE=100,
        RATE_LIMIT_IP_PER_MINUTE=1,
        RATE_LIMIT_BURST=1,
    )
    redis = FakeRedis(decode_responses=True)
    limiter = RateLimiter(settings, redis)
    first = await limiter.check_search("dev-a", "10.0.0.1")
    assert first.allowed is True
    second = await limiter.check_search("dev-b", "10.0.0.1")
    assert second.allowed is False
    assert second.reason == "ip"
    await redis.aclose()


async def test_rate_limit_fail_open_when_redis_down(tmp_path):
    settings = make_settings(tmp_path)
    limiter = RateLimiter(settings, BrokenRedis())
    decision = await limiter.check_search("dev-1", "127.0.0.1")
    assert decision.allowed is True
    assert decision.degraded is True

    strict_settings = make_settings(tmp_path, RATE_LIMIT_FAIL_OPEN=False)
    strict_limiter = RateLimiter(strict_settings, BrokenRedis())
    denied = await strict_limiter.check_search("dev-1", "127.0.0.1")
    assert denied.allowed is False


# --------------------------------------------------------------------------- 缓存
async def test_cache_ttl_policy_and_key_version(tmp_path):
    settings = make_settings(
        tmp_path,
        CACHE_TTL_STABLE=3600,
        CACHE_TTL_AI=600,
        CACHE_TTL_NEGATIVE=60,
    )
    redis = FakeRedis(decode_responses=True)
    cache = CacheService(settings, redis)

    key = cache.key_for_search("惠普 M706 报 59", 24)
    # 归一化：空白/大小写不影响键
    assert cache.key_for_search("  惠普   M706   报 59 ", 24) == key
    # 数据版本不同 → 键不同（避免库更新后稳定缓存长期不失效）
    assert cache.key_for_search("惠普 M706 报 59", 24, "lib-v2") != key
    # limit 不同 → 键不同
    assert cache.key_for_search("惠普 M706 报 59", 10) != key

    assert cache.ttl_for(TTL_STABLE) == 3600
    assert cache.ttl_for(TTL_AI) == 600
    assert cache.ttl_for(TTL_NEGATIVE) == 60

    assert await cache.set_json(
        key,
        {"ok": True, "count": 1, "fault_card": {"title": "59 定影器故障"}},
        ttl_seconds=3600,
        meta={"query": "惠普 m706 报 59", "brand": "惠普", "model": "M706", "code": "59"},
    )
    assert await redis.ttl(key) == 3600

    value, remaining = await cache.get_json(key)
    assert value["count"] == 1
    assert remaining > 0

    stats = await cache.stats()
    assert stats["hits"] == 1
    assert stats["keys"] >= 1
    assert stats["ttl_policy"]["stable"] == 3600
    await redis.aclose()


async def test_cache_invalidate_by_query_brand_model_code(tmp_path):
    settings = make_settings(tmp_path)
    redis = FakeRedis(decode_responses=True)
    cache = CacheService(settings, redis)

    key_hp = cache.key_for_search("惠普 M706 报 59", 24)
    key_canon = cache.key_for_search("佳能 MF113 报 E001", 24)
    await cache.set_json(
        key_hp,
        {"count": 1},
        ttl_seconds=100,
        meta={"query": "惠普 m706 报 59", "brand": "惠普", "model": "M706", "code": "59"},
    )
    await cache.set_json(
        key_canon,
        {"count": 1},
        ttl_seconds=100,
        meta={"query": "佳能 mf113 报 e001", "brand": "佳能", "model": "MF113", "code": "E001"},
    )

    deleted = await cache.invalidate(brand="惠普")
    assert len(deleted) == 1
    assert key_hp in deleted
    assert await redis.get(key_hp) is None
    assert await redis.get(key_canon) is not None

    # code 归一化：E-001 == E001
    deleted_code = await cache.invalidate(code="E-001")
    assert deleted_code == [key_canon]

    # query 精确/包含匹配
    key2 = cache.key_for_search("兄弟 7080 卡纸", 24)
    await cache.set_json(key2, {"count": 1}, ttl_seconds=100, meta={"query": "兄弟 7080 卡纸", "brand": "兄弟"})
    assert await cache.invalidate(query="兄弟 7080 卡纸") == [key2]

    # all=True 清空
    key3 = cache.key_for_search("爱普生 L3153 报错", 24)
    await cache.set_json(key3, {"count": 0}, ttl_seconds=100, meta={"query": "爱普生 l3153 报错"})
    cleared = await cache.clear()
    assert key3 in cleared
    await redis.aclose()


async def test_cache_fail_open_when_redis_down(tmp_path):
    settings = make_settings(tmp_path)
    cache = CacheService(settings, BrokenRedis())
    value, remaining = await cache.get_json("any-key")
    assert value is None and remaining == 0
    assert await cache.set_json("any-key", {"count": 1}, ttl_seconds=10) is False
    assert await cache.invalidate(brand="惠普") == []
    stats = await cache.stats()
    assert stats["hits"] == 0
    assert stats["degraded"] is True
