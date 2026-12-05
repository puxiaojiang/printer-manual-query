"""pytest 公共 fixture：应用环境工厂（每个测试独立 sqlite/fakeredis/假外部服务）。"""

from __future__ import annotations

import itertools
from pathlib import Path

import httpx
import pytest_asyncio
from asgi_lifespan import LifespanManager
from fakeredis.aioredis import FakeRedis

from app.main import create_app
from tests.helpers import AppEnv, FakeAI, FakeLegacy, make_settings

_counter = itertools.count(1)


@pytest_asyncio.fixture
async def app_env(tmp_path: Path):
    """返回工厂：`env = await app_env(**settings_overrides)`。"""
    created: list[AppEnv] = []

    async def _factory(**overrides) -> AppEnv:
        index = next(_counter)
        db_dir = tmp_path / f"app-{index}"
        db_dir.mkdir(parents=True, exist_ok=True)
        settings = make_settings(db_dir, overrides)
        fake_redis = FakeRedis(decode_responses=True)
        legacy = FakeLegacy()
        ai = FakeAI()
        app = create_app(
            settings,
            redis_client=fake_redis,
            legacy_transport=legacy.transport(),
            admin_legacy_transport=legacy.transport(),
            ai_transport=ai.transport(),
        )
        manager = LifespanManager(app)
        await manager.__aenter__()
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        )
        env = AppEnv(
            settings=settings,
            app=app,
            client=client,
            redis=fake_redis,
            legacy=legacy,
            ai=ai,
            manager=manager,
        )
        created.append(env)
        return env

    yield _factory
    for env in reversed(created):
        try:
            await env.client.aclose()
        except Exception:  # noqa: BLE001
            pass
        try:
            await env.manager.__aexit__(None, None, None)
        except Exception:  # noqa: BLE001
            pass
        try:
            await env.redis.aclose()
        except Exception:  # noqa: BLE001
            pass
