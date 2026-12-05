"""公共 Pydantic 模型。"""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class ORMBase(BaseModel):
    """允许从 ORM 对象直接序列化。"""

    model_config = ConfigDict(from_attributes=True)


class OkResponse(BaseModel):
    ok: bool = True


class PageItems(BaseModel, Generic[T]):
    """分页结构（管理端统一返回 {ok,items,total,page,page_size}）。"""

    ok: bool = True
    items: list[T] = []
    total: int = 0
    page: int = 1
    page_size: int = 20


class ErrorResponse(BaseModel):
    ok: bool = False
    error: str
    code: str
    request_id: str = ""
    details: list[dict[str, Any]] | None = None


class HealthDependency(BaseModel):
    ok: bool
    status: str
    latency_ms: int | None = None
    detail: str = ""
