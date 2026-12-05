"""管理后台 settings 接口（docs/02 第 6.5 节）：GET/PUT /api/v1/admin/settings。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import client_ip, get_db, require_admin
from app.schemas.monitor import SettingsUpdate
from app.services.audit import add_audit

router = APIRouter(tags=["admin-settings"])


@router.get("/settings")
async def get_settings_endpoint(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    runtime = await request.app.state.settings_service.get_runtime(db, force=True)
    return {"ok": True, **runtime}


@router.put("/settings")
async def update_settings_endpoint(
    body: SettingsUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    updates = body.model_dump(exclude_none=True)
    runtime = await request.app.state.settings_service.update(db, updates, actor=admin["username"])
    await add_audit(
        db,
        actor=admin["username"],
        action="update_settings",
        target="system_settings",
        detail={"updates": updates},
        client_ip=client_ip(request),
    )
    await db.commit()
    return {"ok": True, **runtime}
