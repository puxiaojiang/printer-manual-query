"""程序级优化的联调用例（不涉及数据库结构变更）。

覆盖：管理登录限速与 PBKDF2 线程池、设备头防伪造、离线接口 dual 鉴权 + 304、
监控 p99 + 短缓存。
"""

from __future__ import annotations

import threading

from sqlalchemy import select

from app.db.models import SearchLog
from tests.helpers import seed_fault_card, seed_search_log


async def test_admin_login_rate_limited_after_failures(app_env):
    env = await app_env(ADMIN_LOGIN_MAX_FAILURES=3, ADMIN_LOGIN_FAILURE_WINDOW_SECONDS=60)
    for _ in range(3):
        bad = await env.client.post(
            "/api/v1/admin/auth/login", json={"username": "admin", "password": "wrong-pass"}
        )
        assert bad.status_code == 401
    blocked = await env.client.post(
        "/api/v1/admin/auth/login", json={"username": "admin", "password": "wrong-pass"}
    )
    assert blocked.status_code == 429, blocked.text
    body = blocked.json()
    assert body["ok"] is False
    assert body["throttled"] is True
    assert body["retry_after"] >= 1


async def test_admin_login_pbkdf2_runs_off_event_loop(app_env, monkeypatch):
    env = await app_env()
    seen: dict[str, str] = {}

    from app.api.v1.admin import auth as admin_auth

    def fake_verify(password: str, password_hash: str, salt: str, iterations: int) -> bool:
        seen["thread"] = threading.current_thread().name
        return True

    monkeypatch.setattr(admin_auth, "verify_password", fake_verify)
    response = await env.client.post(
        "/api/v1/admin/auth/login", json={"username": "admin", "password": "admin123"}
    )
    assert response.status_code == 200, response.text
    assert seen.get("thread") and seen["thread"] != "MainThread", "PBKDF2 不应在事件循环线程执行"


async def test_device_header_cannot_override_token_device(app_env):
    env = await app_env()
    token = await env.device_token(device_id="dev-token")
    # POST body 伪造设备号
    resp = await env.search(token, "惠普 M706 报 59", device={"device_id": "dev-forged"})
    assert resp.status_code == 200, resp.text
    # GET header 伪造设备号
    resp2 = await env.client.get(
        "/api/v2/search",
        params={"q": "惠普 M706 报 59"},
        headers={**env.bearer(token), "X-Device-Id": "dev-forged-2"},
    )
    assert resp2.status_code == 200, resp2.text
    async with env.session() as db:
        logs = (
            await db.execute(select(SearchLog).order_by(SearchLog.id.desc()).limit(2))
        ).scalars().all()
    assert {log.device_id for log in logs} == {"dev-token"}, "X-Device-Id/body 不得覆盖 Token 设备"


async def test_offline_auth_dual_and_conditional_304(app_env):
    env = await app_env(OFFLINE_AUTH_MODE="dual")
    await seed_fault_card(env)
    await env.admin_login()
    build = await env.client.post("/api/v1/admin/offline/versions/build", json={})
    assert build.status_code == 200, build.text
    version_info = build.json()["version"]
    version, version_id = version_info["version"], version_info["id"]
    publish = await env.client.post(f"/api/v1/admin/offline/versions/{version_id}/publish")
    assert publish.status_code == 200, publish.text

    # 无凭证 401；X-App-Key / Bearer Token 都放行
    assert (await env.client.get("/api/v2/offline/latest")).status_code == 401
    with_key = await env.client.get(
        "/api/v2/offline/latest", headers={"X-App-Key": env.settings.APP_API_KEY}
    )
    assert with_key.status_code == 200
    token = await env.device_token()
    with_token = await env.client.get("/api/v2/offline/latest", headers=env.bearer(token))
    assert with_token.status_code == 200

    # chunk 条件请求：ETag 命中返回 304
    headers = {"X-App-Key": env.settings.APP_API_KEY}
    first = await env.client.get(f"/api/v2/offline/chunk/{version}/1", headers=headers)
    assert first.status_code == 200
    etag = first.headers["ETag"]
    second = await env.client.get(
        f"/api/v2/offline/chunk/{version}/1",
        headers={**headers, "If-None-Match": etag},
    )
    assert second.status_code == 304
    assert not second.content

    # report 同样需要鉴权
    assert (
        await env.client.post(
            "/api/v2/offline/report",
            json={"device_id": "dev-x", "app_version": "2.0.0", "offline_version": version, "platform": "android"},
        )
    ).status_code == 401
    assert (
        await env.client.post(
            "/api/v2/offline/report",
            json={"device_id": "dev-x", "app_version": "2.0.0", "offline_version": version, "platform": "android"},
            headers=headers,
        )
    ).status_code == 200


async def test_monitor_overview_p99_and_short_cache(app_env):
    env = await app_env(MONITOR_OVERVIEW_CACHE_SECONDS=30)
    for elapsed in (100, 200, 3000):
        await seed_search_log(env, elapsed_ms=elapsed)
    await env.admin_login()
    first = await env.client.get("/api/v1/admin/monitor/overview", params={"range": "today"})
    assert first.status_code == 200, first.text
    body = first.json()
    assert "p99_ms" in body["latency"]
    assert body["latency"]["p99_ms"] >= body["latency"]["p95_ms"] >= body["latency"]["p50_ms"]
    total = body["kpis"]["total_requests"]
    # 缓存窗口内新增日志，第二次仍返回同一结果（15s 短缓存）
    await seed_search_log(env, elapsed_ms=5000)
    second = await env.client.get("/api/v1/admin/monitor/overview", params={"range": "today"})
    assert second.status_code == 200
    assert second.json()["kpis"]["total_requests"] == total
