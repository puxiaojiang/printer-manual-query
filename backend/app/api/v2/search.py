"""App 搜索接口（docs/02 第 3 节）：POST/GET /api/v2/search。

顺序：参数校验（Pydantic/参数函数）→ 鉴权（Depends(get_device)）→ 限流
→ 搜索编排（缓存 → PG → 旧引擎 → AI）。每次请求写 search_logs。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import DeviceContext, client_ip, get_db, get_device
from app.core.errors import RateLimitedError
from app.schemas.search import SearchRequest, validate_query_text
from app.services.search_service import SearchContext

router = APIRouter(prefix="/search", tags=["v2-search"])


def _context(
    request: Request,
    device: DeviceContext,
    *,
    query: str,
    limit: int,
    app_version: str = "",
    offline_version: str = "",
    platform: str = "",
) -> SearchContext:
    claims = device.claims or {}
    return SearchContext(
        query=query,
        limit=limit,
        request_id=str(getattr(request.state, "request_id", "") or ""),
        device_id=device.device_id,
        username=device.username,
        app_version=app_version or str(claims.get("app_version") or ""),
        offline_version=offline_version,
        platform=platform or str(claims.get("platform") or ""),
        client_ip=client_ip(request),
        user_agent=request.headers.get("User-Agent", ""),
    )


def _resolve_device_id(device: DeviceContext, requested: str) -> str:
    """新增：外部传入的 device_id 只能与 Token 内一致时采用，防止伪造设备号绕过限流。"""
    token_device = (device.device_id or "").strip()
    candidate = (requested or "").strip()
    if not candidate:
        return token_device
    if not token_device:
        return candidate
    return candidate if candidate == token_device else token_device


async def _run_search(
    request: Request,
    db: AsyncSession,
    ctx: SearchContext,
    response: Response,
) -> dict:
    rate_limiter = request.app.state.rate_limiter
    decision = await rate_limiter.check_search(ctx.device_id or ctx.username, ctx.client_ip)
    if not decision.allowed:
        await request.app.state.search.record_throttled(
            db, ctx, reason=decision.reason or "rate_limited", elapsed_ms=0
        )
        raise RateLimitedError(decision.retry_after)
    if decision.limit:
        response.headers["X-RateLimit-Limit"] = str(decision.limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, decision.remaining))
    result = await request.app.state.search.search(db, ctx)
    return result.response


@router.post("")
async def search_post(
    body: SearchRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    device: DeviceContext = Depends(get_device),
) -> dict:
    device_info = body.device
    ctx = _context(
        request,
        device,
        query=body.q,
        limit=body.limit,
        app_version=device_info.app_version if device_info else "",
        offline_version=device_info.offline_version if device_info else "",
        platform=device_info.platform if device_info else "",
    )
    if device_info and device_info.device_id:
        ctx.device_id = _resolve_device_id(device, device_info.device_id)
    return await _run_search(request, db, ctx, response)


@router.get("")
async def search_get(
    request: Request,
    response: Response,
    q: str = Query(..., description="查询文本"),
    limit: int = Query(24, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    device: DeviceContext = Depends(get_device),
) -> dict:
    query = validate_query_text(q)
    ctx = _context(
        request,
        device,
        query=query,
        limit=limit,
        app_version=request.headers.get("X-App-Version", ""),
        offline_version=request.headers.get("X-Offline-Version", ""),
    )
    header_device = request.headers.get("X-Device-Id", "")
    if header_device:
        ctx.device_id = _resolve_device_id(device, header_device)
    return await _run_search(request, db, ctx, response)
