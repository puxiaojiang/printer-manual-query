"""缓存管理接口（docs/02 第 6.6 节）：stats / refresh / keys。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import client_ip, get_db, require_admin
from app.core.errors import BadRequestError
from app.schemas.admin import CacheRefreshRequest
from app.services.audit import add_audit

router = APIRouter(prefix="/cache", tags=["admin-cache"])


@router.get("/stats")
async def cache_stats(
    request: Request,
    _admin: dict = Depends(require_admin),
) -> dict:
    stats = await request.app.state.cache.stats()
    return {"ok": True, **stats}


@router.get("/keys")
async def cache_keys(
    request: Request,
    pattern: str = Query("", max_length=100),
    limit: int = Query(200, ge=1, le=200),
    _admin: dict = Depends(require_admin),
) -> dict:
    items = await request.app.state.cache.keys(pattern, limit)
    return {"ok": True, "items": items, "count": len(items)}


@router.post("/refresh")
async def cache_refresh(
    body: CacheRefreshRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    service = request.app.state.cache
    if body.all:
        invalidated = await service.clear()
    elif any([body.query, body.brand, body.model, body.code]):
        invalidated = await service.invalidate(
            query=body.query,
            brand=body.brand,
            model=body.model,
            code=body.code,
        )
    else:
        raise BadRequestError("请提供 query/brand/model/code 或 all=true")
    await add_audit(
        db,
        actor=admin["username"],
        action="refresh_cache",
        target="redis",
        detail={
            "query": body.query,
            "brand": body.brand,
            "model": body.model,
            "code": body.code,
            "all": body.all,
            "invalidated": len(invalidated),
        },
        client_ip=client_ip(request),
    )
    await db.commit()
    return {"ok": True, "invalidated": len(invalidated), "keys": invalidated}
