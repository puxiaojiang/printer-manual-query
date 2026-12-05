"""API v2 路由汇总（App 端）。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v2 import auth, offline, search, telemetry

router = APIRouter(prefix="/api/v2")
router.include_router(auth.router)
router.include_router(search.router)
router.include_router(offline.router)
router.include_router(telemetry.router)
