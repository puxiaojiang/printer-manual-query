"""OpenAI 兼容 AI 客户端：主/备模型、超时、带抖动有限重试（指数退避）。

- 只依赖 httpx（测试用 httpx.MockTransport 注入假模型）。
- 重试策略：超时/网络错误/429/5xx 可重试；其它 4xx 不再重试直接切下一模型。
- 返回原始响应 dict（供审计）与 usage token 数。
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger("ai_client")

SleepFn = Callable[[float], Awaitable[Any]]


@dataclass
class ModelConfig:
    """单个模型配置。"""

    label: str
    name: str
    base_url: str
    api_key: str

    @property
    def provider(self) -> str:
        return "openai-compatible"


@dataclass
class AIResult:
    """一次（或多次重试后）模型调用结果。"""

    ok: bool = False
    content: str = ""
    raw: dict[str, Any] | None = None
    model_name: str = ""
    provider: str = ""
    latency_ms: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: str = ""
    attempts: int = 0
    status_code: int | None = None
    retryable: bool = False
    warnings: list[str] = field(default_factory=list)


class AIClient:
    """主/备 OpenAI 兼容客户端。"""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    # ------------------------------------------------------------------ 配置
    @property
    def model_configs(self) -> list[ModelConfig]:
        configs: list[ModelConfig] = []
        if self.settings.ai_primary_configured:
            configs.append(
                ModelConfig(
                    label="primary",
                    name=self.settings.AI_PRIMARY_MODEL or "primary",
                    base_url=self.settings.AI_PRIMARY_BASE_URL,
                    api_key=self.settings.AI_PRIMARY_API_KEY,
                )
            )
        if self.settings.ai_backup_configured:
            configs.append(
                ModelConfig(
                    label="backup",
                    name=self.settings.AI_BACKUP_MODEL or "backup",
                    base_url=self.settings.AI_BACKUP_BASE_URL,
                    api_key=self.settings.AI_BACKUP_API_KEY,
                )
            )
        return configs

    @property
    def configured(self) -> bool:
        return bool(self.settings.AI_ENABLED and self.model_configs)

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=min(5.0, self.settings.AI_TIMEOUT_SECONDS),
                    read=self.settings.AI_TIMEOUT_SECONDS,
                    write=self.settings.AI_TIMEOUT_SECONDS,
                    pool=self.settings.AI_TIMEOUT_SECONDS,
                ),
                transport=self._transport,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:  # noqa: BLE001
                pass
            self._client = None

    # ------------------------------------------------------------------ 单次调用
    @staticmethod
    def _build_url(base_url: str) -> str:
        base = (base_url or "").rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    @staticmethod
    def _extract_content(data: dict[str, Any]) -> str:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    parts.append(item["text"])
            return "".join(parts)
        return ""

    async def complete_once(self, model: ModelConfig, messages: list[dict[str, str]]) -> AIResult:
        """调用一次模型（不重试）。"""
        started = time.perf_counter()
        payload = {
            "model": model.name,
            "messages": messages,
            "temperature": self.settings.AI_TEMPERATURE,
            "max_tokens": self.settings.AI_MAX_TOKENS,
            "stream": False,
        }
        try:
            response = await self.client.post(
                self._build_url(model.base_url),
                json=payload,
                headers={"Authorization": f"Bearer {model.api_key}", "Content-Type": "application/json"},
            )
        except httpx.TimeoutException:
            return AIResult(
                ok=False,
                model_name=model.name,
                provider=model.provider,
                latency_ms=int((time.perf_counter() - started) * 1000),
                error="AI 请求超时",
                retryable=True,
            )
        except httpx.HTTPError as exc:
            return AIResult(
                ok=False,
                model_name=model.name,
                provider=model.provider,
                latency_ms=int((time.perf_counter() - started) * 1000),
                error=f"AI 网络异常：{exc}",
                retryable=True,
            )

        latency_ms = int((time.perf_counter() - started) * 1000)
        if response.status_code != 200:
            retryable = response.status_code in (408, 409, 425, 429) or response.status_code >= 500
            return AIResult(
                ok=False,
                model_name=model.name,
                provider=model.provider,
                latency_ms=latency_ms,
                error=f"AI 上游 HTTP {response.status_code}",
                status_code=response.status_code,
                retryable=retryable,
            )
        try:
            data = response.json()
        except Exception:  # noqa: BLE001
            return AIResult(
                ok=False,
                model_name=model.name,
                provider=model.provider,
                latency_ms=latency_ms,
                error="AI 返回非 JSON",
                retryable=True,
            )
        if not isinstance(data, dict):
            return AIResult(ok=False, model_name=model.name, error="AI 返回结构异常", retryable=True)
        content = self._extract_content(data)
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        if not content:
            return AIResult(
                ok=False,
                model_name=model.name,
                provider=model.provider,
                latency_ms=latency_ms,
                raw=data,
                error="AI 返回空内容",
                retryable=True,
            )
        return AIResult(
            ok=True,
            content=content,
            raw=data,
            model_name=model.name,
            provider=model.provider,
            latency_ms=latency_ms,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        )

    # ------------------------------------------------------------------ 重试
    @staticmethod
    def _backoff_seconds(base_delay_ms: int, attempt: int) -> float:
        """指数退避 + 抖动（0~30%）。"""
        base = max(0, base_delay_ms) / 1000.0
        delay = base * (2 ** attempt)
        return min(10.0, delay * (1.0 + random.uniform(0.0, 0.3)))

    async def generate_for_model(
        self,
        model: ModelConfig,
        messages: list[dict[str, str]],
        *,
        sleep: SleepFn | None = None,
        max_retries: int | None = None,
    ) -> AIResult:
        """对单个模型做有限次重试（指数退避 + 抖动）。"""
        sleep = sleep or asyncio.sleep
        retries = self.settings.AI_MAX_RETRIES if max_retries is None else max(0, int(max_retries))
        attempts = 0
        last = AIResult(ok=False, model_name=model.name, provider=model.provider, error="AI 调用未执行")
        for attempt in range(retries + 1):
            result = await self.complete_once(model, messages)
            attempts += 1
            result.attempts = attempts
            last = result
            if result.ok:
                return result
            logger.warning("AI(%s/%s)第 %s 次调用失败：%s", model.label, model.name, attempts, result.error)
            if not result.retryable or attempt >= retries:
                break
            await sleep(self._backoff_seconds(self.settings.AI_RETRY_BASE_DELAY_MS, attempt))
        last.attempts = attempts
        return last

    async def generate(
        self,
        messages: list[dict[str, str]],
        *,
        sleep: SleepFn | None = None,
    ) -> AIResult:
        """按主/备顺序尝试（主模型用尽重试后切备用）。"""
        results: list[AIResult] = []
        for model in self.model_configs:
            result = await self.generate_for_model(model, messages, sleep=sleep)
            if result.ok:
                return result
            results.append(result)
        if not results:
            return AIResult(ok=False, error="AI 未配置")
        final = results[-1]
        final.attempts = sum(item.attempts for item in results)
        final.error = final.error or "AI 调用失败"
        return final
