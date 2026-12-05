"""搜索编排（docs/01 第 2.2 节、docs/02 第 3 节）。

严格顺序：
参数校验（路由/参数模型完成）→ 鉴权（依赖完成）→ 限流（路由完成）
→ Redis 缓存 → PG fault_cards → （LEGACY_SEARCH_ENABLED）旧引擎 HTTP
→ AI 兜底（超时/重试/熔断/额度/校验）→ 全部失败「暂无相关资料」。
每次请求写 search_logs；缓存分稳定/AI/负结果 TTL；Redis 故障 fail-open。
"""

from __future__ import annotations

import time
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import UpstreamAIError
from app.core.logging import get_logger
from app.core.metrics import Metrics
from app.core.rate_limit import RateLimiter
from app.core.utils import (
    ensure_utc,
    like_escape,
    normalize_code,
    normalize_query_key,
    truncate,
)
from app.db.models import FaultCard, SearchLog
from app.services.ai.service import AIService, AIServiceResult
from app.services.cache_service import TTL_AI, TTL_NEGATIVE, TTL_STABLE, CacheService
from app.services.compat_adapter import (
    adapt_legacy_search,
    analysis_dict,
    apply_analysis,
    apply_new_fields,
    default_offline_info,
    empty_legacy_payload,
    fault_card_from_ai_payload,
    fault_card_from_db,
    legacy_has_content,
    placeholder_fault_card,
)
from app.services.legacy_client import LegacyClient, LegacyUnavailable
from app.services.offline_service import OfflineService
from app.services.settings_service import SettingsService

logger = get_logger("search")


@dataclass
class SearchContext:
    """一次搜索请求的上下文（鉴权后由路由构造）。"""

    query: str
    limit: int = 24
    request_id: str = ""
    device_id: str = ""
    username: str = ""
    app_version: str = ""
    offline_version: str = ""
    platform: str = ""
    client_ip: str = ""
    user_agent: str = ""


@dataclass
class SearchResult:
    """搜索编排结果。"""

    response: dict[str, Any]
    source: str = ""
    source_detail: str = ""
    cached: bool = False
    elapsed_ms: int = 0
    ai_attempted: bool = False
    ai_ok: bool = False
    ai_error: str = ""
    warnings: list[str] = field(default_factory=list)


class SearchService:
    """缓存 → PG → 旧引擎 → AI 的顺序编排。"""

    def __init__(
        self,
        settings: Settings,
        *,
        cache: CacheService,
        legacy: LegacyClient,
        ai: AIService,
        rate_limiter: RateLimiter,
        settings_service: SettingsService,
        offline_service: OfflineService,
        metrics: Metrics | None = None,
    ) -> None:
        self.settings = settings
        self.cache = cache
        self.legacy = legacy
        self.ai = ai
        self.rate_limiter = rate_limiter
        self.settings_service = settings_service
        self.offline_service = offline_service
        self.metrics = metrics
        self.tz = settings.TZ

    # ------------------------------------------------------------------ 对外入口
    async def search(self, db: AsyncSession, ctx: SearchContext) -> SearchResult:
        started = time.perf_counter()
        query = ctx.query
        analysis = analysis_dict(query)
        offline_info = await self._offline_info(db, ctx)
        warnings: list[str] = []
        if self.metrics:
            self.metrics.inc("searches_total")

        # ---------------- ① Redis 缓存
        # 缓存键拼接正式库数据版本（max(updated_at)+count 哈希，30s 缓存）：
        # ETL/审核入库后即使主动失效遗漏，也会因版本变化自然切换到新键。
        library_version = ""
        if self.cache.enabled:
            try:
                library_version = await self.settings_service.get_library_version(db)
            except Exception:  # noqa: BLE001 - 版本读取失败退化为无版本键
                library_version = ""
        cache_key = (
            self.cache.key_for_search(query, ctx.limit, library_version)
            if self.cache.enabled
            else None
        )
        if cache_key is not None and self.cache.enabled:
            cached_payload, remaining_ttl = await self.cache.get_json(cache_key)
            if isinstance(cached_payload, dict):
                response = deepcopy(cached_payload)
                origin_detail = str(response.get("source_detail") or "redis")
                response["source"] = "cache"
                response["cached"] = True
                response["cache_ttl_seconds"] = int(remaining_ttl)
                response["request_id"] = ctx.request_id
                response["offline"] = offline_info
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                response["elapsed_ms"] = elapsed_ms
                # 口径：请求正常处理完成即 success=true（0 命中/AI 降级不算接口报错），
                # 「是否搜到」用 ai/source 表达；只有未捕获异常/5xx 才 success=false。
                ai_meta = response.get("ai") if isinstance(response.get("ai"), dict) else {}
                await self._write_log(
                    db,
                    ctx,
                    response,
                    analysis=analysis,
                    source="cache",
                    source_detail=origin_detail,
                    success=True,
                    cached=True,
                    elapsed_ms=elapsed_ms,
                    ai_attempted=bool(ai_meta.get("attempted")),
                    ai_ok=bool(ai_meta.get("ok")),
                    ai_error=str(ai_meta.get("error") or ""),
                )
                await db.commit()
                if self.metrics:
                    self.metrics.inc("search_source_total", "cache")
                return SearchResult(
                    response=response,
                    source="cache",
                    source_detail=origin_detail,
                    cached=True,
                    elapsed_ms=elapsed_ms,
                    ai_attempted=bool(ai_meta.get("attempted")),
                    ai_ok=bool(ai_meta.get("ok")),
                    ai_error=str(ai_meta.get("error") or ""),
                )

        cache_ttls = await self.settings_service.get_cache_ttls(db)
        corpus_stats = await self.settings_service.get_corpus_stats(db)

        # ---------------- ② PG fault_cards
        card = await self._find_fault_card(db, query, analysis)
        if card is not None:
            response = self._build_pg_response(query, analysis, card, corpus_stats, offline_info)
            ttl = self.cache.ttl_for(TTL_STABLE, cache_ttls)
            elapsed_ms = self._finalize_elapsed(response, started, ttl, ctx.request_id)
            await self._cache_response(
                cache_key,
                response,
                ttl,
                analysis=analysis,
                source_detail="pg_fault",
            )
            await self._write_log(
                db,
                ctx,
                response,
                analysis=analysis,
                source="database",
                source_detail="pg_fault",
                success=True,
                cached=False,
                elapsed_ms=elapsed_ms,
            )
            await db.commit()
            if self.metrics:
                self.metrics.inc("search_source_total", "database")
            return SearchResult(response=response, source="database", source_detail="pg_fault", elapsed_ms=elapsed_ms)

        # ---------------- ③ 旧引擎（过渡期）
        legacy_error = ""
        if self.settings.LEGACY_SEARCH_ENABLED and self.legacy.configured:
            try:
                legacy_payload = await self.legacy.search(query, ctx.limit)
            except LegacyUnavailable as exc:
                legacy_error = str(exc)
                warnings.append(f"旧引擎不可用：{truncate(legacy_error, 120)}")
            else:
                response = adapt_legacy_search(
                    legacy_payload,
                    request_id=ctx.request_id,
                    offline=offline_info,
                    warnings=warnings,
                    tz=self.tz,
                )
                if legacy_has_content(legacy_payload):
                    ttl = self.cache.ttl_for(TTL_STABLE, cache_ttls)
                    response["cache_ttl_seconds"] = ttl
                    await self._cache_response(
                        cache_key,
                        response,
                        ttl,
                        analysis=analysis,
                        source_detail="legacy",
                    )
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    await self._write_log(
                        db,
                        ctx,
                        response,
                        analysis=analysis,
                        source="database",
                        source_detail="legacy",
                        success=True,
                        cached=False,
                        elapsed_ms=elapsed_ms,
                    )
                    await db.commit()
                    if self.metrics:
                        self.metrics.inc("search_source_total", "database")
                    return SearchResult(
                        response=response,
                        source="database",
                        source_detail="legacy",
                        elapsed_ms=elapsed_ms,
                    )
                warnings.append("旧引擎未命中")
        else:
            warnings.append("旧引擎未启用")

        # ---------------- ④ AI 兜底
        ai_result = await self._run_ai(db, ctx, analysis)
        warnings.extend(ai_result.warnings)

        # AI_FALLBACK_ON_ERROR=false 时：AI 异常直接返回 502（不降级），仍记录 search_logs
        if (
            ai_result.attempted
            and not ai_result.ok
            and not self.settings.AI_FALLBACK_ON_ERROR
        ):
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            failure_response = self._build_empty_response(
                query, analysis, ai_result, corpus_stats, offline_info, warnings
            )
            await self._write_log(
                db,
                ctx,
                failure_response,
                analysis=analysis,
                source="ai_failed",
                source_detail="ai_failed",
                success=False,  # 5xx 口径：接口异常
                cached=False,
                elapsed_ms=elapsed_ms,
                ai_attempted=True,
                ai_ok=False,
                ai_error=ai_result.error,
            )
            await db.commit()
            raise UpstreamAIError("AI 服务异常，且未开启降级（AI_FALLBACK_ON_ERROR=false）")

        if ai_result.ok and ai_result.payload is not None:
            response = self._build_ai_response(
                query, analysis, ai_result, corpus_stats, offline_info, warnings
            )
            ttl = self.cache.ttl_for(TTL_AI, cache_ttls)
            elapsed_ms = self._finalize_elapsed(response, started, ttl, ctx.request_id)
            response["cache_ttl_seconds"] = ttl
            await self._cache_response(
                cache_key,
                response,
                ttl,
                analysis=analysis,
                source_detail=f"ai_{'backup' if ai_result.source == 'ai_backup' else 'primary'}",
            )
            await self._write_log(
                db,
                ctx,
                response,
                analysis=analysis,
                source="ai_fallback",
                source_detail=f"ai_{'backup' if ai_result.source == 'ai_backup' else 'primary'}",
                success=True,
                cached=False,
                elapsed_ms=elapsed_ms,
                ai_attempted=True,
                ai_ok=True,
            )
            await db.commit()
            if self.metrics:
                self.metrics.inc("search_source_total", "ai_fallback")
            return SearchResult(
                response=response,
                source="ai_fallback",
                source_detail=f"ai_{'backup' if ai_result.source == 'ai_backup' else 'primary'}",
                elapsed_ms=elapsed_ms,
                ai_attempted=True,
                ai_ok=True,
            )

        # ---------------- ⑤ 全部失败「暂无相关资料」
        source = "ai_failed" if ai_result.attempted else "none"
        source_detail = "ai_failed" if ai_result.attempted else "none"
        response = self._build_empty_response(
            query, analysis, ai_result, corpus_stats, offline_info, warnings
        )
        elapsed_ms = self._finalize_elapsed(response, started, 0, ctx.request_id)
        # docs/02：ai_failed 不写缓存；AI 未启用/未配置（none）写负结果短缓存
        if source == "none":
            ttl = self.cache.ttl_for(TTL_NEGATIVE, cache_ttls)
            response["cache_ttl_seconds"] = ttl
            await self._cache_response(
                cache_key,
                response,
                ttl,
                analysis=analysis,
                source_detail="none",
            )
        await self._write_log(
            db,
            ctx,
            response,
            analysis=analysis,
            source=source,
            source_detail=source_detail,
            success=True,  # 正常完成（含 0 命中/AI 降级），接口报错由 5xx 统计
            cached=False,
            elapsed_ms=elapsed_ms,
            ai_attempted=ai_result.attempted,
            ai_ok=False,
            ai_error=ai_result.error,
        )
        await db.commit()
        if self.metrics:
            self.metrics.inc("search_source_total", source)
        return SearchResult(
            response=response,
            source=source,
            source_detail=source_detail,
            elapsed_ms=elapsed_ms,
            ai_attempted=ai_result.attempted,
            ai_ok=False,
            ai_error=ai_result.error,
            warnings=warnings,
        )

    # ------------------------------------------------------------------ 限流日志
    async def record_throttled(
        self,
        db: AsyncSession,
        ctx: SearchContext,
        *,
        reason: str = "",
        elapsed_ms: int = 0,
    ) -> None:
        """限流请求也必须写 search_logs（docs/03 search_logs.throttled）。"""
        analysis = analysis_dict(ctx.query)
        log = SearchLog(
            request_id=ctx.request_id,
            device_id=ctx.device_id,
            username=ctx.username,
            query=ctx.query,
            normalized_query=normalize_query_key(ctx.query),
            brand=analysis.get("brand", ""),
            model=(analysis.get("models") or [""])[0],
            code=(analysis.get("codes") or [""])[0],
            source="none",
            source_detail="rate_limited",
            success=True,  # 429 是限流而非接口异常；throttled 字段单独统计
            elapsed_ms=int(elapsed_ms),
            cached=False,
            throttled=True,
            throttle_reason=reason or "rate_limited",
            ai_attempted=False,
            ai_ok=False,
            ai_error="",
            app_version=ctx.app_version,
            offline_version=ctx.offline_version,
            platform=ctx.platform,
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent,
        )
        db.add(log)
        await db.commit()

    # ------------------------------------------------------------------ 内部：检索
    async def _find_fault_card(
        self,
        db: AsyncSession,
        query: str,
        analysis: dict[str, Any],
    ) -> FaultCard | None:
        """PG 正式库检索（一期：品牌/机型/代码精确 + search_text ILIKE，参数化查询）。"""
        codes = [normalize_code(code) for code in (analysis.get("codes") or []) if code]
        brand = str(analysis.get("brand") or "")
        models = [str(item) for item in (analysis.get("models") or []) if item]
        keywords = [str(item) for item in (analysis.get("keywords") or []) if len(str(item)) >= 2]

        conditions = []
        if codes:
            conditions.append(FaultCard.code_key.in_(codes))
        if brand:
            conditions.append(func.lower(FaultCard.brand) == brand.casefold())
        for model in models[:3]:
            conditions.append(func.lower(FaultCard.model).like(f"%{like_escape(model.casefold())}%"))
        for keyword in keywords[:5]:
            conditions.append(
                FaultCard.search_text.ilike(f"%{like_escape(keyword)}%", escape="\\")
            )
        if not conditions:
            conditions.append(
                FaultCard.search_text.ilike(f"%{like_escape(query)}%", escape="\\")
            )

        stmt = (
            select(FaultCard)
            .where(FaultCard.review_status == "published")
            .where(or_(*conditions))
        )
        ordering = []
        if codes:
            ordering.append(case((FaultCard.code_key.in_(codes), 0), else_=1))
        if brand:
            ordering.append(case((func.lower(FaultCard.brand) == brand.casefold(), 0), else_=1))
        ordering.append(FaultCard.updated_at.desc())
        stmt = stmt.order_by(*ordering).limit(5)
        rows = (await db.execute(stmt)).scalars().all()
        return rows[0] if rows else None

    # ------------------------------------------------------------------ 内部：AI
    async def _run_ai(
        self,
        db: AsyncSession,
        ctx: SearchContext,
        analysis: dict[str, Any],
    ) -> AIServiceResult:
        if not self.settings.AI_ENABLED:
            return AIServiceResult(attempted=False, error="AI 未启用", reason="disabled")
        if not self.settings.ai_any_configured:
            return AIServiceResult(attempted=False, error="AI 未配置", reason="not_configured")
        decision = await self.rate_limiter.check_ai_device(ctx.device_id)
        if not decision.allowed:
            logger.warning("AI 设备限流 device=%s retry_after=%s", ctx.device_id, decision.retry_after)
            return AIServiceResult(
                attempted=True,
                error="AI 触发过于频繁，请稍后再试",
                reason="ai_rate_limited",
            )
        return await self.ai.generate(
            db,
            query=ctx.query,
            analysis=analysis,
            request_id=ctx.request_id,
            device_id=ctx.device_id,
        )

    # ------------------------------------------------------------------ 内部：响应构造
    def _build_pg_response(
        self,
        query: str,
        analysis: dict[str, Any],
        card: FaultCard,
        corpus_stats: dict[str, int],
        offline_info: dict[str, Any],
    ) -> dict[str, Any]:
        response = empty_legacy_payload(query)
        apply_analysis(response, query)
        response["count"] = 1
        response["hit_level"] = "fault_card"
        response["summary"] = truncate(card.title or "已命中正式故障库", 200)
        response["fault_card"] = fault_card_from_db(card, self.tz)
        response["stats"] = corpus_stats
        response["ai"] = {"attempted": False, "ok": True, "reason": "命中正式故障库"}
        apply_new_fields(
            response,
            source="database",
            source_detail="pg_fault",
            request_id="",
            offline=offline_info,
        )
        return response

    def _build_ai_response(
        self,
        query: str,
        analysis: dict[str, Any],
        ai_result: AIServiceResult,
        corpus_stats: dict[str, int],
        offline_info: dict[str, Any],
        warnings: list[str],
    ) -> dict[str, Any]:
        response = empty_legacy_payload(query)
        apply_analysis(response, query)
        response["count"] = 1
        response["hit_level"] = "ai"
        response["summary"] = "AI 兜底：已生成处理建议，待管理员审核。"
        response["ai_fallback"] = True
        response["ai"] = ai_result.response_meta()
        response["ai_note"] = "AI 生成内容，需管理员审核后进入正式库。"
        response["fault_card"] = fault_card_from_ai_payload(
            ai_result.payload or {},
            analysis=analysis,
            record_id=ai_result.record.id if ai_result.record is not None else None,
            tz=self.tz,
        )
        response["stats"] = corpus_stats
        apply_new_fields(
            response,
            source="ai_fallback",
            source_detail=f"ai_{'backup' if ai_result.source == 'ai_backup' else 'primary'}",
            request_id="",
            offline=offline_info,
            warnings=warnings,
        )
        return response

    def _build_empty_response(
        self,
        query: str,
        analysis: dict[str, Any],
        ai_result: AIServiceResult,
        corpus_stats: dict[str, int],
        offline_info: dict[str, Any],
        warnings: list[str],
    ) -> dict[str, Any]:
        source = "ai_failed" if ai_result.attempted else "none"
        response = empty_legacy_payload(query)
        apply_analysis(response, query)
        response["count"] = 0
        response["hit_level"] = ""
        response["summary"] = "暂无相关资料"
        response["ai_fallback"] = bool(ai_result.attempted)
        response["ai"] = ai_result.response_meta()
        response["ai_note"] = (
            "AI 兜底失败或无可用数据，返回「暂无相关资料」。"
            if ai_result.attempted
            else "AI 未启用且无本地资料，返回「暂无相关资料」。"
        )
        response["fault_card"] = placeholder_fault_card(self.tz)
        response["stats"] = corpus_stats
        apply_new_fields(
            response,
            source=source,
            source_detail=source,
            request_id="",
            offline=offline_info,
            warnings=warnings,
        )
        return response

    # ------------------------------------------------------------------ 内部：缓存/日志/工具
    async def _cache_response(
        self,
        cache_key: str | None,
        response: dict[str, Any],
        ttl: int,
        *,
        analysis: dict[str, Any],
        source_detail: str,
    ) -> None:
        if not cache_key or not self.cache.enabled or ttl <= 0:
            return
        models = analysis.get("models") or []
        codes = analysis.get("codes") or []
        await self.cache.set_json(
            cache_key,
            response,
            ttl_seconds=ttl,
            meta={
                "query": normalize_query_key(str(response.get("query") or "")),
                "brand": str(analysis.get("brand") or ""),
                "model": str(models[0]) if models else "",
                "code": str(codes[0]) if codes else "",
                "source_detail": source_detail,
            },
        )

    def _finalize_elapsed(
        self,
        response: dict[str, Any],
        started: float,
        ttl: int,
        request_id: str,
    ) -> int:
        """写入编排耗时、request_id 等（fault_card 等旧字段已在响应内）。"""
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        response["elapsed_ms"] = elapsed_ms
        response["cache_ttl_seconds"] = int(ttl)
        response["cached"] = False
        response["request_id"] = request_id
        return elapsed_ms

    async def _write_log(
        self,
        db: AsyncSession,
        ctx: SearchContext,
        response: dict[str, Any],
        *,
        analysis: dict[str, Any],
        source: str,
        source_detail: str,
        success: bool,
        cached: bool,
        elapsed_ms: int,
        ai_attempted: bool = False,
        ai_ok: bool = False,
        ai_error: str = "",
        throttled: bool = False,
        throttle_reason: str = "",
    ) -> None:
        models = analysis.get("models") or []
        codes = analysis.get("codes") or []
        log = SearchLog(
            request_id=ctx.request_id,
            device_id=ctx.device_id,
            username=ctx.username,
            query=ctx.query,
            normalized_query=normalize_query_key(ctx.query),
            brand=str(analysis.get("brand") or ""),
            model=str(models[0]) if models else "",
            code=str(codes[0]) if codes else "",
            source=source,
            source_detail=source_detail,
            success=bool(success),
            elapsed_ms=int(elapsed_ms),
            cached=bool(cached),
            throttled=bool(throttled),
            throttle_reason=str(throttle_reason or "")[:50],
            ai_attempted=bool(ai_attempted),
            ai_ok=bool(ai_ok),
            ai_error=str(ai_error or "")[:500],
            app_version=ctx.app_version,
            offline_version=ctx.offline_version,
            platform=ctx.platform,
            client_ip=ctx.client_ip,
            user_agent=ctx.user_agent[:500],
        )
        db.add(log)

    async def _offline_info(self, db: AsyncSession, ctx: SearchContext) -> dict[str, Any]:
        """搜索响应 offline 字段（最新离线库版本/是否需更新）。"""
        try:
            info = await self.offline_service.app_update_info(
                db,
                current_version=ctx.offline_version,
                app_version=ctx.app_version,
            )
            return info or default_offline_info()
        except Exception as exc:  # noqa: BLE001 - offline 信息失败不影响搜索
            logger.warning("离线库版本信息获取失败：%s", exc)
            return default_offline_info()
