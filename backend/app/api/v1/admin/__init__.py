"""管理后台 API 汇总（/api/v1/admin）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.v1.admin import (
    ai_review,
    auth,
    cache,
    faults,
    health,
    imports,
    legacy_proxy,
    monitor,
    offline,
    parts,
    settings,
)
from app.core.deps import require_admin

router = APIRouter(prefix="/api/v1/admin")

# 认证接口：登录/登出公开，/me 内部自带 require_admin
router.include_router(auth.router)

# 以下全部需要管理员 Cookie（require_admin 依赖在路由级 + 处理函数级均为幂等缓存）
for sub_router in (
    ai_review.router,
    faults.router,
    offline.router,
    monitor.router,
    monitor.logs_router,
    cache.router,
    legacy_proxy.router,
    imports.router,
    parts.router,
    health.router,
    settings.router,
):
    router.include_router(sub_router, dependencies=[Depends(require_admin)])
