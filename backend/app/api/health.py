"""健康检查 / 指标端点（无需鉴权；docs/02 第 7 节）。"""

from __future__ import annotations

import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz(request: Request) -> dict:
    settings = request.app.state.settings
    started_at = getattr(request.app.state, "started_at", None) or time.time()
    return {
        "ok": True,
        "service": "manual-query-v2-backend",
        "version": settings.APP_VERSION,
        "uptime_s": int(time.time() - started_at),
    }


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    status_code, payload = await request.app.state.health.readyz()
    return JSONResponse(status_code=status_code, content=payload)


@router.get("/metrics")
async def metrics(request: Request) -> PlainTextResponse:
    started_at = getattr(request.app.state, "started_at", None) or time.time()
    text = request.app.state.metrics.render(time.time() - started_at)
    return PlainTextResponse(text, media_type="text/plain; version=0.0.4; charset=utf-8")
