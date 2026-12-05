"""冒烟联调：健康检查 / 管理员登录 / 设备 Token / PG 命中与缓存命中。"""

from __future__ import annotations

from tests.helpers import seed_fault_card


async def test_healthz_readyz_metrics(app_env):
    env = await app_env()
    healthz = await env.client.get("/healthz")
    assert healthz.status_code == 200
    body = healthz.json()
    assert body["ok"] is True
    assert body["service"] == "manual-query-v2-backend"
    assert "uptime_s" in body

    readyz = await env.client.get("/readyz")
    assert readyz.status_code == 200
    ready = readyz.json()
    assert ready["ok"] is True
    assert ready["dependencies"]["postgres"]["ok"] is True
    assert ready["dependencies"]["redis"]["ok"] is True

    metrics = await env.client.get("/metrics")
    assert metrics.status_code == 200
    assert "mh_requests_total" in metrics.text


async def test_admin_login_me_logout(app_env):
    env = await app_env()
    wrong = await env.admin_login(password="wrong-password")
    assert wrong.status_code == 401
    assert wrong.json()["ok"] is False
    assert wrong.json()["code"] == "auth_required"
    assert wrong.json()["request_id"]

    unauthorized = await env.client.get("/api/v1/admin/fault-cards")
    assert unauthorized.status_code == 401

    login = await env.admin_login()
    assert login.status_code == 200
    assert login.json()["user"]["username"] == "admin"
    assert env.settings.ADMIN_COOKIE_NAME in env.client.cookies

    me = await env.client.get("/api/v1/admin/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["role"] == "admin"

    logout = await env.client.post("/api/v1/admin/auth/logout")
    assert logout.status_code == 200
    after = await env.client.get("/api/v1/admin/auth/me")
    assert after.status_code == 401


async def test_device_token_and_pg_search(app_env):
    env = await app_env()
    card = await seed_fault_card(env)

    token = await env.device_token()
    me = await env.client.get("/api/v2/auth/me", headers=env.bearer(token))
    assert me.status_code == 200
    assert me.json()["device_id"] == "dev-001"

    response = await env.search(token, "惠普 M706 报 59")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["ok"] is True
    assert data["source"] == "database"
    assert data["source_detail"] == "pg_fault"
    assert data["cached"] is False
    assert data["count"] == 1
    assert data["fault_card"]["review_status"] == "approved"
    assert data["fault_card"]["fault_summary"] == card.fault_summary
    assert data["fault_card"]["brand"] == "惠普"
    assert data["cache_ttl_seconds"] == 3600
    assert data["request_id"]
    assert response.headers["X-Request-Id"] == data["request_id"]
    assert response.headers["X-API-Version"] == "2026-12-01"

    # 第二次相同查询：Redis 缓存命中，旧字段保持不变
    second = await env.search(token, "惠普 M706 报 59")
    second_data = second.json()
    assert second_data["source"] == "cache"
    assert second_data["cached"] is True
    assert second_data["cache_ttl_seconds"] > 0
    assert second_data["fault_card"] == data["fault_card"]
    assert second_data["count"] == data["count"]


async def test_search_requires_auth_and_validates(app_env):
    env = await app_env()
    assert (await env.client.post("/api/v2/search", json={"q": "定影"})).status_code == 401

    token = await env.device_token()
    empty = await env.search(token, "   ")
    assert empty.status_code == 422
    long_query = await env.search(token, "定" * 200)
    assert long_query.status_code == 422
