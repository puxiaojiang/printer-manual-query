"""监控聚合服务：overview / slow-queries / logs / export / alerts（docs/02 第 6.5 节）。"""

from __future__ import annotations

import csv
import io
import time
from datetime import datetime, timedelta
from typing import Any, AsyncIterator

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.utils import local_day_start_utc, parse_datetime, utcnow
from app.db.models import ClientVersion, SearchLog
from app.services.serializers import search_log_dict
from app.services.settings_service import SettingsService

logger = get_logger("monitor")

EXPORT_COLUMNS = [
    "id",
    "created_at",
    "request_id",
    "query",
    "normalized_query",
    "brand",
    "model",
    "code",
    "source",
    "source_detail",
    "success",
    "elapsed_ms",
    "cached",
    "throttled",
    "ai_attempted",
    "ai_ok",
    "ai_error",
    "device_id",
    "username",
    "app_version",
    "offline_version",
    "platform",
    "client_ip",
]


def _percentile(sorted_values: list[int], ratio: float) -> int:
    if not sorted_values:
        return 0
    index = min(len(sorted_values) - 1, max(0, int(round((len(sorted_values) - 1) * ratio))))
    return int(sorted_values[index])


class MonitorService:
    """基于 search_logs / client_versions 的监控聚合。"""

    def __init__(
        self,
        settings: Settings,
        settings_service: SettingsService,
        metrics: Any | None = None,
    ) -> None:
        self.settings = settings
        self.settings_service = settings_service
        self.metrics = metrics
        # 新增：overview 进程内短缓存（默认 15s），降低 20+ 条顺序 SQL 的重复压力。
        self._overview_cache: dict[tuple[str, str | None, str | None], tuple[float, dict[str, Any]]] = {}

    # ------------------------------------------------------------------ 时间范围
    def range_bounds(
        self,
        range_: str = "today",
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> tuple[datetime, datetime]:
        now = utcnow()
        if range_ == "week":
            return now - timedelta(days=7), now
        if range_ == "custom":
            start = parse_datetime(date_from, self.settings.TZ) or (now - timedelta(days=1))
            end = parse_datetime(date_to, self.settings.TZ) or now
            if end < start:
                start, end = end, start
            return start, end
        return local_day_start_utc(now, self.settings.TZ), now

    @staticmethod
    def _window(start: datetime, end: datetime):
        return and_(SearchLog.created_at >= start, SearchLog.created_at <= end)

    # ------------------------------------------------------------------ 概览
    async def overview(
        self,
        db: AsyncSession,
        *,
        range_: str = "today",
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> dict[str, Any]:
        cache_key = (range_, date_from, date_to)
        cache_ttl = float(self.settings.MONITOR_OVERVIEW_CACHE_SECONDS or 0)
        if cache_ttl > 0:
            cached = self._overview_cache.get(cache_key)
            if cached is not None and (time.monotonic() - cached[0]) < cache_ttl:
                return cached[1]
        start, end = self.range_bounds(range_, date_from, date_to)
        window = self._window(start, end)
        runtime = await self.settings_service.get_runtime(db)
        slow_threshold = int(runtime["slow_query_threshold_ms"])
        now = utcnow()
        today_start = local_day_start_utc(now, self.settings.TZ)

        total_requests = int(
            (await db.execute(select(func.count()).select_from(SearchLog).where(window))).scalar_one()
            or 0
        )
        today_searches = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(SearchLog.created_at >= today_start)
                )
            ).scalar_one()
            or 0
        )
        cached_count = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.cached.is_(True))
                )
            ).scalar_one()
            or 0
        )
        source_rows = (
            await db.execute(
                select(SearchLog.source, func.count())
                .where(window)
                .group_by(SearchLog.source)
                .order_by(func.count().desc())
            )
        ).all()
        source_distribution = [
            {"source": str(source or ""), "count": int(count)} for source, count in source_rows
        ]
        ai_fallback_count = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.source == "ai_fallback")
                )
            ).scalar_one()
            or 0
        )
        ai_failed = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.source == "ai_failed")
                )
            ).scalar_one()
            or 0
        )
        api_errors = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.success.is_(False))
                )
            ).scalar_one()
            or 0
        )
        # 口径（与 search_logs.success 对齐）：接口报错由 5xx/未捕获异常统计；
        # 进程内 metrics 记录累计 5xx 数，这里作为补充（跨重启归零，仅用于告警趋势）。
        if self.metrics is not None:
            try:
                api_errors += sum(
                    int(value)
                    for value in (self.metrics.snapshot().get("errors_total") or {}).values()
                )
            except Exception:  # noqa: BLE001
                pass
        throttled = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.throttled.is_(True))
                )
            ).scalar_one()
            or 0
        )
        timeouts = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(
                        window,
                        or_(
                            SearchLog.ai_error.ilike("%超时%"),
                            SearchLog.ai_error.ilike("%timeout%"),
                        ),
                    )
                )
            ).scalar_one()
            or 0
        )

        latency_row = (
            await db.execute(
                select(func.avg(SearchLog.elapsed_ms), func.max(SearchLog.elapsed_ms)).where(window)
            )
        ).one()
        avg_ms = int(latency_row[0] or 0)
        max_ms = int(latency_row[1] or 0)
        samples = (
            await db.execute(
                select(SearchLog.elapsed_ms)
                .where(window)
                .order_by(SearchLog.id.desc())
                .limit(20000)
            )
        ).scalars().all()
        sorted_samples = sorted(int(value or 0) for value in samples)

        slow_rows = (
            await db.execute(
                select(SearchLog)
                .where(window, SearchLog.elapsed_ms >= slow_threshold)
                .order_by(SearchLog.elapsed_ms.desc())
                .limit(10)
            )
        ).scalars().all()
        slow_count = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.elapsed_ms >= slow_threshold)
                )
            ).scalar_one()
            or 0
        )
        slow_queries = [
            {
                "id": item.id,
                "query": item.query,
                "elapsed_ms": item.elapsed_ms,
                "source": item.source,
                "created_at": search_log_dict(item, self.settings.TZ)["created_at"],
            }
            for item in slow_rows
        ]

        top_rows = (
            await db.execute(
                select(SearchLog.normalized_query, func.count().label("cnt"))
                .where(window, SearchLog.normalized_query != "")
                .group_by(SearchLog.normalized_query)
                .order_by(func.count().desc())
                .limit(20)
            )
        ).all()
        top_queries = [{"query": str(query), "count": int(count)} for query, count in top_rows]

        client_window = now - timedelta(minutes=self.settings.ONLINE_CLIENT_WINDOW_MINUTES)
        online_clients = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(ClientVersion)
                    .where(ClientVersion.last_seen >= client_window)
                )
            ).scalar_one()
            or 0
        )
        app_rows = (
            await db.execute(
                select(ClientVersion.app_version, func.count())
                .group_by(ClientVersion.app_version)
                .order_by(func.count().desc())
                .limit(10)
            )
        ).all()
        offline_rows = (
            await db.execute(
                select(ClientVersion.offline_version, func.count())
                .group_by(ClientVersion.offline_version)
                .order_by(func.count().desc())
                .limit(10)
            )
        ).all()

        trend = await self._trend(db, start, end)
        alerts = await self.alerts(db)

        result = {
            "ok": True,
            "range": range_,
            "from": start.isoformat(),
            "to": end.isoformat(),
            "kpis": {
                "total_requests": total_requests,
                "today_searches": today_searches,
                "cache_hit_rate": round(cached_count / total_requests, 4) if total_requests else 0.0,
                "ai_fallback_count": ai_fallback_count,
                "online_clients": online_clients,
            },
            "source_distribution": source_distribution,
            "top_queries": top_queries,
            "anomalies": {
                "ai_failed": ai_failed,
                "api_errors": api_errors,
                "timeouts": timeouts,
                "throttled": throttled,
            },
            "latency": {
                "avg_ms": avg_ms,
                "p50_ms": _percentile(sorted_samples, 0.5),
                "p95_ms": _percentile(sorted_samples, 0.95),
                "p99_ms": _percentile(sorted_samples, 0.99),
                "max_ms": max_ms,
                "slow_threshold_ms": slow_threshold,
                "slow_count": slow_count,
                "slow_queries": slow_queries,
            },
            "clients": {
                "online": online_clients,
                "app_versions": [
                    {"version": str(version or ""), "count": int(count)}
                    for version, count in app_rows
                ],
                "offline_versions": [
                    {"version": str(version or ""), "count": int(count)}
                    for version, count in offline_rows
                ],
            },
            "trend": trend,
            "alerts": alerts,
        }
        if cache_ttl > 0:
            # 简单容量保护：最多保留 32 个时间范围组合
            if len(self._overview_cache) >= 32:
                self._overview_cache.clear()
            self._overview_cache[cache_key] = (time.monotonic(), result)
        return result

    async def _trend(self, db: AsyncSession, start: datetime, end: datetime) -> list[dict[str, Any]]:
        date_expr = func.date(SearchLog.created_at)
        rows = (
            await db.execute(
                select(
                    date_expr.label("day"),
                    func.count().label("requests"),
                    func.sum(case((SearchLog.source == "ai_fallback", 1), else_=0)).label("ai_fallback"),
                    func.sum(case((SearchLog.cached.is_(True), 1), else_=0)).label("cached"),
                )
                .where(self._window(start, end))
                .group_by(date_expr)
                .order_by(date_expr)
            )
        ).all()
        trend: list[dict[str, Any]] = []
        for day, requests, ai_fallback, cached in rows:
            total = int(requests or 0)
            trend.append(
                {
                    "date": str(day),
                    "requests": total,
                    "ai_fallback": int(ai_fallback or 0),
                    "cache_hit_rate": round(int(cached or 0) / total, 4) if total else 0.0,
                }
            )
        return trend

    # ------------------------------------------------------------------ 慢查询
    async def slow_queries(
        self,
        db: AsyncSession,
        *,
        limit: int = 50,
        threshold_ms: int | None = None,
    ) -> dict[str, Any]:
        if threshold_ms is None:
            threshold_ms = await self.settings_service.get_slow_threshold(db)
        rows = (
            await db.execute(
                select(SearchLog)
                .where(SearchLog.elapsed_ms >= int(threshold_ms))
                .order_by(SearchLog.elapsed_ms.desc(), SearchLog.id.desc())
                .limit(max(1, min(500, limit)))
            )
        ).scalars().all()
        return {
            "ok": True,
            "threshold_ms": int(threshold_ms),
            "items": [search_log_dict(item, self.settings.TZ) for item in rows],
            "total": len(rows),
        }

    # ------------------------------------------------------------------ 日志分页
    def _log_conditions(
        self,
        *,
        source: str | None,
        success: str | bool | None,
        q: str | None,
        date_from: datetime | None,
        date_to: datetime | None,
    ) -> list:
        conditions = []
        if source:
            conditions.append(SearchLog.source == source)
        if success is not None and success != "":
            if isinstance(success, str):
                flag = success.lower() in ("1", "true", "yes")
            else:
                flag = bool(success)
            conditions.append(SearchLog.success.is_(flag))
        if q:
            like = f"%{q.strip()}%"
            conditions.append(
                or_(
                    SearchLog.query.ilike(like),
                    SearchLog.normalized_query.ilike(like),
                    SearchLog.brand.ilike(like),
                    SearchLog.model.ilike(like),
                    SearchLog.code.ilike(like),
                    SearchLog.device_id.ilike(like),
                )
            )
        if date_from is not None:
            conditions.append(SearchLog.created_at >= date_from)
        if date_to is not None:
            conditions.append(SearchLog.created_at <= date_to)
        return conditions

    async def logs(
        self,
        db: AsyncSession,
        *,
        source: str | None = None,
        success: str | bool | None = None,
        q: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        conditions = self._log_conditions(
            source=source, success=success, q=q, date_from=date_from, date_to=date_to
        )
        stmt = select(SearchLog)
        count_stmt = select(func.count()).select_from(SearchLog)
        for condition in conditions:
            stmt = stmt.where(condition)
            count_stmt = count_stmt.where(condition)
        total = int((await db.execute(count_stmt)).scalar_one() or 0)
        stmt = (
            stmt.order_by(SearchLog.created_at.desc(), SearchLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return {
            "ok": True,
            "items": [search_log_dict(item, self.settings.TZ) for item in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def export_csv(
        self,
        db: AsyncSession,
        *,
        source: str | None = None,
        success: str | bool | None = None,
        q: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        batch_size: int = 1000,
    ) -> AsyncIterator[str]:
        """流式导出 CSV（路由在首行前加 UTF-8 BOM）。"""
        conditions = self._log_conditions(
            source=source, success=success, q=q, date_from=date_from, date_to=date_to
        )
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        yield buffer.getvalue()

        last_id: int | None = None
        while True:
            stmt = select(SearchLog)
            for condition in conditions:
                stmt = stmt.where(condition)
            if last_id is not None:
                stmt = stmt.where(SearchLog.id < last_id)
            stmt = stmt.order_by(SearchLog.id.desc()).limit(batch_size)
            rows = (await db.execute(stmt)).scalars().all()
            if not rows:
                break
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
            for item in rows:
                data = search_log_dict(item, self.settings.TZ)
                data["success"] = "true" if data["success"] else "false"
                data["cached"] = "true" if data["cached"] else "false"
                data["throttled"] = "true" if data["throttled"] else "false"
                data["ai_attempted"] = "true" if data["ai_attempted"] else "false"
                data["ai_ok"] = "true" if data["ai_ok"] else "false"
                writer.writerow(data)
            yield buffer.getvalue()
            last_id = rows[-1].id
            if len(rows) < batch_size:
                break

    # ------------------------------------------------------------------ 告警
    async def _window_metrics(
        self,
        db: AsyncSession,
        start: datetime,
        end: datetime,
        slow_threshold: int,
    ) -> dict[str, int]:
        window = self._window(start, end)
        total = int(
            (await db.execute(select(func.count()).select_from(SearchLog).where(window))).scalar_one()
            or 0
        )
        ai_attempted = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.ai_attempted.is_(True))
                )
            ).scalar_one()
            or 0
        )
        ai_failed = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.source == "ai_failed")
                )
            ).scalar_one()
            or 0
        )
        slow = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.elapsed_ms >= slow_threshold)
                )
            ).scalar_one()
            or 0
        )
        throttled = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(SearchLog)
                    .where(window, SearchLog.throttled.is_(True))
                )
            ).scalar_one()
            or 0
        )
        return {
            "total": total,
            "ai_attempted": ai_attempted,
            "ai_failed": ai_failed,
            "slow": slow,
            "throttled": throttled,
        }

    async def alerts(self, db: AsyncSession) -> list[dict[str, Any]]:
        runtime = await self.settings_service.get_runtime(db)
        failure_threshold = float(runtime["alert_ai_failure_rate"])
        slow_factor = float(runtime["alert_slow_surge_factor"])
        ai_factor = float(runtime["alert_ai_volume_surge_factor"])
        slow_threshold = int(runtime["slow_query_threshold_ms"])
        window_minutes = max(1, int(self.settings.ALERT_WINDOW_MINUTES))
        now = utcnow()
        current_start = now - timedelta(minutes=window_minutes)
        previous_start = current_start - timedelta(minutes=window_minutes)

        current = await self._window_metrics(db, current_start, now, slow_threshold)
        previous = await self._window_metrics(db, previous_start, current_start, slow_threshold)
        alerts: list[dict[str, Any]] = []

        if current["ai_attempted"] >= 5:
            rate = current["ai_failed"] / current["ai_attempted"]
            if rate > failure_threshold:
                alerts.append(
                    {
                        "level": "warning",
                        "title": "AI 失败率偏高",
                        "message": f"近 {window_minutes} 分钟 AI 失败率 {rate:.0%}，超过阈值 {failure_threshold:.0%}",
                        "metric": "ai_failure_rate",
                        "value": round(rate, 4),
                        "threshold": failure_threshold,
                        "window_minutes": window_minutes,
                    }
                )
        if current["slow"] >= 5 and current["slow"] > max(1, previous["slow"]) * slow_factor:
            alerts.append(
                {
                    "level": "warning",
                    "title": "慢请求突增",
                    "message": f"近 {window_minutes} 分钟慢请求 {current['slow']} 次，为上窗口的 "
                    f"{current['slow'] / max(1, previous['slow']):.1f} 倍",
                    "metric": "slow_query_surge",
                    "value": current["slow"],
                    "threshold": slow_factor,
                    "window_minutes": window_minutes,
                }
            )
        if current["ai_attempted"] >= 5 and current["ai_attempted"] > max(1, previous["ai_attempted"]) * ai_factor:
            alerts.append(
                {
                    "level": "info",
                    "title": "AI 兜底量突增",
                    "message": f"近 {window_minutes} 分钟 AI 触发 {current['ai_attempted']} 次，"
                    f"为上窗口的 {current['ai_attempted'] / max(1, previous['ai_attempted']):.1f} 倍",
                    "metric": "ai_volume_surge",
                    "value": current["ai_attempted"],
                    "threshold": ai_factor,
                    "window_minutes": window_minutes,
                }
            )
        if current["throttled"] >= 10:
            alerts.append(
                {
                    "level": "info",
                    "title": "限流次数较多",
                    "message": f"近 {window_minutes} 分钟限流 {current['throttled']} 次",
                    "metric": "throttled",
                    "value": current["throttled"],
                    "threshold": 10,
                    "window_minutes": window_minutes,
                }
            )
        return alerts
