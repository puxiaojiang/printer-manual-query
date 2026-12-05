"""测试辅助：Settings 工厂、假旧引擎/假 AI、应用环境（fake Redis + ASGI 客户端）。"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from asgi_lifespan import LifespanManager
from fakeredis.aioredis import FakeRedis

from app.core.config import Settings
from app.core.utils import normalize_code, utcnow
from app.db.models import (
    AIFallbackRecord,
    ClientVersion,
    FaultCard,
    OfflineLibraryVersion,
    SearchLog,
)
from app.main import create_app
from app.services.compat_adapter import empty_legacy_payload
from app.services.fault_service import build_search_text

ROOT_DIR = Path(__file__).resolve().parents[2]
CONTRACT_PATH = ROOT_DIR / "contracts" / "legacy_search_payload.json"

DEFAULT_AI_PAYLOAD: dict[str, Any] = {
    "brand": "惠普",
    "model": "M706",
    "code": "59",
    "title": "59 定影器故障",
    "fault_summary": "代码 59 表示定影器温度异常，请检查定影组件连接与热敏电阻。",
    "causes": ["定影器连接器松动", "热敏电阻脏污"],
    "steps": ["断电并等待定影器冷却", "检查定影器连接器是否松动", "清洁热敏电阻后重启测试"],
    "parts": [{"name": "定影组件", "part_no": "", "note": "按机型核对，未确认前勿下单"}],
    "safety_notes": ["定影器高温，操作前断电冷却"],
    "confidence": 0.62,
}

HALLUCINATION_PAYLOAD: dict[str, Any] = {
    **DEFAULT_AI_PAYLOAD,
    "brand": "佳能",
}


def make_settings(
    tmp_path: Path,
    overrides: dict[str, Any] | None = None,
    **kwargs: Any,
) -> Settings:
    """构造测试配置（sqlite + 关闭后台 worker + 固定密钥）。

    支持两种写法：make_settings(path, {"KEY": v}) 或 make_settings(path, KEY=v)。
    """
    overrides = dict(overrides or {})
    overrides.update(kwargs)
    defaults: dict[str, Any] = {
        "APP_ENV": "test",
        "DATABASE_URL": f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        "AUTH_SECRET": "test-auth-secret-0123456789abcdef",
        "APP_API_KEY": "test-app-key",
        "APP_TOKEN_TTL_SECONDS": 3600,
        "ADMIN_SESSION_TTL_SECONDS": 3600,
        "ADMIN_BOOTSTRAP_USERNAME": "admin",
        "ADMIN_BOOTSTRAP_PASSWORD": "admin123",
        "ADMIN_PBKDF2_ITERATIONS": 1000,
        "ADMIN_COOKIE_SECURE": False,
        "LEGACY_BASE_URL": "http://legacy.test",
        "LEGACY_USERNAME": "svc",
        "LEGACY_PASSWORD": "svc-pass",
        "LEGACY_ADMIN_USERNAME": "",
        "LEGACY_ADMIN_PASSWORD": "",
        "LEGACY_SEARCH_ENABLED": False,
        "LEGACY_TIMEOUT_SECONDS": 2,
        "LEGACY_HEALTH_TIMEOUT_SECONDS": 1,
        "AI_ENABLED": False,
        "AI_PRIMARY_BASE_URL": "",
        "AI_PRIMARY_API_KEY": "",
        "AI_PRIMARY_MODEL": "test-primary",
        "AI_BACKUP_BASE_URL": "",
        "AI_BACKUP_API_KEY": "",
        "AI_BACKUP_MODEL": "",
        "AI_MAX_RETRIES": 0,
        "AI_RETRY_BASE_DELAY_MS": 1,
        "AI_TIMEOUT_SECONDS": 2,
        "AI_TOTAL_BUDGET_SECONDS": 10,
        "AI_CIRCUIT_FAILURE_THRESHOLD": 2,
        "AI_CIRCUIT_RECOVERY_SECONDS": 60,
        "AI_RATE_LIMIT_GLOBAL_DAILY": 1000,
        "AI_RATE_LIMIT_PER_MINUTE": 1000,
        "AI_STORE_RAW_RESPONSE": True,
        "RATE_LIMIT_ENABLED": True,
        "RATE_LIMIT_SEARCH_PER_MINUTE": 100,
        "RATE_LIMIT_IP_PER_MINUTE": 1000,
        "RATE_LIMIT_BURST": 100,
        "RATE_LIMIT_API_PER_MINUTE": 1000,
        "ADMIN_LOGIN_MAX_FAILURES": 100,  # 测试默认放开，登录限速用例单独覆盖
        "ADMIN_LOGIN_FAILURE_WINDOW_SECONDS": 300,
        "TELEMETRY_ENABLED": True,
        "TELEMETRY_BATCH_MAX": 100,
        "CACHE_ENABLED": True,
        "CACHE_TTL_STABLE": 3600,
        "CACHE_TTL_AI": 600,
        "CACHE_TTL_NEGATIVE": 60,
        "LOG_CLEANUP_ENABLED": False,
        "WORKERS_ENABLED": False,
        "LOG_CLEANUP_BATCH_SIZE": 100,
        "LOG_CLEANUP_MAX_BATCHES": 10,
        "OFFLINE_SIGN_KEY": "test-offline-sign-key",
        "OFFLINE_STORAGE_DIR": str(tmp_path / "offline"),
        "OFFLINE_CHUNK_SIZE_BYTES": 65536,
        "OFFLINE_MAX_REBUILD_CARDS": 200000,
        "OFFLINE_FULL_ENABLED": False,
        "OFFLINE_AUTH_MODE": "public",  # 存量用例全部走公开模式；鉴权用例单独覆盖
        "ADMIN_IMPORT_DIR": str(tmp_path / "imports"),
        "PARTS_STORAGE_DIR": str(tmp_path / "parts"),
        "APP_MIN_SUPPORTED_VERSION": "1.7.0",
        "APP_LATEST_VERSION": "2.0.0",
        "SLOW_QUERY_THRESHOLD_MS": 1000,
        "MONITOR_OVERVIEW_CACHE_SECONDS": 0,  # 测试关缓存，避免断言读到上一次结果
        "LOG_RETENTION_DAYS": 30,
        "AI_RECORD_RETENTION_DAYS": 180,
        "CLIENT_REPORT_RETENTION_DAYS": 90,
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


class FakeLegacy:
    """假旧引擎（httpx.MockTransport）：登录 / 搜索 / 旧后台代理。"""

    def __init__(self) -> None:
        self.contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        self.login_calls = 0
        self.search_calls = 0
        self.proxy_calls: list[tuple[str, str]] = []
        self.login_ok = True
        self.search_ok = True
        self.search_payload: dict[str, Any] | None = None
        self.fail_network = False

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if self.fail_network:
            raise httpx.ConnectError("legacy down", request=request)
        path = request.url.path
        if path == "/api/login":
            self.login_calls += 1
            if not self.login_ok:
                return httpx.Response(401, json={"ok": False, "error": "用户名或密码错误"})
            try:
                body = json.loads(request.content or b"{}")
            except Exception:  # noqa: BLE001
                body = {}
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "user": {
                        "username": body.get("username", ""),
                        "display_name": "测试用户",
                        "role": "user",
                    },
                },
                headers={"set-cookie": "manual_ai_session=fake; Path=/"},
            )
        if path == "/api/search":
            self.search_calls += 1
            query = request.url.params.get("q", "")
            if not self.search_ok:
                return httpx.Response(500, json={"ok": False, "error": "legacy error"})
            if self.search_payload is not None:
                return httpx.Response(200, json=self.search_payload)
            if "m1136" in query.casefold():
                return httpx.Response(200, json=self.contract)
            return httpx.Response(200, json=empty_legacy_payload(query))
        if path.startswith("/api/admin") or path.startswith("/api/manual-requests") or path == "/api/dashboard":
            self.proxy_calls.append((request.method, path))
            return httpx.Response(
                200,
                json={"ok": True, "path": path, "method": request.method, "items": [{"username": "u1"}]},
            )
        return httpx.Response(404, json={"ok": False, "path": path})


class FakeAI:
    """假 OpenAI 兼容模型（httpx.MockTransport，可切换成功/超时/500/幻觉）。"""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.urls: list[str] = []
        self.mode = "success"  # success|timeout|http500|http429|invalid_json|hallucination|too_many_steps
        self.payload: dict[str, Any] | None = None

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _content(self) -> str:
        if self.mode == "invalid_json":
            return "这不是 JSON"
        if self.mode == "hallucination":
            return json.dumps(HALLUCINATION_PAYLOAD, ensure_ascii=False)
        if self.mode == "too_many_steps":
            payload = dict(DEFAULT_AI_PAYLOAD)
            payload["steps"] = [f"步骤 {index}" for index in range(1, 15)]
            return json.dumps(payload, ensure_ascii=False)
        return json.dumps(self.payload or DEFAULT_AI_PAYLOAD, ensure_ascii=False)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        try:
            self.calls.append(json.loads(request.content or b"{}"))
        except Exception:  # noqa: BLE001
            self.calls.append({})
        self.urls.append(str(request.url))
        if self.mode == "timeout":
            raise httpx.TimeoutException("ai timeout", request=request)
        if self.mode == "http500":
            return httpx.Response(500, json={"error": "ai boom"})
        if self.mode == "http429":
            return httpx.Response(429, json={"error": "ai rate limited"})
        return httpx.Response(
            200,
            json={
                "choices": [{"index": 0, "message": {"role": "assistant", "content": self._content()}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20},
            },
        )


@dataclass
class AppEnv:
    """一个运行中的应用（含 fake Redis / 假外部服务 / ASGI 客户端）。"""

    settings: Settings
    app: Any
    client: httpx.AsyncClient
    redis: FakeRedis
    legacy: FakeLegacy
    ai: FakeAI
    manager: LifespanManager

    # ------------------------------------------------------------------ 鉴权便捷方法
    async def admin_login(self, username: str = "admin", password: str = "admin123") -> httpx.Response:
        return await self.client.post(
            "/api/v1/admin/auth/login", json={"username": username, "password": password}
        )

    async def device_token(
        self,
        device_id: str = "dev-001",
        app_version: str = "2.0.0",
        offline_version: str = "",
        platform: str = "android",
    ) -> str:
        response = await self.client.post(
            "/api/v2/auth/device",
            json={
                "device_id": device_id,
                "app_version": app_version,
                "offline_version": offline_version,
                "platform": platform,
            },
            headers={"X-App-Key": self.settings.APP_API_KEY},
        )
        assert response.status_code == 200, response.text
        return response.json()["token"]

    @staticmethod
    def bearer(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    async def search(
        self,
        token: str,
        q: str,
        *,
        limit: int = 24,
        device: dict[str, Any] | None = None,
    ):
        text = self.client.build_request(
            "POST",
            "/api/v2/search",
            json={"q": q, "limit": limit, "device": device or {}},
            headers=self.bearer(token),
        )
        return await self.client.send(text)

    # ------------------------------------------------------------------ 数据库便捷方法
    def session(self):
        return self.app.state.sessionmaker()

    async def count(self, model) -> int:
        from sqlalchemy import func, select

        async with self.session() as db:
            return int((await db.execute(select(func.count()).select_from(model))).scalar_one() or 0)

    async def fetch_all(self, model):
        from sqlalchemy import select

        async with self.session() as db:
            return list((await db.execute(select(model))).scalars().all())

    async def fetch_one(self, model, query):
        async with self.session() as db:
            return (await db.execute(query)).scalar_one_or_none()


# --------------------------------------------------------------------------- 种子数据
async def seed_fault_card(
    env: AppEnv,
    *,
    brand: str = "惠普",
    model: str = "M706",
    code: str = "59",
    title: str = "59 定影器故障",
    summary: str = "代码 59 表示定影器温度异常，请检查定影组件。",
    steps: list[str] | None = None,
    parts: list[dict[str, Any]] | None = None,
    source: str = "manual",
    review_status: str = "published",
) -> FaultCard:
    card = FaultCard(
        brand=brand,
        model=model,
        code=code,
        code_key=normalize_code(code),
        title=title,
        fault_summary=summary,
        causes=["连接器松动"],
        steps=steps or ["断电等待冷却", "检查连接器", "重启测试"],
        parts=parts or [{"name": "定影组件", "part_no": "", "note": "按机型核对"}],
        safety_notes=["断电操作"],
        source=source,
        review_status=review_status,
        confidence=0.9,
        created_by="test",
        updated_by="test",
    )
    card.search_text = build_search_text(
        brand=card.brand,
        model=card.model,
        code=card.code,
        code_key=card.code_key,
        title=card.title,
        fault_summary=card.fault_summary,
        causes=card.causes,
        steps=card.steps,
        parts=card.parts,
        safety_notes=card.safety_notes,
    )
    async with env.session() as db:
        db.add(card)
        await db.commit()
        await db.refresh(card)
        return card


async def seed_ai_record(
    env: AppEnv,
    *,
    query: str = "惠普 M706 报 59",
    brand: str = "惠普",
    model: str = "M706",
    code: str = "59",
    payload: dict[str, Any] | None = None,
    status: str = "pending",
    created_at=None,
) -> AIFallbackRecord:
    record = AIFallbackRecord(
        request_query=query,
        normalized_query=query.casefold(),
        brand=brand,
        model=model,
        code=code,
        model_name="test-primary",
        provider="openai-compatible",
        raw_response={"choices": []},
        payload=payload or DEFAULT_AI_PAYLOAD,
        validation_warnings=[],
        latency_ms=123,
        prompt_tokens=10,
        completion_tokens=20,
        status=status,
        source="ai",
        created_at=created_at or utcnow(),
    )
    async with env.session() as db:
        db.add(record)
        await db.commit()
        await db.refresh(record)
        return record


async def seed_search_log(
    env: AppEnv,
    *,
    query: str = "惠普 M706 报 59",
    source: str = "database",
    source_detail: str = "pg_fault",
    success: bool = True,
    elapsed_ms: int = 120,
    cached: bool = False,
    throttled: bool = False,
    ai_attempted: bool = False,
    ai_ok: bool = False,
    ai_error: str = "",
    app_version: str = "2.0.0",
    offline_version: str = "",
    device_id: str = "dev-001",
    created_at=None,
) -> SearchLog:
    log = SearchLog(
        request_id=f"req_{uuid.uuid4().hex[:12]}",
        device_id=device_id,
        username="",
        query=query,
        normalized_query=query.casefold(),
        brand="惠普",
        model="M706",
        code="59",
        source=source,
        source_detail=source_detail,
        success=success,
        elapsed_ms=elapsed_ms,
        cached=cached,
        throttled=throttled,
        throttle_reason="",
        ai_attempted=ai_attempted,
        ai_ok=ai_ok,
        ai_error=ai_error,
        app_version=app_version,
        offline_version=offline_version,
        platform="android",
        client_ip="127.0.0.1",
        created_at=created_at or utcnow(),
    )
    async with env.session() as db:
        db.add(log)
        await db.commit()
        return log


async def seed_client_version(
    env: AppEnv,
    *,
    device_id: str,
    app_version: str = "2.0.0",
    offline_version: str = "",
    last_seen=None,
) -> ClientVersion:
    row = ClientVersion(
        device_id=device_id,
        app_version=app_version,
        offline_version=offline_version,
        platform="android",
        first_seen=utcnow(),
        last_seen=last_seen or utcnow(),
        report_count=1,
        last_ip="127.0.0.1",
    )
    async with env.session() as db:
        db.add(row)
        await db.commit()
        return row


async def count_offline_versions(env: AppEnv, status: str | None = None) -> int:
    from sqlalchemy import func, select

    stmt = select(func.count()).select_from(OfflineLibraryVersion)
    if status:
        stmt = stmt.where(OfflineLibraryVersion.status == status)
    async with env.session() as db:
        return int((await db.execute(stmt)).scalar_one() or 0)
