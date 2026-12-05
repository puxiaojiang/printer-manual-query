"""监控 / 日志 / 设置接口（docs/02 第 6.5 节）+ 手动日志清理（新增）。"""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, require_admin
from app.core.utils import parse_datetime
from app.services.log_cleanup import cleanup_once

router = APIRouter(prefix="/monitor", tags=["admin-monitor"])
logs_router = APIRouter(prefix="/logs", tags=["admin-logs"])


def _parse_to(value: str | None):
    parsed = parse_datetime(value) if value else None
    if parsed is not None and value and len(value.strip()) == 10:
        parsed = parsed + timedelta(days=1) - timedelta(seconds=1)
    return parsed


@router.get("/overview")
async def monitor_overview(
    request: Request,
    range: str = Query("today"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.monitor.overview(
        db, range_=range, date_from=date_from, date_to=date_to
    )


@router.get("/slow-queries")
async def monitor_slow_queries(
    request: Request,
    limit: int = Query(50, ge=1, le=500),
    threshold_ms: int | None = Query(None, ge=1, le=600000),
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.monitor.slow_queries(
        db, limit=limit, threshold_ms=threshold_ms
    )


@router.get("/logs")
async def monitor_logs(
    request: Request,
    source: str | None = Query(None),
    success: str | None = Query(None),
    q: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.monitor.logs(
        db,
        source=source or None,
        success=success,
        q=q,
        date_from=parse_datetime(date_from) if date_from else None,
        date_to=_parse_to(date_to),
        page=page,
        page_size=page_size,
    )


@router.get("/export.csv")
async def monitor_export(
    request: Request,
    source: str | None = Query(None),
    success: str | None = Query(None),
    q: str | None = Query(None),
    range: str = Query("today"),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    _admin: dict = Depends(require_admin),
) -> StreamingResponse:
    session_factory = request.app.state.sessionmaker
    service = request.app.state.monitor
    start = parse_datetime(date_from) if date_from else None
    end = _parse_to(date_to)
    if range and range != "custom" and start is None:
        start, _end = service.range_bounds(range)
    if end is None:
        end = None

    async def _iterate():
        yield "\ufeff"
        async with session_factory() as session:
            async for chunk in service.export_csv(
                session,
                source=source or None,
                success=success,
                q=q,
                date_from=start,
                date_to=end,
            ):
                yield chunk

    return StreamingResponse(
        _iterate(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="search_logs.csv"'},
    )


@router.get("/alerts")
async def monitor_alerts(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    alerts = await request.app.state.monitor.alerts(db)
    return {"ok": True, "items": alerts, "count": len(alerts)}


# ---------------------------------------------------------------------------- 手动清理（新增）
@logs_router.post("/cleanup")
async def manual_cleanup_logs(
    request: Request,
    retention_days: int | None = Query(None, ge=1, le=3650),
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    settings = request.app.state.settings
    runtime = await request.app.state.settings_service.get_runtime(db)
    # 结束当前读事务，避免清理任务在独立会话写库时被 SQLite 读锁阻塞
    await db.rollback()
    result = await cleanup_once(
        request.app.state.sessionmaker,
        settings,
        retention_days=retention_days or int(runtime["log_retention_days"]),
        actor=f"admin:{admin['username']}",
    )
    return {"ok": True, "result": result.as_dict()}
