"""程序级优化回归（不涉及数据库结构变更）。

覆盖：AI 总预算、旧引擎熔断快速失败、缓存 pipeline 计数、生产默认密钥自检。
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from asgi_lifespan import LifespanManager

from app.core.config import Settings
from app.main import create_app
from app.services.ai.service import AIService
from app.services.cache_service import CacheService
from app.services.legacy_client import LegacyClient, LegacyUnavailable
from tests.helpers import FakeLegacy, make_settings


class _SlowAIClient:
    """慢模型客户端：用于验证总预算会中止主/备循环。"""

    def __init__(self) -> None:
        self.model_configs = [SimpleNamespace(label="primary", name="slow-model")]
        self.calls = 0

    async def generate_for_model(self, model, messages):
        self.calls += 1
        await asyncio.sleep(5)
        raise AssertionError("total budget should cancel before this returns")


@pytest.mark.asyncio
async def test_ai_total_budget_cancels_models(tmp_path) -> None:
    settings = make_settings(
        tmp_path,
        AI_ENABLED=True,
        AI_PRIMARY_BASE_URL="http://ai.test/v1",
        AI_PRIMARY_API_KEY="test-key",
        AI_PRIMARY_MODEL="slow-model",
        AI_TOTAL_BUDGET_SECONDS=0.15,
        AI_MAX_RETRIES=2,
    )
    cache = CacheService(settings, None)
    client = _SlowAIClient()
    service = AIService(settings, client, cache)
    started = time.perf_counter()
    result = await service.generate(None, query="定影器报 59", request_id="test")
    elapsed = time.perf_counter() - started
    assert result.attempted is True
    assert result.ok is False
    assert result.reason == "ai_timeout"
    assert "预算" in result.error
    assert elapsed < 2.0, f"AI 总预算未生效，耗时 {elapsed:.2f}s"


@pytest.mark.asyncio
async def test_legacy_circuit_fast_fail(tmp_path) -> None:
    settings = make_settings(
        tmp_path,
        LEGACY_TIMEOUT_SECONDS=0.3,
        LEGACY_FAST_FAIL_ENABLED=True,
        LEGACY_CIRCUIT_FAILURE_THRESHOLD=1,
        LEGACY_CIRCUIT_RECOVERY_SECONDS=60,
    )
    fake = FakeLegacy()
    fake.fail_network = True
    client = LegacyClient(
        settings,
        username="svc",
        password="svc-pass",
        transport=fake.transport(),
        timeout_seconds=0.3,
    )
    with pytest.raises(LegacyUnavailable):
        await client.search("m1136 定影拆装")
    assert client.circuit_open is True
    login_calls = fake.login_calls
    started = time.perf_counter()
    with pytest.raises(LegacyUnavailable):
        await client.search("m1136 定影拆装")
    elapsed = time.perf_counter() - started
    assert elapsed < 0.15, f"熔断后仍等待了 {elapsed:.3f}s"
    assert fake.login_calls == login_calls, "熔断期间不应再发起旧引擎连接"
    await client.close()


@pytest.mark.asyncio
async def test_cache_pipeline_hit_miss_counters(tmp_path) -> None:
    from fakeredis.aioredis import FakeRedis

    settings = make_settings(tmp_path)
    redis = FakeRedis(decode_responses=True)
    cache = CacheService(settings, redis)
    await cache.set_json("mh:v2:search:unit", {"ok": True}, ttl_seconds=30)
    value, ttl = await cache.get_json("mh:v2:search:unit")
    assert value == {"ok": True}
    assert ttl >= 0
    hits = int(await redis.get("mh:v2:cache:stat:hits") or 0)
    misses = int(await redis.get("mh:v2:cache:stat:misses") or 0)
    assert (hits, misses) == (1, 0), f"命中计数错误 hits={hits} misses={misses}"

    value, _ttl = await cache.get_json("mh:v2:search:missing")
    assert value is None
    hits = int(await redis.get("mh:v2:cache:stat:hits") or 0)
    misses = int(await redis.get("mh:v2:cache:stat:misses") or 0)
    # 第一次命中的 hit 保留；第二次未命中的 +hit 已被修正回滚，只剩 miss+1
    assert (hits, misses) == (1, 1), f"未命中计数错误 hits={hits} misses={misses}"
    await redis.aclose()


@pytest.mark.asyncio
async def test_cache_prune_index_removes_dead_entries(tmp_path) -> None:
    from fakeredis.aioredis import FakeRedis

    settings = make_settings(tmp_path)
    redis = FakeRedis(decode_responses=True)
    cache = CacheService(settings, redis)
    await cache.set_json(
        "mh:v2:search:a", {"ok": True}, ttl_seconds=30, meta={"query": "a"}
    )
    await cache.set_json(
        "mh:v2:search:b", {"ok": True}, ttl_seconds=30, meta={"query": "b"}
    )
    await redis.delete("mh:v2:search:a")  # 模拟 TTL 到期，索引条目残留
    removed = await cache.prune_index()
    assert removed == 1
    index = await redis.hgetall(cache.index_key)
    assert "mh:v2:search:a" not in index
    assert "mh:v2:search:b" in index
    await redis.aclose()


@pytest.mark.asyncio
async def test_production_rejects_default_secrets(tmp_path) -> None:
    settings = make_settings(
        tmp_path,
        APP_ENV="production",
        AUTH_SECRET="dev-insecure-auth-secret-change-me",
        APP_API_KEY="dev-app-key-change-me",
        OFFLINE_SIGN_KEY="dev-insecure-offline-sign-key-change-me",
    )
    app = create_app(settings)
    with pytest.raises(RuntimeError) as exc_info:
        async with LifespanManager(app):
            pass
    assert "生产配置不安全" in str(exc_info.value)


@pytest.mark.asyncio
async def test_production_accepts_real_secrets(tmp_path) -> None:
    settings = make_settings(
        tmp_path,
        APP_ENV="production",
        AUTH_SECRET="a" * 64,
        APP_API_KEY="b" * 48,
        OFFLINE_SIGN_KEY="c" * 64,
    )
    # 仅验证自检函数本身，不启动完整应用（sqlite create_all 与本用例无关）
    from app.main import _validate_production_settings

    _validate_production_settings(settings)  # 不应抛异常
    assert isinstance(settings, Settings)
