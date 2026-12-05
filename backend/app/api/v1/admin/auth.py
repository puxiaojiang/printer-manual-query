"""管理后台认证（docs/02 第 6.1 节）：PBKDF2 校验 + HMAC 签名 Cookie mh_admin_session。"""

from __future__ import annotations

import asyncio
import hashlib

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import client_ip, get_db, require_admin
from app.core.errors import AuthRequiredError, ForbiddenError, RateLimitedError
from app.core.security import create_admin_session_token, verify_password
from app.core.utils import utcnow
from app.db.models import AdminUser
from app.schemas.auth import AdminLoginRequest
from app.services.serializers import admin_user_dict

router = APIRouter(prefix="/auth", tags=["admin-auth"])


def _login_fail_key(settings, username: str, ip: str) -> str:
    """登录失败计数键：username+IP 做 hash，避免把账号明文写进 Redis 键。"""
    digest = hashlib.sha256(f"{username.strip().lower()}|{ip}".encode("utf-8")).hexdigest()[:32]
    return f"{settings.CACHE_KEY_PREFIX}admin:loginfail:{digest}"


async def _enforce_login_limit(request: Request, username: str, ip: str) -> None:
    """窗口内失败次数超限直接 429，避免 PBKDF2 被暴力请求打满 CPU（Redis fail-open）。"""
    settings = request.app.state.settings
    redis = getattr(request.app.state, "redis", None)
    limit = int(settings.ADMIN_LOGIN_MAX_FAILURES or 0)
    if redis is None or limit <= 0:
        return
    try:
        count = int(await redis.get(_login_fail_key(settings, username, ip)) or 0)
    except Exception:  # noqa: BLE001 - Redis 故障 fail-open
        return
    if count >= limit:
        raise RateLimitedError(
            int(settings.ADMIN_LOGIN_FAILURE_WINDOW_SECONDS or 300),
            "登录尝试次数过多，请稍后再试",
        )


async def _record_login_failure(request: Request, username: str, ip: str) -> None:
    settings = request.app.state.settings
    redis = getattr(request.app.state, "redis", None)
    if redis is None:
        return
    try:
        key = _login_fail_key(settings, username, ip)
        async with redis.pipeline(transaction=False) as pipe:
            pipe.incr(key)
            pipe.expire(key, int(settings.ADMIN_LOGIN_FAILURE_WINDOW_SECONDS or 300))
            await pipe.execute()
    except Exception:  # noqa: BLE001
        pass


async def _clear_login_failures(request: Request, username: str, ip: str) -> None:
    settings = request.app.state.settings
    redis = getattr(request.app.state, "redis", None)
    if redis is None:
        return
    try:
        await redis.delete(_login_fail_key(settings, username, ip))
    except Exception:  # noqa: BLE001
        pass


def _cookie_kwargs(request: Request) -> dict:
    settings = request.app.state.settings
    return {
        "key": settings.ADMIN_COOKIE_NAME,
        "httponly": True,
        "samesite": "lax",
        "secure": settings.ADMIN_COOKIE_SECURE,
        "path": "/",
    }


@router.post("/login")
async def admin_login(
    body: AdminLoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict:
    settings = request.app.state.settings
    ip = client_ip(request)
    await _enforce_login_limit(request, body.username, ip)
    user = (
        await db.execute(select(AdminUser).where(AdminUser.username == body.username))
    ).scalar_one_or_none()
    # 新增：PBKDF2 200k 次约 50–150ms，放线程池执行，避免阻塞事件循环。
    password_ok = False
    if user is not None:
        password_ok = await asyncio.to_thread(
            verify_password, body.password, user.password_hash, user.salt, user.iterations
        )
    if user is None or not password_ok:
        await _record_login_failure(request, body.username, ip)
        raise AuthRequiredError("用户名或密码错误")
    if user.status != "active":
        raise ForbiddenError("账号已被禁用")
    await _clear_login_failures(request, body.username, ip)
    user.last_login_at = utcnow()
    await db.commit()
    token = create_admin_session_token(
        username=user.username,
        role=user.role,
        display_name=user.display_name,
        secret=settings.AUTH_SECRET,
        ttl_seconds=settings.ADMIN_SESSION_TTL_SECONDS,
        token_version=user.token_version,
    )
    kwargs = _cookie_kwargs(request)
    response.set_cookie(value=token, max_age=settings.ADMIN_SESSION_TTL_SECONDS, **kwargs)
    return {"ok": True, "user": {"username": user.username, "display_name": user.display_name, "role": user.role}}


@router.post("/logout")
async def admin_logout(request: Request, response: Response) -> dict:
    kwargs = _cookie_kwargs(request)
    response.delete_cookie(key=kwargs["key"], path="/", secure=kwargs["secure"], httponly=True, samesite="lax")
    return {"ok": True}


@router.get("/me")
async def admin_me(admin: dict = Depends(require_admin)) -> dict:
    return {
        "ok": True,
        "user": {
            "username": admin["username"],
            "display_name": admin["display_name"],
            "role": admin["role"],
        },
    }


@router.get("/users/current")
async def admin_current_user(
    request: Request,
    admin: dict = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """管理端账号详情（新增，便于前端展示）。"""
    settings = request.app.state.settings
    return {
        "ok": True,
        "user": admin_user_dict(admin["user"], settings.TZ),
    }
