"""联调：AI_FALLBACK_ON_ERROR=false 时 AI 异常返回 502（且 search_logs 记录 success=false）。"""

from __future__ import annotations

from app.db.models import SearchLog

AI_SETTINGS = {
    "AI_ENABLED": True,
    "AI_PRIMARY_BASE_URL": "http://ai.test/v1",
    "AI_PRIMARY_API_KEY": "test-key",
}


async def test_ai_error_without_fallback_returns_502(app_env):
    env = await app_env(AI_FALLBACK_ON_ERROR=False, **AI_SETTINGS)
    env.ai.mode = "timeout"
    token = await env.device_token()

    response = await env.search(token, "惠普 M706 报 59")
    assert response.status_code == 502
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "ai_upstream_error"
    assert body["request_id"]

    logs = await env.fetch_all(SearchLog)
    assert len(logs) == 1
    assert logs[0].source == "ai_failed"
    assert logs[0].success is False
    assert logs[0].ai_attempted is True
