"""App 埋点上报接口（docs/02 第 4 节）：POST /api/v2/telemetry。

主要场景：本地 SQLite 命中（source=local）不发搜索请求，由 App 批量上报；
后端只写埋点日志与客户端版本，不触发检索。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import DeviceContext, client_ip, get_db, get_device
from app.core.errors import ValidationAppError
from app.schemas.telemetry import TelemetryBatch

router = APIRouter(prefix="/telemetry", tags=["v2-telemetry"])


@router.post("")
async def telemetry(
    body: TelemetryBatch,
    request: Request,
    device: DeviceContext = Depends(get_device),
    db: AsyncSession = Depends(get_db),
) -> dict:
    settings = request.app.state.settings
    if len(body.events) > settings.TELEMETRY_BATCH_MAX:
        raise ValidationAppError(
            f"单批事件不能超过 {settings.TELEMETRY_BATCH_MAX} 条",
            details=[
                {
                    "field": "events",
                    "message": f"最多 {settings.TELEMETRY_BATCH_MAX} 条",
                    "type": "too_long",
                }
            ],
        )
    result = await request.app.state.telemetry.ingest(
        db,
        body.events,
        device_id=device.device_id,
        client_ip=client_ip(request),
        default_app_version=str(device.claims.get("app_version") or ""),
        default_offline_version="",
    )
    return result
