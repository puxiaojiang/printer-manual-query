"""App 鉴权接口（docs/02 第 4 节）：
- POST /api/v2/auth/login：代理旧登录验证后签发设备 Token（7 天）
- POST /api/v2/auth/device：X-App-Key 设备注册
- GET  /api/v2/auth/me、POST /api/v2/auth/refresh
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import DeviceContext, get_db, get_device
from app.core.errors import AuthRequiredError, DependencyUnavailableError, ForbiddenError
from app.core.security import create_app_token, decode_token
from app.core.utils import to_local_iso, utcnow
from app.schemas.auth import DeviceRegisterRequest, LoginRequest
from app.services.legacy_client import LegacyAuthError, LegacyClient, LegacyUnavailable

router = APIRouter(prefix="/auth", tags=["v2-auth"])


@router.post("/login")
async def app_login(
    body: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """用旧系统账号密码验证（旧引擎 /api/login），成功后签发新设备 Token。"""
    settings = request.app.state.settings
    device = body.device
    temp_client = LegacyClient(
        settings,
        username=body.username,
        password=body.password,
        name="login",
        transport=request.app.state.legacy_transport,
        timeout_seconds=settings.LEGACY_TIMEOUT_SECONDS,
    )
    try:
        data = await temp_client.login()
    except LegacyAuthError as exc:
        raise AuthRequiredError("用户名或密码错误") from exc
    except LegacyUnavailable as exc:
        raise DependencyUnavailableError(f"登录服务不可用：{exc}") from exc
    finally:
        await temp_client.close()

    user = data.get("user") if isinstance(data, dict) else None
    if not isinstance(user, dict):
        user = {"username": body.username, "display_name": "", "role": "user"}
    username = str(user.get("username") or body.username)
    display_name = str(user.get("display_name") or user.get("name") or username)
    role = str(user.get("role") or "user")
    device_id = device.device_id if device else ""
    token = create_app_token(
        username=username,
        display_name=display_name,
        device_id=device_id,
        secret=settings.AUTH_SECRET,
        ttl_seconds=settings.APP_TOKEN_TTL_SECONDS,
        platform=device.platform if device else "",
        app_version=device.app_version if device else "",
    )
    # 登录即视为一次客户端心跳（版本上报）
    if device_id:
        await request.app.state.offline.report_client(
            db,
            device_id=device_id,
            app_version=device.app_version if device else "",
            offline_version=device.offline_version if device else "",
            platform=device.platform if device else "",
            client_ip=request.client.host if request.client else "",
        )
        await db.commit()
    return {
        "ok": True,
        "token": token,
        "token_type": "Bearer",
        "expires_in": settings.APP_TOKEN_TTL_SECONDS,
        "user": {"username": username, "display_name": display_name, "role": role},
    }


@router.post("/device")
async def register_device(
    body: DeviceRegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """设备注册：校验 X-App-Key 后签发匿名设备 Token。"""
    settings = request.app.state.settings
    provided = request.headers.get("X-App-Key", "")
    if not provided or not hmac.compare_digest(provided, settings.APP_API_KEY):
        raise AuthRequiredError("X-App-Key 校验失败")
    token = create_app_token(
        username="",
        display_name="",
        device_id=body.device_id,
        secret=settings.AUTH_SECRET,
        ttl_seconds=settings.APP_TOKEN_TTL_SECONDS,
        platform=body.platform,
        app_version=body.app_version,
    )
    await request.app.state.offline.report_client(
        db,
        device_id=body.device_id,
        app_version=body.app_version,
        offline_version=body.offline_version,
        platform=body.platform,
        client_ip=request.client.host if request.client else "",
    )
    await db.commit()
    latest = await request.app.state.offline.latest(db)
    return {
        "ok": True,
        "token": token,
        "token_type": "Bearer",
        "expires_in": settings.APP_TOKEN_TTL_SECONDS,
        "latest_offline_version": latest.version if latest is not None else "",
        "min_supported_app_version": settings.APP_MIN_SUPPORTED_VERSION,
        "server_time": to_local_iso(utcnow(), settings.TZ),
    }


@router.get("/me")
async def app_me(device: DeviceContext = Depends(get_device)) -> dict:
    return {
        "ok": True,
        "user": {
            "username": device.username,
            "display_name": device.display_name,
            "role": device.role,
        },
        "device_id": device.device_id,
    }


@router.post("/refresh")
async def refresh_token(request: Request, device: DeviceContext = Depends(get_device)) -> dict:
    """续签设备 Token（保留原 claims，重新计时 7 天）。"""
    settings = request.app.state.settings
    token = create_app_token(
        username=str(device.claims.get("username") or ""),
        display_name=str(device.claims.get("display_name") or ""),
        device_id=device.device_id,
        secret=settings.AUTH_SECRET,
        ttl_seconds=settings.APP_TOKEN_TTL_SECONDS,
        platform=str(device.claims.get("platform") or ""),
        app_version=str(device.claims.get("app_version") or ""),
    )
    return {
        "ok": True,
        "token": token,
        "token_type": "Bearer",
        "expires_in": settings.APP_TOKEN_TTL_SECONDS,
    }


@router.get("/debug/verify")
async def debug_verify(request: Request) -> dict:
    """仅用于本地调试：返回 Token 是否有效（生产建议由网关屏蔽）。"""
    settings = request.app.state.settings
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else header
    try:
        claims = decode_token(token, settings.AUTH_SECRET, required_scope="app")
    except Exception:  # noqa: BLE001
        raise ForbiddenError("Token 无效")
    return {"ok": True, "claims": {key: claims[key] for key in claims if key in ("sub", "device_id", "exp")}}
