"""FastAPI 依赖：数据库会话、配置、Redis、设备 Token、管理员 Cookie。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AuthRequiredError, ForbiddenError
from app.core.security import TokenError, decode_token
from app.db.models import AdminUser


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_metrics(request: Request):
    return request.app.state.metrics


def get_redis(request: Request):
    return getattr(request.app.state, "redis", None)


def get_request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "") or "")


def client_ip(request: Request) -> str:
    """真实客户端 IP（优先 X-Forwarded-For 第一跳，Nginx 已配置）。"""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host or ""
    return ""


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """请求级数据库会话（自动回滚；提交由业务代码显式负责）。"""
    sessionmaker = request.app.state.sessionmaker
    session: AsyncSession = sessionmaker()
    try:
        yield session
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


@dataclass
class DeviceContext:
    """App 设备身份（来自 Bearer Token）。"""

    device_id: str
    username: str
    display_name: str
    role: str
    claims: dict


def _extract_bearer(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return header.strip()


async def get_device(request: Request, settings: Settings = Depends(get_settings)) -> DeviceContext:
    """校验 App 设备 Token（scope=app），失败 401。"""
    token = _extract_bearer(request)
    if not token:
        raise AuthRequiredError("缺少访问令牌，请先登录")
    try:
        claims = decode_token(token, settings.AUTH_SECRET, required_scope="app")
    except TokenError as exc:
        if exc.code == "forbidden":
            raise ForbiddenError(exc.message) from exc
        raise AuthRequiredError(exc.message) from exc
    return DeviceContext(
        device_id=str(claims.get("device_id") or claims.get("sub") or ""),
        username=str(claims.get("username") or ""),
        display_name=str(claims.get("display_name") or ""),
        role=str(claims.get("role") or "user"),
        claims=claims,
    )


async def require_admin(
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """校验管理员 Cookie（scope=admin，且账号 active / token_version 匹配）。"""
    token = request.cookies.get(settings.ADMIN_COOKIE_NAME, "")
    if not token:
        raise AuthRequiredError("管理员未登录")
    try:
        claims = decode_token(token, settings.AUTH_SECRET, required_scope="admin")
    except TokenError as exc:
        if exc.code == "forbidden":
            raise ForbiddenError(exc.message) from exc
        raise AuthRequiredError(exc.message) from exc

    username = str(claims.get("sub") or "")
    user = (
        await db.execute(select(AdminUser).where(AdminUser.username == username))
    ).scalar_one_or_none()
    if user is None or user.status != "active":
        raise AuthRequiredError("管理员账号不可用，请重新登录")
    if int(claims.get("ver", 0)) != int(user.token_version or 0):
        raise AuthRequiredError("登录状态已失效，请重新登录")
    return {
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "user": user,
    }
