"""监控 / 设置入参模型（docs/02 第 6.5 节）。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SettingsUpdate(BaseModel):
    """运行时设置（白名单键；写 system_settings 后立即生效）。"""

    model_config = ConfigDict(extra="forbid")

    slow_query_threshold_ms: int | None = Field(default=None, ge=50, le=60000)
    log_retention_days: int | None = Field(default=None, ge=1, le=3650)
    alert_ai_failure_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    alert_slow_surge_factor: float | None = Field(default=None, gt=0.0, le=100.0)
    alert_ai_volume_surge_factor: float | None = Field(default=None, gt=0.0, le=100.0)
    cache_ttl_stable_seconds: int | None = Field(default=None, ge=60, le=2592000)
    cache_ttl_ai_seconds: int | None = Field(default=None, ge=60, le=2592000)
    cache_ttl_negative_seconds: int | None = Field(default=None, ge=10, le=86400)

    @model_validator(mode="after")
    def _at_least_one(self) -> "SettingsUpdate":
        if not self.model_dump(exclude_none=True):
            raise ValueError("至少提供一个设置项")
        return self


class MonitorRange(BaseModel):
    """监控时间范围参数。"""

    range: str = "today"
    from_: str | None = None
    to_: str | None = None
