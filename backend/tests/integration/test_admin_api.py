"""联调：管理接口（AI 审核入库+缓存失效、故障库 CRUD/导入导出、监控/设置、缓存、清理、导入、配件、旧后台代理）。"""

from __future__ import annotations

import csv
import io
import json
from datetime import timedelta

from app.core.utils import utcnow
from app.db.models import (
    AIFallbackRecord,
    AuditEvent,
    FaultCard,
    ImportJob,
    PartsAsset,
    SearchLog,
)
from tests.helpers import seed_ai_record, seed_client_version, seed_fault_card, seed_search_log

AI_SETTINGS = {
    "AI_ENABLED": True,
    "AI_PRIMARY_BASE_URL": "http://ai.test/v1",
    "AI_PRIMARY_API_KEY": "test-key",
    "AI_PRIMARY_MODEL": "test-primary",
}


# --------------------------------------------------------------------------- AI 审核
async def test_ai_review_approve_creates_fault_card_and_invalidates_cache(app_env):
    env = await app_env(**AI_SETTINGS)
    token = await env.device_token()

    # 先触发 AI 兜底 → pending 记录 + 短 TTL 缓存
    search_data = (await env.search(token, "惠普 M706 报 59")).json()
    assert search_data["source"] == "ai_fallback"
    record_id = search_data["ai"]["record_id"]
    assert len(await env.app.state.cache.keys()) == 1

    await env.admin_login()
    listing = await env.client.get("/api/v1/admin/ai-records", params={"status": "pending"})
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == record_id

    detail = await env.client.get(f"/api/v1/admin/ai-records/{record_id}")
    assert detail.status_code == 200
    assert detail.json()["record"]["payload"]["steps"]

    approve = await env.client.post(
        f"/api/v1/admin/ai-records/{record_id}/approve",
        json={"review_note": "已核对，无误"},
    )
    assert approve.status_code == 200, approve.text
    approved = approve.json()
    assert approved["ok"] is True
    assert approved["fault_card_id"]
    assert approved["invalidated_cache_keys"], "审核通过必须失效 Redis 相关缓存"

    records = await env.fetch_all(AIFallbackRecord)
    assert records[0].status == "approved"
    assert records[0].fault_card_id == approved["fault_card_id"]
    assert records[0].reviewed_by == "admin"

    cards = await env.fetch_all(FaultCard)
    assert len(cards) == 1
    card = cards[0]
    assert card.review_status == "published"
    assert card.source == "ai_reviewed"
    assert card.ai_record_id == record_id
    assert "断电" in card.search_text

    audits = await env.fetch_all(AuditEvent)
    assert any(item.action == "approve_ai" for item in audits)

    # 缓存已失效 → 再次搜索命中 PG 正式库
    second = (await env.search(token, "惠普 M706 报 59")).json()
    assert second["source"] == "database"
    assert second["source_detail"] == "pg_fault"
    assert second["fault_card"]["review_status"] == "approved"
    assert second["fault_card"]["title"] == "59 定影器故障"

    # 重复审核 409
    again = await env.client.post(f"/api/v1/admin/ai-records/{record_id}/approve", json={})
    assert again.status_code == 409
    assert again.json()["code"] == "conflict"


async def test_ai_review_edit_reject_batch_and_stats(app_env):
    env = await app_env()
    await env.admin_login()
    first = await seed_ai_record(env, query="惠普 M706 报 59")
    second = await seed_ai_record(env, query="佳能 MF113w 报 E001", brand="佳能", model="MF113w", code="E001")
    third = await seed_ai_record(env, query="兄弟 7080 卡纸", brand="兄弟", model="7080", code="")

    edited = await env.client.put(
        f"/api/v1/admin/ai-records/{first.id}",
        json={
            "title": "人工修订标题",
            "fault_summary": "人工修订后的故障说明",
            "steps": ["断电", "检查连接器", "重启测试"],
            "confidence": 0.8,
        },
    )
    assert edited.status_code == 200
    assert edited.json()["record"]["payload"]["title"] == "人工修订标题"
    assert edited.json()["record"]["payload"]["fault_summary"] == "人工修订后的故障说明"

    rejected = await env.client.post(
        f"/api/v1/admin/ai-records/{second.id}/reject", json={"reason": "信息不足，需补充"}
    )
    assert rejected.status_code == 200
    rejected_record = (await env.fetch_all(AIFallbackRecord))[1]
    assert rejected_record.status == "rejected"
    assert rejected_record.review_note == "信息不足，需补充"

    batch = await env.client.post(
        "/api/v1/admin/ai-records/batch-approve",
        json={"ids": [first.id, third.id], "review_note": "批量通过"},
    )
    assert batch.status_code == 200
    batch_data = batch.json()
    assert len(batch_data["approved"]) == 2
    assert batch_data["skipped"] == []
    assert await env.count(FaultCard) == 2

    stats = await env.client.get("/api/v1/admin/ai-records/stats")
    assert stats.status_code == 200
    stats_data = stats.json()
    assert stats_data["approved"] == 2
    assert stats_data["rejected"] == 1
    assert stats_data["pending"] == 0
    assert stats_data["today_count"] >= 3

    # 已审核记录不可编辑
    conflict = await env.client.put(
        f"/api/v1/admin/ai-records/{first.id}", json={"title": "再次修改"}
    )
    assert conflict.status_code == 409


# --------------------------------------------------------------------------- 故障库
async def test_fault_card_crud_import_export(app_env):
    env = await app_env()
    await env.admin_login()

    created = await env.client.post(
        "/api/v1/admin/fault-cards",
        json={
            "brand": "惠普",
            "model": "M706",
            "code": "59",
            "title": "59 定影器故障",
            "fault_summary": "代码 59 表示定影器温度异常",
            "causes": ["连接器松动"],
            "steps": ["断电", "检查连接器"],
            "parts": [{"name": "定影组件", "part_no": "", "note": "按机型核对"}],
            "review_status": "published",
        },
    )
    assert created.status_code == 200, created.text
    card_id = created.json()["fault_card"]["id"]
    assert created.json()["fault_card"]["public_id"]
    assert len(created.json()["fault_card"]["public_id"]) == 36

    listing = await env.client.get("/api/v1/admin/fault-cards")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["code_key"] == "59"

    updated = await env.client.put(
        f"/api/v1/admin/fault-cards/{card_id}",
        json={"fault_summary": "更新后的故障说明", "steps": ["断电", "更换定影组件"]},
    )
    assert updated.status_code == 200
    assert updated.json()["fault_card"]["fault_summary"] == "更新后的故障说明"

    export = await env.client.get("/api/v1/admin/fault-cards/export.csv")
    assert export.status_code == 200
    export_text = export.content.decode("utf-8-sig")
    assert export_text.startswith("id,public_id,brand,model,code")
    assert "更新后的故障说明" in export_text

    # 导入 CSV
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["brand", "model", "code", "title", "fault_summary", "steps", "parts", "causes"]
    )
    writer.writerow(
        [
            "佳能",
            "MF113w",
            "E001",
            "E001 故障",
            "定影器异常，请检查连接器",
            json.dumps(["检查连接器", "重启"], ensure_ascii=False),
            json.dumps([{"name": "定影组件", "part_no": "", "note": ""}], ensure_ascii=False),
            json.dumps([], ensure_ascii=False),
        ]
    )
    csv_upload = await env.client.post(
        "/api/v1/admin/fault-cards/import",
        files={"file": ("cards.csv", buffer.getvalue().encode("utf-8-sig"), "text/csv")},
    )
    assert csv_upload.status_code == 200, csv_upload.text
    assert csv_upload.json()["accepted"] == 1
    assert csv_upload.json()["rejected"] == 0

    # 导入 JSONL
    jsonl = json.dumps(
        {
            "brand": "兄弟",
            "model": "7080",
            "code": "E002",
            "title": "E002 故障",
            "fault_summary": "进纸异常",
            "steps": ["检查搓纸轮"],
            "source": "import",
        },
        ensure_ascii=False,
    )
    jsonl_upload = await env.client.post(
        "/api/v1/admin/fault-cards/import",
        files={"file": ("cards.jsonl", (jsonl + "\n").encode("utf-8"), "application/jsonl")},
    )
    assert jsonl_upload.status_code == 200
    assert jsonl_upload.json()["accepted"] == 1

    # 软删除 + 重新发布
    deleted = await env.client.delete(f"/api/v1/admin/fault-cards/{card_id}")
    assert deleted.status_code == 200
    archived = (await env.fetch_all(FaultCard))[0]
    assert archived.id == card_id and archived.review_status == "archived"

    published = await env.client.post(f"/api/v1/admin/fault-cards/{card_id}/publish")
    assert published.status_code == 200

    jobs = await env.fetch_all(ImportJob)
    assert len(jobs) == 2
    assert all(item.job_type == "fault_cards" for item in jobs)


# --------------------------------------------------------------------------- 缓存
async def test_cache_admin_stats_keys_refresh(app_env):
    env = await app_env()
    await seed_fault_card(env)
    token = await env.device_token()
    await env.search(token, "惠普 M706 报 59")
    await env.admin_login()

    stats = await env.client.get("/api/v1/admin/cache/stats")
    assert stats.status_code == 200
    stats_data = stats.json()
    assert stats_data["keys"] >= 1
    assert "hit_rate" in stats_data
    assert stats_data["ttl_policy"]["stable"] == 3600

    keys = await env.client.get("/api/v1/admin/cache/keys")
    assert keys.status_code == 200
    assert keys.json()["count"] >= 1
    assert keys.json()["items"][0]["key"].startswith("mh:v2:search:")

    refreshed = await env.client.post("/api/v1/admin/cache/refresh", json={"all": True})
    assert refreshed.status_code == 200
    assert refreshed.json()["invalidated"] >= 1

    bad = await env.client.post("/api/v1/admin/cache/refresh", json={})
    assert bad.status_code == 400


# --------------------------------------------------------------------------- 监控 / 设置
async def test_monitor_overview_settings_logs_export_alerts(app_env):
    env = await app_env()
    await env.admin_login()

    now = utcnow()
    await seed_search_log(env, query="惠普 M706 报 59", elapsed_ms=100, created_at=now)
    await seed_search_log(
        env,
        query="佳能 MF113w 报 E001",
        source="ai_failed",
        source_detail="ai_failed",
        success=True,
        elapsed_ms=2500,
        ai_attempted=True,
        ai_ok=False,
        ai_error="AI 请求超时",
        created_at=now,
    )
    await seed_search_log(
        env,
        query="兄弟 7080 卡纸",
        source="cache",
        source_detail="pg_fault",
        cached=True,
        elapsed_ms=8,
        created_at=now,
    )

    overview = await env.client.get("/api/v1/admin/monitor/overview", params={"range": "today"})
    assert overview.status_code == 200, overview.text
    data = overview.json()
    assert data["ok"] is True
    assert data["kpis"]["total_requests"] == 3
    assert data["kpis"]["ai_fallback_count"] == 0
    assert data["anomalies"]["ai_failed"] == 1
    assert data["anomalies"]["timeouts"] >= 1
    assert {item["source"] for item in data["source_distribution"]} >= {"database", "ai_failed", "cache"}
    assert data["latency"]["avg_ms"] > 0
    assert data["latency"]["p50_ms"] >= 0
    assert data["latency"]["slow_threshold_ms"] == 1000
    assert data["latency"]["slow_count"] == 1
    assert isinstance(data["top_queries"], list)
    assert isinstance(data["trend"], list)
    assert isinstance(data["alerts"], list)
    assert "clients" in data and "app_versions" in data["clients"]

    slow = await env.client.get("/api/v1/admin/monitor/slow-queries")
    assert slow.status_code == 200
    assert slow.json()["threshold_ms"] == 1000
    assert slow.json()["items"][0]["elapsed_ms"] == 2500

    settings_get = await env.client.get("/api/v1/admin/settings")
    assert settings_get.status_code == 200
    assert settings_get.json()["slow_query_threshold_ms"] == 1000

    settings_put = await env.client.put(
        "/api/v1/admin/settings", json={"slow_query_threshold_ms": 50}
    )
    assert settings_put.status_code == 200
    assert settings_put.json()["slow_query_threshold_ms"] == 50
    settings_get2 = await env.client.get("/api/v1/admin/settings")
    assert settings_get2.json()["slow_query_threshold_ms"] == 50

    slow2 = await env.client.get("/api/v1/admin/monitor/slow-queries")
    assert slow2.json()["threshold_ms"] == 50
    assert slow2.json()["total"] == 2

    logs = await env.client.get("/api/v1/admin/monitor/logs", params={"source": "ai_failed"})
    assert logs.status_code == 200
    assert logs.json()["total"] == 1
    assert logs.json()["items"][0]["ai_attempted"] is True

    export = await env.client.get("/api/v1/admin/monitor/export.csv", params={"range": "today"})
    assert export.status_code == 200
    text = export.content.decode("utf-8-sig")
    assert text.startswith("id,created_at,request_id,query")
    assert "惠普 M706 报 59" in text

    alerts = await env.client.get("/api/v1/admin/monitor/alerts")
    assert alerts.status_code == 200
    assert isinstance(alerts.json()["items"], list)

    invalid_settings = await env.client.put(
        "/api/v1/admin/settings", json={"slow_query_threshold_ms": 1}
    )
    assert invalid_settings.status_code == 422


# --------------------------------------------------------------------------- 日志清理
async def test_manual_log_cleanup_endpoint(app_env):
    env = await app_env()
    await env.admin_login()
    now = utcnow()
    old = now - timedelta(days=45)
    for _ in range(3):
        await seed_search_log(env, created_at=old)
    await seed_search_log(env, created_at=now - timedelta(days=1))
    await seed_ai_record(env, created_at=now - timedelta(days=200))
    await seed_ai_record(env, created_at=now - timedelta(days=200), status="approved")
    await seed_client_version(env, device_id="old-device", last_seen=now - timedelta(days=200))

    result = await env.client.post("/api/v1/admin/logs/cleanup")
    assert result.status_code == 200, result.text
    payload = result.json()["result"]
    assert payload["search_logs"] == 3
    assert payload["ai_records"] == 1
    assert payload["client_versions"] == 1
    assert payload["total"] == 5

    assert await env.count(SearchLog) == 1
    # 已审核 AI 记录长期保留（审计需要），只删未审核过期记录
    assert await env.count(AIFallbackRecord) == 1
    audits = await env.fetch_all(AuditEvent)
    assert any(item.action == "cleanup_logs" and item.actor == "admin:admin" for item in audits)


# --------------------------------------------------------------------------- 导入 / 配件 / 旧后台代理 / 管理端健康
async def test_imports_parts_and_admin_health(app_env):
    env = await app_env()
    await env.admin_login()

    upload = await env.client.post(
        "/api/v1/admin/imports/manuals",
        files=[("files", ("manual-1.pdf", b"%PDF-1.4 test content", "application/pdf"))],
    )
    assert upload.status_code == 200, upload.text
    job_data = upload.json()["job"]
    assert job_data["job_type"] == "manuals"
    assert job_data["status"] == "pending"
    assert upload.json()["command_configured"] is False

    jobs = await env.client.get("/api/v1/admin/imports/jobs")
    assert jobs.status_code == 200
    assert jobs.json()["total"] >= 1

    job_detail = await env.client.get(f"/api/v1/admin/imports/jobs/{job_data['id']}")
    assert job_detail.status_code == 200

    parts_upload = await env.client.post(
        "/api/v1/admin/parts-assets",
        files={"file": ("fuser.png", b"fake-png-bytes", "image/png")},
        data={"brand": "惠普", "model": "M706", "part_no": "RM1-1234", "name": "定影组件"},
    )
    assert parts_upload.status_code == 200, parts_upload.text
    assert parts_upload.json()["asset"]["part_no"] == "RM1-1234"
    assert await env.count(PartsAsset) == 1

    parts_list = await env.client.get("/api/v1/admin/parts-assets")
    assert parts_list.status_code == 200
    assert parts_list.json()["total"] == 1

    health = await env.client.get("/api/v1/admin/health")
    assert health.status_code == 200
    health_data = health.json()
    assert health_data["dependencies"]["postgres"]["ok"] is True
    assert health_data["dependencies"]["redis"]["ok"] is True
    # 测试环境配置了假旧引擎账号 → 登录探测成功；生产未配置时应为 not_configured
    assert health_data["dependencies"]["legacy"]["status"] in ("ok", "not_configured")
    assert health_data["dependencies"]["ai"]["status"] == "disabled"

    proxied = await env.client.get("/api/v1/admin/legacy/users")
    assert proxied.status_code == 503
    assert proxied.json()["code"] == "dependency_unavailable"


async def test_legacy_admin_proxy_when_configured(app_env):
    env = await app_env(
        LEGACY_ADMIN_USERNAME="legacy-admin",
        LEGACY_ADMIN_PASSWORD="legacy-pass",
        LEGACY_SEARCH_ENABLED=True,
    )
    await env.admin_login()

    users = await env.client.get("/api/v1/admin/legacy/users", params={"status": "active"})
    assert users.status_code == 200, users.text
    data = users.json()
    assert data["ok"] is True
    assert data["path"] == "/api/admin/users"
    assert env.legacy.proxy_calls

    status = await env.client.post(
        "/api/v1/admin/legacy/user/status", json={"username": "u1", "status": "disabled"}
    )
    assert status.status_code == 200
    assert status.json()["path"] == "/api/admin/user/status"

    dashboard = await env.client.get("/api/v1/admin/legacy/dashboard")
    assert dashboard.status_code == 200
    assert dashboard.json()["path"] == "/api/dashboard"
