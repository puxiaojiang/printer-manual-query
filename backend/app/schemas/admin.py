"""管理后台入参模型（docs/02 第 6 节）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.utils import normalize_text


class PartItem(BaseModel):
    """配件条目：仅允许 name/part_no/note/qty 字段。"""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=100)
    part_no: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=200)
    qty: int | None = Field(default=None, ge=0, le=9999)

    @field_validator("name", "part_no", "note")
    @classmethod
    def _clean(cls, value: str) -> str:
        return normalize_text(value or "")[:200]


class AIRecordUpdate(BaseModel):
    """管理员编辑 AI 归一化字段（仅 pending 可改）。"""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=300)
    fault_summary: str | None = Field(default=None, max_length=800)
    causes: list[str] | None = Field(default=None, max_length=10)
    steps: list[str] | None = Field(default=None, max_length=12)
    parts: list[PartItem] | None = Field(default=None, max_length=10)
    safety_notes: list[str] | None = Field(default=None, max_length=10)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("causes", "safety_notes")
    @classmethod
    def _clean_list(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return [normalize_text(item)[:200] for item in value if normalize_text(item)][:10]

    @field_validator("steps")
    @classmethod
    def _clean_steps(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        steps = [normalize_text(item)[:400] for item in value if normalize_text(item)]
        if not steps:
            raise ValueError("排查步骤不能为空")
        if len(steps) > 12:
            raise ValueError("排查步骤最多 12 条")
        return steps


class ApproveRequest(BaseModel):
    review_note: str = Field(default="", max_length=500)


class RejectRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class BatchApproveRequest(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=100)
    review_note: str = Field(default="", max_length=500)


class FaultCardCreate(BaseModel):
    """人工新建故障卡（直接 published 或 draft）。"""

    brand: str = Field(default="", max_length=100)
    model: str = Field(default="", max_length=100)
    code: str = Field(default="", max_length=100)
    title: str = Field(default="", max_length=300)
    fault_summary: str = Field(min_length=1, max_length=2000)
    causes: list[str] = Field(default_factory=list, max_length=10)
    steps: list[str] = Field(default_factory=list, max_length=12)
    parts: list[PartItem] = Field(default_factory=list, max_length=20)
    safety_notes: list[str] = Field(default_factory=list, max_length=10)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    review_status: Literal["draft", "published"] = "published"
    source: Literal["manual", "legacy_import", "import", "ai_reviewed"] = "manual"
    legacy_manual_id: int | None = None
    legacy_page_no: int | None = None

    @field_validator("brand", "model", "code", "title")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        return normalize_text(value or "")

    @field_validator("fault_summary")
    @classmethod
    def _clean_summary(cls, value: str) -> str:
        text = normalize_text(value)
        if not text:
            raise ValueError("故障说明不能为空")
        return text

    @field_validator("causes", "safety_notes")
    @classmethod
    def _clean_list(cls, value: list[str]) -> list[str]:
        return [normalize_text(item)[:200] for item in value if normalize_text(item)][:10]

    @field_validator("steps")
    @classmethod
    def _clean_steps(cls, value: list[str]) -> list[str]:
        return [normalize_text(item)[:400] for item in value if normalize_text(item)][:12]


class FaultCardUpdate(BaseModel):
    """编辑故障卡（自动失效缓存）。"""

    model_config = ConfigDict(extra="forbid")

    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    code: str | None = Field(default=None, max_length=100)
    title: str | None = Field(default=None, max_length=300)
    fault_summary: str | None = Field(default=None, max_length=2000)
    causes: list[str] | None = Field(default=None, max_length=10)
    steps: list[str] | None = Field(default=None, max_length=12)
    parts: list[PartItem] | None = Field(default=None, max_length=20)
    safety_notes: list[str] | None = Field(default=None, max_length=10)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    review_status: Literal["draft", "published", "archived"] | None = None

    @field_validator("brand", "model", "code", "title", "fault_summary")
    @classmethod
    def _clean_text(cls, value: str | None) -> str | None:
        return None if value is None else normalize_text(value)

    @field_validator("causes", "safety_notes")
    @classmethod
    def _clean_list(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return [normalize_text(item)[:200] for item in value if normalize_text(item)][:10]

    @field_validator("steps")
    @classmethod
    def _clean_steps(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return [normalize_text(item)[:400] for item in value if normalize_text(item)][:12]


class CacheRefreshRequest(BaseModel):
    query: str | None = Field(default=None, max_length=150)
    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    code: str | None = Field(default=None, max_length=100)
    all: bool = False


class AdminUserPublic(BaseModel):
    username: str
    display_name: str = ""
    role: str = "admin"
