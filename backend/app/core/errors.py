"""统一异常与错误响应格式（docs/02 第 8 节）。

所有错误统一返回：{"ok": false, "error": "中文提示", "code": "...", "request_id": "..."}
429 额外返回 {"throttled": true, "retry_after": N}，与旧服务一致。
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger

logger = get_logger("errors")


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", "") or "")


def error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """构造统一错误响应。"""
    payload: dict[str, Any] = {
        "ok": False,
        "error": message,
        "code": code,
        "request_id": _request_id(request),
    }
    if details:
        payload["details"] = details
    if extra:
        payload.update(extra)
    return JSONResponse(status_code=status_code, content=payload, headers=headers)


class AppError(Exception):
    """业务异常基类。"""

    status_code: int = 500
    code: str = "internal_error"
    default_message: str = "服务内部错误，请稍后重试"

    def __init__(
        self,
        message: str | None = None,
        *,
        status_code: int | None = None,
        code: str | None = None,
        details: list[dict[str, Any]] | None = None,
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.default_message
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code
        self.details = details
        self.extra = extra
        self.headers = headers
        super().__init__(self.message)


class BadRequestError(AppError):
    status_code = 400
    code = "bad_request"
    default_message = "请求参数有误"


class AuthRequiredError(AppError):
    status_code = 401
    code = "auth_required"
    default_message = "请先登录"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"
    default_message = "权限不足"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"
    default_message = "记录不存在"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"
    default_message = "操作冲突"


class ValidationAppError(AppError):
    status_code = 422
    code = "validation_error"
    default_message = "字段校验失败"


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"

    def __init__(self, retry_after: int = 60, message: str | None = None) -> None:
        self.retry_after = max(1, int(retry_after))
        super().__init__(
            message or f"请求太快了，请 {self.retry_after} 秒后再试",
            extra={"throttled": True, "retry_after": self.retry_after},
            headers={"Retry-After": str(self.retry_after)},
        )


class DependencyUnavailableError(AppError):
    status_code = 503
    code = "dependency_unavailable"
    default_message = "依赖服务不可用"


class UpstreamAIError(AppError):
    status_code = 502
    code = "ai_upstream_error"
    default_message = "AI 服务异常"


def register_exception_handlers(app: FastAPI) -> None:
    """注册全局异常处理器。"""

    @app.exception_handler(AppError)
    async def _app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        if exc.status_code >= 500:
            logger.error("业务异常 code=%s message=%s", exc.code, exc.message)
        else:
            logger.info("业务异常 code=%s message=%s", exc.code, exc.message)
        return error_response(
            request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
            extra=exc.extra,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = []
        for item in exc.errors():
            location = item.get("loc") or ()
            field = ".".join(str(part) for part in location if part != "body")
            details.append(
                {
                    "field": field or "request",
                    "message": item.get("msg", "参数不合法"),
                    "type": item.get("type", "value_error"),
                }
            )
        logger.info("参数校验失败 details=%s", details)
        return error_response(
            request,
            status_code=422,
            code="validation_error",
            message="字段校验失败",
            details=details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        mapping = {
            400: ("bad_request", "请求参数有误"),
            401: ("auth_required", "请先登录"),
            403: ("forbidden", "权限不足"),
            404: ("not_found", "接口不存在"),
            405: ("bad_request", "请求方法不允许"),
            409: ("conflict", "操作冲突"),
            429: ("rate_limited", "请求太快了"),
        }
        code, message = mapping.get(exc.status_code, ("internal_error", "服务内部错误"))
        if isinstance(exc.detail, str) and exc.detail:
            message = exc.detail
        return error_response(request, status_code=exc.status_code, code=code, message=message)

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        # 不泄露堆栈，日志带 request_id
        logger.exception("未捕获异常：%s", exc)
        return error_response(
            request,
            status_code=500,
            code="internal_error",
            message="服务内部错误，请稍后重试",
        )
