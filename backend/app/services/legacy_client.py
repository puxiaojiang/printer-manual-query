"""旧引擎内部客户端（过渡期复用，旧系统零改动）。

- 用 LEGACY_USERNAME/PASSWORD 登录旧服务 POST /api/login（httpx CookieJar 保存会话）。
- 启动时/401 时自动登录，GET /api/search 原样返回旧 JSON。
- 超时/不可用 → LegacyUnavailable，由搜索编排层按「未命中」处理并标记 degraded。
- 旧后台代理使用独立的 LEGACY_ADMIN_USERNAME/PASSWORD 会话。
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any

import httpx

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.utils import to_local_iso, utcnow

logger = get_logger("legacy_client")


class LegacyUnavailable(Exception):
    """旧引擎不可用/超时/鉴权失败（按未命中处理）。"""

    def __init__(self, message: str = "旧引擎不可用", *, timeout: bool = False) -> None:
        self.timeout = timeout
        super().__init__(message)


class LegacyAuthError(LegacyUnavailable):
    """旧系统账号/密码校验失败（401/403），用于 App 登录接口区分 401 与 503。"""

    def __init__(self, message: str = "旧系统账号或密码错误") -> None:
        super().__init__(message)


class LegacyClient:
    """旧服务 HTTP 客户端（登录态 Cookie + 401 重登 + 健康状态）。"""

    def __init__(
        self,
        settings: Settings,
        *,
        username: str,
        password: str,
        name: str = "legacy",
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.settings = settings
        self.name = name
        self.username = username or ""
        self.password = password or ""
        self.base_url = (settings.LEGACY_BASE_URL or "").rstrip("/")
        self.timeout_seconds = float(timeout_seconds or settings.LEGACY_TIMEOUT_SECONDS)
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._login_lock = asyncio.Lock()
        self._logged_in = False
        self.degraded = False
        self.last_error = ""
        self.last_success_at: datetime | None = None
        self.login_count = 0
        self._health_checked_at: datetime | None = None
        self._health_ok: bool | None = None
        # 新增：快速失败熔断（旧站故障时不再每次硬等 timeout）。
        self._circuit_threshold = max(1, int(settings.LEGACY_CIRCUIT_FAILURE_THRESHOLD or 1))
        self._circuit_recovery = max(1.0, float(settings.LEGACY_CIRCUIT_RECOVERY_SECONDS or 1))
        self._circuit_enabled = bool(settings.LEGACY_FAST_FAIL_ENABLED)
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0

    # ------------------------------------------------------------------ 基础属性
    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.username and self.password)

    @property
    def client(self) -> httpx.AsyncClient:
        """惰性创建 AsyncClient（须在事件循环内首次使用）。"""
        if self._client is None:
            timeout = httpx.Timeout(
                connect=min(3.0, self.timeout_seconds),
                read=self.timeout_seconds,
                write=self.timeout_seconds,
                pool=self.timeout_seconds,
            )
            self._client = httpx.AsyncClient(
                base_url=self.base_url or "http://legacy-unconfigured",
                timeout=timeout,
                transport=self._transport,
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:  # noqa: BLE001
                pass
            self._client = None

    def _mark_failed(self, message: str) -> None:
        self.degraded = True
        self.last_error = message[:300]
        self._consecutive_failures += 1
        if self._circuit_enabled and self._consecutive_failures >= self._circuit_threshold:
            self._circuit_open_until = time.monotonic() + self._circuit_recovery
            logger.warning(
                "旧引擎(%s)连续失败 %s 次，熔断 %.0fs：%s",
                self.name,
                self._consecutive_failures,
                self._circuit_recovery,
                message,
            )
        else:
            logger.warning("旧引擎(%s)异常：%s", self.name, message)

    def _mark_ok(self) -> None:
        self.degraded = False
        self.last_error = ""
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0
        self.last_success_at = utcnow()

    @property
    def circuit_open(self) -> bool:
        return bool(self._circuit_enabled and time.monotonic() < self._circuit_open_until)

    def _raise_if_circuit_open(self) -> None:
        if self.circuit_open:
            remaining = max(0.0, self._circuit_open_until - time.monotonic())
            raise LegacyUnavailable(f"旧引擎熔断中（{remaining:.0f}s 后重试）")

    def status(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "configured": self.configured,
            "base_url": self.base_url,
            "logged_in": self._logged_in,
            "degraded": self.degraded,
            "last_error": self.last_error,
            "last_success_at": to_local_iso(self.last_success_at),
            "login_count": self.login_count,
            # 新增：熔断可观测
            "circuit_open": self.circuit_open,
            "consecutive_failures": self._consecutive_failures,
        }

    # ------------------------------------------------------------------ 登录
    async def login(self, *, timeout_seconds: float | None = None) -> dict[str, Any]:
        """登录旧服务；成功返回登录响应 JSON。"""
        if not self.configured:
            raise LegacyUnavailable("旧引擎服务账号未配置（LEGACY_USERNAME/LEGACY_PASSWORD）")
        self._raise_if_circuit_open()
        async with self._login_lock:
            try:
                response = await self.client.post(
                    "/api/login",
                    json={"username": self.username, "password": self.password},
                    timeout=timeout_seconds or self.timeout_seconds,
                )
            except httpx.TimeoutException as exc:
                self._mark_failed("旧引擎登录超时")
                raise LegacyUnavailable("旧引擎登录超时", timeout=True) from exc
            except httpx.HTTPError as exc:
                self._mark_failed(f"旧引擎登录网络异常：{exc}")
                raise LegacyUnavailable("旧引擎登录网络异常") from exc
            try:
                data = response.json()
            except Exception:  # noqa: BLE001
                data = {}
            if response.status_code in (401, 403):
                self._mark_failed(f"旧引擎账号校验失败 HTTP {response.status_code}")
                raise LegacyAuthError("旧系统账号或密码错误")
            if response.status_code != 200 or not (isinstance(data, dict) and data.get("ok")):
                self._mark_failed(f"旧引擎登录失败 HTTP {response.status_code}")
                raise LegacyUnavailable("旧引擎服务账号登录失败")
            self._logged_in = True
            self.login_count += 1
            self._mark_ok()
            logger.info("旧引擎(%s)登录成功", self.name)
            return data if isinstance(data, dict) else {}

    async def ensure_login(self) -> None:
        if self._logged_in:
            return
        await self.login()

    async def try_login_silent(self) -> bool:
        """启动时后台登录，失败不阻塞服务启动。"""
        try:
            await self.login(timeout_seconds=min(self.timeout_seconds, 5.0))
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("旧引擎(%s)启动登录失败（服务继续启动）：%s", self.name, exc)
            return False

    # ------------------------------------------------------------------ 请求
    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """带一次重登的请求；网络/超时错误统一抛 LegacyUnavailable。"""
        self._raise_if_circuit_open()
        for attempt in (1, 2):
            try:
                if not self._logged_in:
                    await self.ensure_login()
                response = await self.client.request(method, path, **kwargs)
            except httpx.TimeoutException as exc:
                self._mark_failed(f"旧引擎请求超时：{path}")
                raise LegacyUnavailable("旧引擎请求超时", timeout=True) from exc
            except httpx.HTTPError as exc:
                self._mark_failed(f"旧引擎网络异常：{exc}")
                raise LegacyUnavailable("旧引擎网络异常") from exc

            if response.status_code in (401, 403) and attempt == 1:
                logger.info("旧引擎(%s)登录态失效，重新登录", self.name)
                self._logged_in = False
                continue
            if response.status_code >= 500:
                self._mark_failed(f"旧引擎 HTTP {response.status_code}")
                raise LegacyUnavailable(f"旧引擎 HTTP {response.status_code}")
            self._mark_ok()
            return response
        raise LegacyUnavailable("旧引擎鉴权失败")

    async def search(self, query: str, limit: int = 24) -> dict[str, Any]:
        """调用 GET /api/search，原样返回旧 JSON dict。"""
        response = await self._request(
            "GET",
            "/api/search",
            params={"q": query, "limit": max(1, min(50, int(limit or 24)))},
        )
        try:
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            self._mark_failed("旧引擎返回非 JSON")
            raise LegacyUnavailable("旧引擎返回非 JSON") from exc
        if not isinstance(data, dict):
            raise LegacyUnavailable("旧引擎返回结构异常")
        if data.get("ok") is False and not data.get("results"):
            raise LegacyUnavailable("旧引擎检索失败")
        return data

    async def proxy(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any | None = None,
    ) -> tuple[int, Any]:
        """旧后台代理请求：返回 (status_code, JSON body)。"""
        kwargs: dict[str, Any] = {}
        if params:
            kwargs["params"] = {k: v for k, v in params.items() if v is not None}
        if json_body is not None:
            kwargs["json"] = json_body
        response = await self._request(method, path, **kwargs)
        try:
            return response.status_code, response.json()
        except Exception:  # noqa: BLE001
            return response.status_code, {"ok": False, "error": "旧引擎返回非 JSON"}

    # ------------------------------------------------------------------ 健康检查
    async def health(self, *, force: bool = False) -> dict[str, Any]:
        """轻量健康检查（登录探测，结果缓存 30 秒）。"""
        now = utcnow()
        if (
            not force
            and self._health_checked_at is not None
            and (now - self._health_checked_at).total_seconds() < 30
        ):
            return {"ok": bool(self._health_ok), "degraded": self.degraded, "cached": True}
        if not self.configured:
            self._health_checked_at = now
            self._health_ok = False
            return {"ok": False, "degraded": self.degraded, "reason": "not_configured"}
        try:
            await self.login(
                timeout_seconds=min(self.settings.LEGACY_HEALTH_TIMEOUT_SECONDS, self.timeout_seconds)
            )
            self._health_ok = True
        except Exception:  # noqa: BLE001
            self._health_ok = False
        self._health_checked_at = utcnow()
        return {"ok": bool(self._health_ok), "degraded": self.degraded, "cached": False}
