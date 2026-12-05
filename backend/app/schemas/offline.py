"""离线库相关入参模型（docs/02 第 5 节、第 6.4 节）。"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.core.utils import normalize_text


class OfflineBuildRequest(BaseModel):
    """构建离线库草稿版本。"""

    base_version: str | None = Field(default=None, max_length=50)
    notes: str = Field(default="", max_length=500)


class OfflineReportRequest(BaseModel):
    """App 上报本地离线库版本。"""

    device_id: str = Field(min_length=1, max_length=128)
    app_version: str = Field(default="", max_length=50)
    offline_version: str = Field(default="", max_length=50)
    platform: str = Field(default="", max_length=30)
    error: str = Field(default="", max_length=500)

    @field_validator("device_id", "app_version", "offline_version", "platform", "error")
    @classmethod
    def _clean(cls, value: str) -> str:
        return normalize_text(value or "")
