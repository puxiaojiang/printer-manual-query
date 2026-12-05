"""旧后台兼容代理（docs/02 第 6.7 节）：服务账号登录旧系统后原样透传。

未配置 LEGACY_ADMIN_USERNAME/PASSWORD → 503 dependency_unavailable（前端展示配置提示）。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app.core.deps import require_admin
from app.core.errors import BadRequestError, DependencyUnavailableError
from fastapi import Depends

from app.services.legacy_client import LegacyUnavailable

router = APIRouter(prefix="/legacy", tags=["admin-legacy"], dependencies=[Depends(require_admin)])


def _client(request: Request):
    client = request.app.state.legacy_admin
    if not client.configured:
        raise DependencyUnavailableError(
            "未配置旧后台代理账号 LEGACY_ADMIN_USERNAME/PASSWORD，旧后台功能不可用"
        )
    return client


async def _proxy(
    request: Request,
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any | None = None,
) -> JSONResponse:
    client = _client(request)
    try:
        status_code, data = await client.proxy(method, path, params=params, json_body=json_body)
    except LegacyUnavailable as exc:
        raise DependencyUnavailableError(f"旧后台服务不可用：{exc}") from exc
    if not isinstance(data, (dict, list)):
        raise DependencyUnavailableError("旧后台返回结构异常")
    return JSONResponse(status_code=status_code, content=data)


# ---------------------------------------------------------------------------- GET
@router.get("/users")
async def legacy_users(request: Request, status: str | None = Query(None)) -> JSONResponse:
    return await _proxy(request, "GET", "/api/admin/users", params={"status": status})


@router.get("/announcements")
async def legacy_announcements(request: Request) -> JSONResponse:
    return await _proxy(request, "GET", "/api/admin/announcements")


@router.get("/activity")
async def legacy_activity(
    request: Request,
    days: int | None = Query(None),
    username: str | None = Query(None),
    limit: int | None = Query(None),
) -> JSONResponse:
    return await _proxy(
        request,
        "GET",
        "/api/admin/activity",
        params={"days": days, "username": username, "limit": limit},
    )


@router.get("/manual-requests")
async def legacy_manual_requests(request: Request) -> JSONResponse:
    return await _proxy(request, "GET", "/api/manual-requests")


@router.get("/dashboard")
async def legacy_dashboard(request: Request) -> JSONResponse:
    return await _proxy(request, "GET", "/api/dashboard")


# ---------------------------------------------------------------------------- POST
@router.post("/user/status")
async def legacy_user_status(request: Request) -> JSONResponse:
    body = await _read_json(request)
    return await _proxy(request, "POST", "/api/admin/user/status", json_body=body)


@router.post("/user/delete")
async def legacy_user_delete(request: Request) -> JSONResponse:
    body = await _read_json(request)
    return await _proxy(request, "POST", "/api/admin/user/delete", json_body=body)


@router.post("/announcement")
async def legacy_announcement(request: Request) -> JSONResponse:
    body = await _read_json(request)
    return await _proxy(request, "POST", "/api/admin/announcement", json_body=body)


@router.post("/announcement/status")
async def legacy_announcement_status(request: Request) -> JSONResponse:
    body = await _read_json(request)
    return await _proxy(request, "POST", "/api/admin/announcement/status", json_body=body)


async def _read_json(request: Request) -> Any:
    try:
        return await request.json()
    except Exception as exc:  # noqa: BLE001
        raise BadRequestError("请求体必须是 JSON") from exc
