"""单元测试：AI 客户端重试（指数退避+抖动）/主备切换、熔断器状态机。"""

from __future__ import annotations

import asyncio

import httpx

from app.services.ai.circuit import CircuitBreaker, CircuitState
from app.services.ai.client import AIClient
from tests.helpers import FakeAI, make_settings


def ai_settings(tmp_path, **overrides):
    defaults = {
        "AI_ENABLED": True,
        "AI_PRIMARY_BASE_URL": "http://ai.test/v1",
        "AI_PRIMARY_API_KEY": "test-key",
        "AI_PRIMARY_MODEL": "primary-model",
        "AI_MAX_RETRIES": 2,
    }
    defaults.update(overrides)
    return make_settings(tmp_path, defaults)


def _messages():
    return [{"role": "user", "content": "惠普 M706 报 59"}]


async def test_retry_with_backoff_then_success(tmp_path):
    fake = FakeAI()
    counters = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        counters["calls"] += 1
        if counters["calls"] == 1:
            return httpx.Response(500, json={"error": "upstream boom"})
        return fake._handle(request)

    client = AIClient(ai_settings(tmp_path), transport=httpx.MockTransport(handler))
    result = await client.generate_for_model(
        client.model_configs[0], _messages(), sleep=lambda _delay: asyncio.sleep(0)
    )
    assert result.ok is True
    assert result.attempts == 2
    assert result.model_name == "primary-model"
    assert result.content
    await client.close()


async def test_timeout_retries_then_fails(tmp_path):
    fake = FakeAI()
    fake.mode = "timeout"
    client = AIClient(
        ai_settings(tmp_path, AI_MAX_RETRIES=1), transport=fake.transport()
    )
    result = await client.generate_for_model(
        client.model_configs[0], _messages(), sleep=lambda _delay: asyncio.sleep(0)
    )
    assert result.ok is False
    assert result.attempts == 2
    assert "超时" in result.error
    assert len(fake.calls) == 2
    await client.close()


async def test_backup_model_fallback_after_primary_failures(tmp_path):
    fake = FakeAI()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "backup.test":
            return fake._handle(request)
        return httpx.Response(500, json={"error": "primary down"})

    settings = ai_settings(
        tmp_path,
        AI_MAX_RETRIES=0,
        AI_BACKUP_BASE_URL="http://backup.test/v1",
        AI_BACKUP_API_KEY="backup-key",
        AI_BACKUP_MODEL="backup-model",
    )
    client = AIClient(settings, transport=httpx.MockTransport(handler))
    result = await client.generate(_messages(), sleep=lambda _delay: asyncio.sleep(0))
    assert result.ok is True
    assert result.model_name == "backup-model"
    await client.close()


def test_circuit_breaker_closed_open_half_open():
    clock = {"now": 1000.0}
    breaker = CircuitBreaker(
        "primary", failure_threshold=2, recovery_seconds=60, clock=lambda: clock["now"]
    )
    assert breaker.state is CircuitState.CLOSED
    assert breaker.allow_request() is True

    breaker.record_failure("第一次失败")
    assert breaker.state is CircuitState.CLOSED

    breaker.record_failure("第二次失败")
    assert breaker.state is CircuitState.OPEN
    assert breaker.allow_request() is False

    # 恢复窗口后半开，只放行一个探测
    clock["now"] += 61
    assert breaker.state is CircuitState.HALF_OPEN
    assert breaker.allow_request() is True
    assert breaker.allow_request() is False

    breaker.record_success()
    assert breaker.state is CircuitState.CLOSED
    assert breaker.failures == 0
    assert breaker.allow_request() is True


def test_circuit_breaker_half_open_failure_reopens():
    clock = {"now": 0.0}
    breaker = CircuitBreaker(
        "primary", failure_threshold=1, recovery_seconds=10, clock=lambda: clock["now"]
    )
    breaker.record_failure("fail")
    assert breaker.state is CircuitState.OPEN

    clock["now"] += 11
    assert breaker.allow_request() is True
    assert breaker.state is CircuitState.HALF_OPEN

    breaker.record_failure("探测失败")
    assert breaker.state is CircuitState.OPEN
    assert breaker.allow_request() is False

    clock["now"] += 11
    assert breaker.allow_request() is True

    snapshot = breaker.snapshot()
    assert snapshot["state"] in ("half_open", "closed")
    assert snapshot["threshold"] == 1
