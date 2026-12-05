"""App 埋点上报服务（本地命中 source=local 等事件写入 search_logs + 客户端版本）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.utils import normalize_query_key, normalize_text, utcnow
from app.db.models import ClientVersion, SearchLog
from app.schemas.telemetry import TelemetryEvent

logger = get_logger("telemetry")


class TelemetryService:
    """批量埋点入库（不写缓存、不触发搜索）。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def ingest(
        self,
        db: AsyncSession,
        events: list[TelemetryEvent],
        *,
        device_id: str = "",
        client_ip: str = "",
        default_app_version: str = "",
        default_offline_version: str = "",
    ) -> dict[str, Any]:
        if not self.settings.TELEMETRY_ENABLED:
            return {"ok": True, "accepted": 0, "disabled": True}

        accepted = 0
        latest_app_version = default_app_version
        latest_offline_version = default_offline_version
        for event in events:
            app_version = event.app_version or default_app_version
            offline_version = event.offline_version or default_offline_version
            if event.app_version:
                latest_app_version = event.app_version
            if event.offline_version:
                latest_offline_version = event.offline_version
            if event.type == "search":
                log = SearchLog(
                    request_id=f"tel_{utcnow().strftime('%Y%m%d%H%M%S%f')}",
                    device_id=device_id,
                    username="",
                    query=normalize_text(event.query),
                    normalized_query=normalize_query_key(event.query),
                    brand=normalize_text(event.brand),
                    model=normalize_text(event.model),
                    code=normalize_text(event.code),
                    source=event.source,
                    source_detail="telemetry",
                    success=bool(event.success),
                    elapsed_ms=int(event.elapsed_ms),
                    cached=event.source == "cache",
                    throttled=False,
                    throttle_reason="",
                    ai_attempted=event.source in ("ai_fallback", "ai_failed"),
                    ai_ok=event.source == "ai_fallback",
                    ai_error="",
                    app_version=app_version,
                    offline_version=offline_version,
                    platform="",
                    client_ip=client_ip,
                    user_agent="",
                    created_at=event.created_at or utcnow(),
                )
                db.add(log)
                accepted += 1
            else:
                # 非搜索事件（如 page_view/offline）仍计入接收数，但不落 search_logs
                accepted += 1

        if device_id:
            await self._upsert_client(
                db,
                device_id=device_id,
                app_version=latest_app_version,
                offline_version=latest_offline_version,
                client_ip=client_ip,
            )
        await db.commit()
        logger.info("埋点上报 device=%s accepted=%s", device_id, accepted)
        return {"ok": True, "accepted": accepted}

    async def _upsert_client(
        self,
        db: AsyncSession,
        *,
        device_id: str,
        app_version: str,
        offline_version: str,
        client_ip: str,
    ) -> None:
        now = utcnow()
        row = await db.get(ClientVersion, device_id)
        if row is None:
            db.add(
                ClientVersion(
                    device_id=device_id,
                    app_version=app_version or "",
                    offline_version=offline_version or "",
                    first_seen=now,
                    last_seen=now,
                    report_count=1,
                    last_ip=client_ip or "",
                )
            )
        else:
            row.last_seen = now
            row.report_count = int(row.report_count or 0) + 1
            if app_version:
                row.app_version = app_version
            if offline_version:
                row.offline_version = offline_version
            if client_ip:
                row.last_ip = client_ip
