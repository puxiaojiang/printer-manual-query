"""联调：离线库构建 → 发布 → 客户端 latest/manifest/chunk(Range)/report → 后台统计。"""

from __future__ import annotations

import gzip
import json

from tests.helpers import seed_fault_card


async def test_offline_build_publish_fetch_and_report(app_env):
    env = await app_env()
    await seed_fault_card(env)
    await seed_fault_card(
        env,
        brand="佳能",
        model="MF113w",
        code="E001",
        title="E001 定影故障",
        summary="E001 表示定影器异常，请检查连接器。",
    )
    await env.admin_login()

    build = await env.client.post(
        "/api/v1/admin/offline/versions/build", json={"notes": "首版全量"}
    )
    assert build.status_code == 200, build.text
    version_info = build.json()["version"]
    version = version_info["version"]
    version_id = version_info["id"]
    assert version_info["status"] == "draft"
    assert version_info["card_count"] == 2
    assert version_info["chunk_count"] >= 1

    # 草稿版本不允许 App 拉取
    draft_manifest = await env.client.get(f"/api/v2/offline/manifest/{version}")
    assert draft_manifest.status_code == 404

    publish = await env.client.post(f"/api/v1/admin/offline/versions/{version_id}/publish")
    assert publish.status_code == 200
    assert publish.json()["version"]["status"] == "published"

    latest = await env.client.get("/api/v2/offline/latest")
    assert latest.status_code == 200
    latest_data = latest.json()
    assert latest_data["ok"] is True
    assert latest_data["update_available"] is True
    assert latest_data["update_type"] == "full"
    assert latest_data["latest"]["version"] == version
    assert latest_data["latest"]["chunk_count"] >= 1
    assert latest_data["latest"]["signature"]

    manifest_resp = await env.client.get(f"/api/v2/offline/manifest/{version}")
    assert manifest_resp.status_code == 200
    manifest = manifest_resp.json()["manifest"]
    assert manifest["version"] == version
    assert manifest["card_count"] == 2
    assert manifest["chunks"]
    assert env.app.state.offline.verify_manifest(manifest) is True

    # 分块下载 + gzip JSONL 校验
    chunk_resp = await env.client.get(f"/api/v2/offline/chunk/{version}/1")
    assert chunk_resp.status_code == 200
    assert chunk_resp.headers["Accept-Ranges"] == "bytes"
    assert chunk_resp.headers["Content-MD5"]
    lines = [
        json.loads(line)
        for line in gzip.decompress(chunk_resp.content).decode("utf-8").strip().splitlines()
    ]
    assert len(lines) == 2
    assert all(item["deleted"] is False for item in lines)
    assert {item["code"] for item in lines} == {"59", "E001"}

    # Range 断点续传
    ranged = await env.client.get(
        f"/api/v2/offline/chunk/{version}/1", headers={"Range": "bytes=0-9"}
    )
    assert ranged.status_code == 206
    assert len(ranged.content) == 10
    assert ranged.headers["Content-Range"].startswith("bytes 0-9/")
    assert ranged.content == chunk_resp.content[:10]

    # 整库包默认关闭
    full = await env.client.get(f"/api/v2/offline/full/{version}")
    assert full.status_code == 404

    # 客户端版本上报
    report = await env.client.post(
        "/api/v2/offline/report",
        json={
            "device_id": "dev-report-1",
            "app_version": "2.0.0",
            "offline_version": version,
            "platform": "android",
        },
    )
    assert report.status_code == 200
    assert report.json()["ok"] is True

    clients = await env.client.get("/api/v1/admin/offline/clients")
    assert clients.status_code == 200
    clients_data = clients.json()
    assert clients_data["total"] == 1
    assert clients_data["items"][0]["device_id"] == "dev-report-1"
    assert clients_data["items"][0]["offline_version"] == version

    stats = await env.client.get("/api/v1/admin/offline/stats")
    assert stats.status_code == 200
    stats_data = stats.json()
    assert stats_data["online_clients"] >= 1
    assert any(item["version"] == version for item in stats_data["offline_versions"])
    assert any(item["version"] == "2.0.0" for item in stats_data["app_versions"])

    versions = await env.client.get("/api/v1/admin/offline/versions")
    assert versions.status_code == 200
    assert isinstance(versions.json(), list)
    assert versions.json()[0]["version"] == version

    admin_manifest = await env.client.get(
        f"/api/v1/admin/offline/versions/{version_id}/manifest"
    )
    assert admin_manifest.status_code == 200
    assert admin_manifest.json()["manifest"]["signature"]


async def test_offline_incremental_update_type(app_env):
    env = await app_env()
    await seed_fault_card(env)
    await env.admin_login()

    build1 = await env.client.post("/api/v1/admin/offline/versions/build", json={})
    version1 = build1.json()["version"]
    await env.client.post(f"/api/v1/admin/offline/versions/{version1['id']}/publish")

    await seed_fault_card(
        env,
        brand="兄弟",
        model="7080",
        code="E002",
        title="E002 进纸故障",
        summary="进纸异常，请检查搓纸轮。",
    )
    build2 = await env.client.post("/api/v1/admin/offline/versions/build", json={})
    version2 = build2.json()["version"]
    assert version2["base_version"] == version1["version"]
    assert version2["adds"] == 1
    await env.client.post(f"/api/v1/admin/offline/versions/{version2['id']}/publish")

    latest = await env.client.get(
        "/api/v2/offline/latest", params={"current_version": version1["version"]}
    )
    data = latest.json()
    assert data["latest"]["version"] == version2["version"]
    assert data["update_type"] == "delta"
    assert data["update_available"] is True

    current = await env.client.get(
        "/api/v2/offline/latest", params={"current_version": version2["version"]}
    )
    assert current.json()["update_available"] is False

    # 归档后 latest 不回退（旧版本仅元数据保留）
    archive = await env.client.post(
        f"/api/v1/admin/offline/versions/{version1['id']}/archive"
    )
    assert archive.status_code == 200
    assert archive.json()["version"]["status"] == "archived"
