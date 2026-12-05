"""API v1 路由汇总（管理后台）。"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import admin

router = APIRouter()
router.include_router(admin.router)
