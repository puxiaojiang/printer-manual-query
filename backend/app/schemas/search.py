"""搜索入参校验（docs/02 第 3 节）。

校验规则：q 去空白后 1–150 字符；limit 1–50 默认 24；拒绝控制字符；
NFKC 归一；仅允许普通字符与中文（SQL 注入由参数化查询保证）。
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator

from app.core.errors import ValidationAppError
from app.core.utils import normalize_text
from app.schemas.auth import DeviceInfo

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class SearchRequest(BaseModel):
    q: str = Field(description="查询文本，1-150 字符")
    limit: int = Field(default=24, ge=1, le=50)
    device: DeviceInfo | None = None

    @field_validator("q")
    @classmethod
    def _validate_query(cls, value: str) -> str:
        if _CONTROL_CHARS.search(value or ""):
            raise ValueError("查询包含非法控制字符")
        text = normalize_text(value)
        if not text or len(text) > 150:
            raise ValueError("查询长度需为 1-150 个字符")
        return text


def validate_query_text(value: str) -> str:
    """GET 查询参数校验（返回归一化文本）。"""
    if _CONTROL_CHARS.search(value or ""):
        raise ValidationAppError(
            "查询包含非法控制字符",
            details=[{"field": "q", "message": "查询包含非法控制字符", "type": "value_error"}],
        )
    text = normalize_text(value)
    if not text or len(text) > 150:
        raise ValidationAppError(
            "查询长度需为 1-150 个字符",
            details=[{"field": "q", "message": "查询长度需为 1-150 个字符", "type": "value_error"}],
        )
    return text


class SearchResponseMeta(BaseModel):
    """搜索响应附加字段（供文档/前端参考，实际以 dict 组装）。"""

    source: str = ""
    source_detail: str = ""
    cached: bool = False
    cache_ttl_seconds: int = 0
    request_id: str = ""
