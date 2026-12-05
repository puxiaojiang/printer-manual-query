"""AI 兜底服务：开关/日额度/主备/重试/熔断/强校验/落库（status=pending）。

流程（docs/01 第 2.2 节）：
AI_ENABLED 且已配置 → 日额度（Redis，fail-open）→ 主/备模型（各带重试与熔断）
→ JSON 强校验（validator）→ 写 ai_fallback_records(pending) → 返回 payload 给搜索层。
失败/超时/熔断/额度用尽 → ok=False，由搜索层返回「暂无相关资料」（source=ai_failed）。
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.metrics import Metrics
from app.core.utils import normalize_query_key, utcnow
from app.db.models import AIFallbackRecord
from app.services.ai.circuit import CircuitBreaker
from app.services.ai.client import AIClient, AIResult, ModelConfig
from app.services.ai.prompt import build_messages
from app.services.ai.validator import validate_ai_output
from app.services.cache_service import CacheService

logger = get_logger("ai_service")


@dataclass
class AIServiceResult:
    """AI 兜底结果。"""

    attempted: bool = False
    ok: bool = False
    payload: dict[str, Any] | None = None
    record: AIFallbackRecord | None = None
    model_name: str = ""
    provider: str = ""
    elapsed_ms: int = 0
    error: str = ""
    reason: str = ""
    warnings: list[str] = field(default_factory=list)
    source: str = "ai"

    def response_meta(self) -> dict[str, Any]:
        """搜索响应里的 ai 字段。"""
        meta: dict[str, Any] = {"attempted": self.attempted, "ok": self.ok}
        if self.ok:
            meta["model"] = self.model_name
            meta["elapsed_ms"] = self.elapsed_ms
            if self.record is not None:
                meta["record_id"] = self.record.id
                meta["source"] = self.source
        else:
            meta["error"] = self.error
            if self.reason:
                meta["reason"] = self.reason
        return meta


class AIService:
    """AI 兜底编排（不含数据库提交，调用方负责 commit）。"""

    def __init__(
        self,
        settings: Settings,
        client: AIClient,
        cache: CacheService,
        metrics: Metrics | None = None,
    ) -> None:
        self.settings = settings
        self.client = client
        self.cache = cache
        self.metrics = metrics
        self.breakers: dict[str, CircuitBreaker] = {
            "primary": CircuitBreaker(
                "primary",
                failure_threshold=settings.AI_CIRCUIT_FAILURE_THRESHOLD,
                recovery_seconds=settings.AI_CIRCUIT_RECOVERY_SECONDS,
            ),
            "backup": CircuitBreaker(
                "backup",
                failure_threshold=settings.AI_CIRCUIT_FAILURE_THRESHOLD,
                recovery_seconds=settings.AI_CIRCUIT_RECOVERY_SECONDS,
            ),
        }

    # ------------------------------------------------------------------ 状态
    @property
    def enabled(self) -> bool:
        return bool(self.settings.AI_ENABLED)

    @property
    def configured(self) -> bool:
        return bool(self.settings.ai_any_configured)

    def health(self) -> dict[str, Any]:
        if not self.enabled:
            status = "disabled"
        elif not self.configured:
            status = "not_configured"
        else:
            status = "ok"
        circuits = {name: breaker.snapshot() for name, breaker in self.breakers.items()}
        if status == "ok" and any(circuit["state"] == "open" for circuit in circuits.values()):
            status = "degraded"
        return {
            "ok": status == "ok",
            "status": status,
            "enabled": self.enabled,
            "configured": self.configured,
            "provider": self.settings.AI_PROVIDER,
            "models": [model.name for model in self.client.model_configs],
            "circuits": circuits,
            "daily_limit": self.settings.effective_ai_daily_limit,
        }

    # ------------------------------------------------------------------ 日额度
    async def _consume_daily_quota(self) -> tuple[bool, int]:
        """Redis 日额度：返回 (是否可用, 已用次数)。Redis 故障 fail-open。"""
        limit = self.settings.effective_ai_daily_limit
        if limit <= 0:
            return True, 0
        if not self.cache.enabled:
            return True, 0
        day = utcnow().astimezone(self.settings.tzinfo).strftime("%Y%m%d")
        key = f"{self.settings.AI_DAILY_QUOTA_KEY}:{day}"
        try:
            used = int(await self.cache.redis.incr(key))
            if used == 1:
                await self.cache.redis.expire(key, 172800)
            return used <= limit, used
        except Exception as exc:  # noqa: BLE001 - Redis 故障不阻塞 AI（fail-open）
            logger.warning("AI 日额度读取失败（fail-open）：%s", exc)
            return True, 0

    # ------------------------------------------------------------------ 主流程
    async def generate(
        self,
        db: AsyncSession,
        *,
        query: str,
        analysis: dict[str, Any] | None = None,
        request_id: str = "",
        device_id: str = "",
    ) -> AIServiceResult:
        """AI 兜底生成；成功后写 pending 记录（flush，不 commit）。"""
        analysis = analysis or {}
        started = time.perf_counter()

        if not self.enabled:
            return AIServiceResult(attempted=False, error="AI 未启用", reason="disabled")
        if not self.configured:
            return AIServiceResult(attempted=False, error="AI 未配置", reason="not_configured")

        quota_ok, used = await self._consume_daily_quota()
        if not quota_ok:
            logger.warning("AI 日额度已用尽 used=%s limit=%s", used, self.settings.effective_ai_daily_limit)
            return AIServiceResult(
                attempted=True, error="AI 日额度已用尽", reason="daily_quota_exceeded"
            )

        messages = build_messages(query, analysis, prompt_version=self.settings.AI_PROMPT_VERSION)
        attempts = 0
        model_attempts = 0
        last_error = ""
        warnings: list[str] = []
        # 新增：AI 总预算。主/备模型各自可能重试，外层再兜一个总时限，
        # 超预算直接返回 ai_failed（搜索层「暂无相关资料」），避免 Nginx 60s 先断。
        budget_seconds = float(self.settings.AI_TOTAL_BUDGET_SECONDS or 0)
        deadline = time.monotonic() + budget_seconds if budget_seconds > 0 else None
        timed_out = False

        for model in self.client.model_configs:
            breaker = self.breakers.get(model.label)
            if breaker is not None and not breaker.allow_request():
                warnings.append(f"{model.label} 模型熔断中，已跳过")
                last_error = last_error or "AI 熔断中"
                continue
            model_attempts += 1
            attempts += 1
            if self.metrics:
                self.metrics.inc("ai_attempts_total", model.label)
            remaining = (deadline - time.monotonic()) if deadline is not None else None
            if remaining is not None and remaining <= 0:
                timed_out = True
                last_error = "AI 总预算超时"
                break
            try:
                if remaining is not None:
                    async with asyncio.timeout(remaining):
                        result: AIResult = await self.client.generate_for_model(model, messages)
                else:
                    result = await self.client.generate_for_model(model, messages)
            except TimeoutError:
                timed_out = True
                last_error = "AI 总预算超时"
                if self.metrics:
                    self.metrics.inc("ai_failures_total", model.label)
                logger.warning("AI(%s)超出总预算 %.1fs，中止", model.label, budget_seconds)
                break
            if not result.ok:
                last_error = result.error or "AI 调用失败"
                if breaker is not None:
                    breaker.record_failure(last_error)
                logger.warning("AI(%s)调用失败：%s", model.label, last_error)
                continue

            validation = validate_ai_output(result.content, query=query, analysis=analysis)
            warnings.extend(validation.warnings)
            if not validation.ok:
                last_error = validation.error or "AI 输出校验失败"
                if breaker is not None:
                    breaker.record_failure(last_error)
                logger.warning("AI(%s)输出被拦截：%s", model.label, last_error)
                continue

            if breaker is not None:
                breaker.record_success()

            payload = dict(validation.payload)
            payload.setdefault("brand", analysis.get("brand") or "")
            if not payload.get("model") and analysis.get("models"):
                payload["model"] = str(analysis["models"][0])
            if not payload.get("code") and analysis.get("codes"):
                payload["code"] = str(analysis["codes"][0])

            elapsed_ms = int((time.perf_counter() - started) * 1000)
            record = AIFallbackRecord(
                request_query=query,
                normalized_query=normalize_query_key(query)[:300],
                brand=str(payload.get("brand") or ""),
                model=str(payload.get("model") or ""),
                code=str(payload.get("code") or ""),
                model_name=result.model_name,
                provider=result.provider or self.settings.AI_PROVIDER,
                raw_response=result.raw if self.settings.AI_STORE_RAW_RESPONSE else None,
                payload=payload,
                validation_warnings=validation.warnings,
                latency_ms=elapsed_ms,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                status="pending",
                source="ai" if model.label == "primary" else "ai_backup",
                created_at=utcnow(),
            )
            db.add(record)
            await db.flush()
            if self.metrics:
                self.metrics.inc("ai_success_total", model.label)
            logger.info(
                "AI 兜底成功 model=%s record_id=%s latency=%sms request_id=%s",
                result.model_name,
                record.id,
                elapsed_ms,
                request_id,
            )
            return AIServiceResult(
                attempted=True,
                ok=True,
                payload=payload,
                record=record,
                model_name=result.model_name,
                provider=result.provider or self.settings.AI_PROVIDER,
                elapsed_ms=elapsed_ms,
                warnings=validation.warnings,
                source="ai" if model.label == "primary" else "ai_backup",
            )

        if self.metrics:
            self.metrics.inc("ai_failures_total", "any")
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        error = last_error or "AI 调用失败"
        if timed_out:
            reason = "ai_timeout"
        else:
            reason = "circuit_open" if model_attempts == 0 and self.client.model_configs else "ai_error"
        return AIServiceResult(
            attempted=True,
            ok=False,
            elapsed_ms=elapsed_ms,
            error=error,
            reason=reason,
            warnings=warnings,
        )
