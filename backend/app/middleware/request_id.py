"""中间件：Request-ID / 访问日志 / 指标（新增）。"""

from __future__ import annotations

import time

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import get_logger
from app.core.utils import new_request_id, request_id_var

logger = get_logger("middleware")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """为每个请求分配/透传 X-Request-Id，并返回契约版本响应头。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = request.app.state.settings
        header_name = settings.REQUEST_ID_HEADER
        request_id = request.headers.get(header_name) or new_request_id()
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            request.state.elapsed_ms = elapsed_ms
        response.headers[header_name] = request_id
        response.headers["X-API-Version"] = settings.CONTRACT_VERSION
        return response


class AccessLogMiddleware(BaseHTTPMiddleware):
    """访问日志 + 请求量指标（/metrics 使用）。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        started = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        metrics = getattr(request.app.state, "metrics", None)
        if metrics is not None:
            metrics.inc("requests_total", str(response.status_code))
            if response.status_code >= 500:
                metrics.inc("errors_total", str(response.status_code))
        path = request.url.path
        # 健康检查/指标请求不打印访问日志，避免刷屏
        if path not in ("/healthz", "/readyz", "/metrics"):
            logger.info(
                "%s %s -> %s %sms request_id=%s",
                request.method,
                path,
                response.status_code,
                elapsed_ms,
                getattr(request.state, "request_id", "-"),
            )
        return response
