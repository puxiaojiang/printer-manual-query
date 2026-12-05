"""App 埋点上报模型（docs/02 第 4 节 telemetry）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.utils import normalize_text

SourceLiteral = Literal["local", "cache", "database", "ai_fallback", "ai_failed", "none"]


class TelemetryEvent(BaseModel):
    """单条埋点事件（本地命中 source=local 由 App 上报，不经过搜索接口）。"""

    model_config = ConfigDict(extra="ignore")

    type: Literal["search", "page_view", "ai", "offline"] = "search"
    source: SourceLiteral = "local"
    query: str = Field(default="", max_length=200)
    brand: str = Field(default="", max_length=100)
    model: str = Field(default="", max_length=100)
    code: str = Field(default="", max_length=100)
    elapsed_ms: int = Field(default=0, ge=0, le=600000)
    success: bool = True
    created_at: datetime | None = None
    app_version: str = Field(default="", max_length=50)
    offline_version: str = Field(default="", max_length=50)
    detail: dict[str, Any] = Field(default_factory=dict)

    @field_validator("query", "brand", "model", "code", "app_version", "offline_version")
    @classmethod
    def _clean(cls, value: str) -> str:
        return normalize_text(value or "")


class TelemetryBatch(BaseModel):
    """一次批量上报（≤100 条，具体上限由 TELEMETRY_BATCH_MAX 再校验）。"""

    events: list[TelemetryEvent] = Field(min_length=1, max_length=100)
