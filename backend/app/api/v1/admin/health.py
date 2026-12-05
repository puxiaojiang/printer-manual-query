"""管理端依赖健康检查（docs/02 第 6.8 节 /health）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.core.deps import require_admin

router = APIRouter(tags=["admin-health"])


@router.get("/health")
async def admin_health(request: Request, _admin: dict = Depends(require_admin)) -> dict:
    health = request.app.state.health
    dependencies = await health.dependencies()
    ok = bool(dependencies["postgres"].get("ok")) and bool(dependencies["redis"].get("ok"))
    return {
        "ok": ok,
        "status": "ok" if ok else "degraded",
        "dependencies": dependencies,
    }
