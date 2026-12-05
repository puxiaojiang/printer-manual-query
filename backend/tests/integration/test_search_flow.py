"""联调：搜索编排链路（旧引擎命中 / PG 命中 / 缓存命中 / AI 兜底 / 熔断 / 限流 / 鉴权 / 埋点）。"""

from __future__ import annotations

import json

from app.db.models import AIFallbackRecord, ClientVersion, SearchLog
from tests.helpers import CONTRACT_PATH, seed_fault_card

AI_SETTINGS = {
    "AI_ENABLED": True,
    "AI_PRIMARY_BASE_URL": "http://ai.test/v1",
    "AI_PRIMARY_API_KEY": "test-key",
    "AI_PRIMARY_MODEL": "test-primary",
}


# --------------------------------------------------------------------------- 旧引擎
async def test_legacy_hit_preserves_contract_and_generates_fault_card(app_env):
    env = await app_env(LEGACY_SEARCH_ENABLED=True)
    token = await env.device_token()

    response = await env.search(token, "m1136 定影拆装")
    assert response.status_code == 200, response.text
    data = response.json()

    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    # 旧字段一个不少、值不变（唯一改动是追加字段）
    for key, value in contract.items():
        assert key in data, f"缺少旧字段 {key}"
        assert data[key] == value, f"旧字段 {key} 被修改"

    assert data["source"] == "database"
    assert data["source_detail"] == "legacy"
    assert data["request_id"]
    card = data["fault_card"]
    assert card["manual_id"] == 852
    assert card["page_no"] == 99
    assert card["source"] == "legacy_page"
    assert card["review_status"] == "approved"
    assert len(card["steps"]) == 6
    assert env.legacy.search_calls == 1


async def test_pg_hit_does_not_call_legacy_or_ai(app_env):
    env = await app_env(LEGACY_SEARCH_ENABLED=True, **AI_SETTINGS)
    await seed_fault_card(env)
    token = await env.device_token()

    data = (await env.search(token, "惠普 M706 报 59")).json()
    assert data["source"] == "database"
    assert data["source_detail"] == "pg_fault"
    assert data["fault_card"]["fault_summary"].startswith("代码 59")
    assert env.legacy.search_calls == 0
    assert len(env.ai.calls) == 0


async def test_legacy_unavailable_degrades_and_negative_cache(app_env):
    env = await app_env(LEGACY_SEARCH_ENABLED=True)
    env.legacy.search_ok = False
    token = await env.device_token()

    first = await env.search(token, "惠普 M706 报 59")
    assert first.status_code == 200
    data = first.json()
    assert data["ok"] is True
    assert data["source"] == "none"
    assert data["summary"] == "暂无相关资料"
    assert data["count"] == 0
    assert data["fault_card"]["source"] == "none"
    assert data["ai_fallback"] is False
    assert env.app.state.legacy.degraded is True

    second = (await env.search(token, "惠普 M706 报 59")).json()
    assert second["source"] == "cache"
    assert second["cached"] is True
    assert second["count"] == 0


# --------------------------------------------------------------------------- AI 兜底
async def test_ai_fallback_success_pending_record_and_short_ttl_cache(app_env):
    env = await app_env(**AI_SETTINGS)
    token = await env.device_token()

    data = (await env.search(token, "惠普 M706 报 59")).json()
    assert data["source"] == "ai_fallback"
    assert data["source_detail"] == "ai_primary"
    assert data["ai_fallback"] is True
    assert data["ai"]["attempted"] is True
    assert data["ai"]["ok"] is True
    assert data["ai_note"]
    assert data["cache_ttl_seconds"] == 600
    card = data["fault_card"]
    assert card["review_status"] == "pending"
    assert card["source"] == "ai_fallback"
    assert len(card["steps"]) == 3
    assert card["title"] == "59 定影器故障"

    records = await env.fetch_all(AIFallbackRecord)
    assert len(records) == 1
    assert records[0].status == "pending"
    assert records[0].request_query == "惠普 M706 报 59"
    assert records[0].payload["steps"][0].startswith("断电")

    second = (await env.search(token, "惠普 M706 报 59")).json()
    assert second["source"] == "cache"
    assert second["cached"] is True
    assert second["cache_ttl_seconds"] > 0
    assert second["fault_card"]["review_status"] == "pending"
    # 缓存命中不重复调用模型
    assert len(env.ai.calls) == 1


async def test_ai_timeout_returns_placeholder_and_no_cache(app_env):
    env = await app_env(**AI_SETTINGS)
    env.ai.mode = "timeout"
    token = await env.device_token()

    first = await env.search(token, "惠普 M706 报 59")
    assert first.status_code == 200
    data = first.json()
    assert data["ok"] is True
    assert data["source"] == "ai_failed"
    assert data["summary"] == "暂无相关资料"
    assert data["count"] == 0
    assert data["ai_fallback"] is True
    assert data["ai"]["attempted"] is True
    assert data["ai"]["ok"] is False
    assert data["fault_card"]["source"] == "none"

    # ai_failed 不写缓存 → 第二次仍走 AI
    second = (await env.search(token, "惠普 M706 报 59")).json()
    assert second["source"] == "ai_failed"
    assert len(env.ai.calls) == 2
    assert await env.count(AIFallbackRecord) == 0


async def test_ai_hallucination_filtered_and_degrades(app_env):
    env = await app_env(**AI_SETTINGS)
    env.ai.mode = "hallucination"
    token = await env.device_token()

    data = (await env.search(token, "惠普 M706 报 59")).json()
    assert data["source"] == "ai_failed"
    assert "品牌" in data["ai"]["error"]
    assert data["fault_card"]["source"] == "none"
    assert await env.count(AIFallbackRecord) == 0


async def test_ai_circuit_open_skips_model_calls(app_env):
    env = await app_env(
        AI_CIRCUIT_FAILURE_THRESHOLD=1,
        AI_CIRCUIT_RECOVERY_SECONDS=600,
        **AI_SETTINGS,
    )
    env.ai.mode = "http500"
    token = await env.device_token()

    first = (await env.search(token, "惠普 M706 报 59")).json()
    assert first["source"] == "ai_failed"
    assert len(env.ai.calls) == 1
    assert env.app.state.ai.health()["circuits"]["primary"]["state"] == "open"

    second = (await env.search(token, "惠普 M706 报 59")).json()
    assert second["source"] == "ai_failed"
    assert second["ai"]["reason"] == "circuit_open"
    # 熔断后不再调用模型
    assert len(env.ai.calls) == 1


# --------------------------------------------------------------------------- 限流/鉴权/参数
async def test_search_rate_limit_429_matches_legacy_shape(app_env):
    env = await app_env(
        RATE_LIMIT_SEARCH_PER_MINUTE=1,
        RATE_LIMIT_BURST=1,
        RATE_LIMIT_IP_PER_MINUTE=1000,
    )
    token = await env.device_token()

    first = await env.search(token, "惠普 M706 报 59")
    assert first.status_code == 200

    second = await env.search(token, "惠普 M706 报 59")
    assert second.status_code == 429
    body = second.json()
    assert body["ok"] is False
    assert body["code"] == "rate_limited"
    assert body["throttled"] is True
    assert body["retry_after"] >= 1
    assert body["request_id"]
    assert second.headers["Retry-After"] == str(body["retry_after"])

    logs = await env.fetch_all(SearchLog)
    throttled = [item for item in logs if item.throttled]
    assert len(throttled) == 1
    assert throttled[0].success is True  # 口径：429 不是接口 5xx 异常
    assert throttled[0].throttle_reason == "device"


async def test_device_auth_and_legacy_login_proxy(app_env):
    env = await app_env()

    bad_key = await env.client.post(
        "/api/v2/auth/device",
        json={"device_id": "dev-x"},
        headers={"X-App-Key": "wrong-key"},
    )
    assert bad_key.status_code == 401

    login = await env.client.post(
        "/api/v2/auth/login",
        json={
            "username": "tech01",
            "password": "pw123",
            "device": {"device_id": "and-1", "app_version": "2.0.0", "platform": "android"},
        },
    )
    assert login.status_code == 200, login.text
    payload = login.json()
    assert payload["token_type"] == "Bearer"
    assert payload["expires_in"] == 3600
    assert payload["user"]["username"] == "tech01"
    assert payload["user"]["display_name"] == "测试用户"
    assert env.legacy.login_calls == 1

    me = await env.client.get("/api/v2/auth/me", headers=env.bearer(payload["token"]))
    assert me.json()["user"]["username"] == "tech01"

    refreshed = await env.client.post(
        "/api/v2/auth/refresh", headers=env.bearer(payload["token"])
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["token"]

    invalid = await env.client.get("/api/v2/auth/me", headers=env.bearer("not-a-token"))
    assert invalid.status_code == 401

    env.legacy.login_ok = False
    wrong = await env.client.post(
        "/api/v2/auth/login", json={"username": "tech01", "password": "bad"}
    )
    assert wrong.status_code == 401


async def test_search_get_endpoint_and_validation(app_env):
    env = await app_env()
    token = await env.device_token()
    headers = {**env.bearer(token), "X-Device-Id": "dev-get", "X-App-Version": "2.0.0"}

    ok = await env.client.get("/api/v2/search", params={"q": "惠普 M706 报 59", "limit": 10}, headers=headers)
    assert ok.status_code == 200
    assert ok.json()["ok"] is True

    too_long = await env.client.get("/api/v2/search", params={"q": "定" * 200}, headers=headers)
    assert too_long.status_code == 422

    bad_limit = await env.client.get("/api/v2/search", params={"q": "定影", "limit": 100}, headers=headers)
    assert bad_limit.status_code == 422


# --------------------------------------------------------------------------- 埋点（本地命中）
async def test_telemetry_local_hit_recorded(app_env):
    env = await app_env()
    token = await env.device_token()
    events = {
        "events": [
            {
                "type": "search",
                "source": "local",
                "query": "m1136 定影拆装",
                "elapsed_ms": 12,
                "success": True,
                "app_version": "2.0.0",
                "offline_version": "20261202.1",
            },
            {
                "type": "search",
                "source": "local",
                "query": "惠普 M706 报 59",
                "elapsed_ms": 9,
                "success": True,
                "app_version": "2.0.0",
                "offline_version": "20261202.1",
            },
        ]
    }
    response = await env.client.post(
        "/api/v2/telemetry", json=events, headers=env.bearer(token)
    )
    assert response.status_code == 200
    assert response.json()["accepted"] == 2

    logs = await env.fetch_all(SearchLog)
    local_logs = [item for item in logs if item.source == "local"]
    assert len(local_logs) == 2
    assert all(item.elapsed_ms in (9, 12) for item in local_logs)

    clients = await env.fetch_all(ClientVersion)
    assert len(clients) == 1
    assert clients[0].device_id == "dev-001"
    assert clients[0].offline_version == "20261202.1"

    await env.admin_login()
    monitor = await env.client.get("/api/v1/admin/monitor/logs", params={"source": "local"})
    assert monitor.status_code == 200
    assert monitor.json()["total"] == 2
