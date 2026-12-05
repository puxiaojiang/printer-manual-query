"""配件资料上传/列表（docs/02 第 6.8 节）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import client_ip, get_db, require_admin
from app.services.audit import add_audit
from app.services.serializers import parts_asset_dict

router = APIRouter(prefix="/parts-assets", tags=["admin-parts"])


@router.get("")
async def list_parts_assets(
    request: Request,
    brand: str | None = Query(None),
    model: str | None = Query(None),
    part_no: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.parts.list_assets(
        db,
        brand=brand or None,
        model=model or None,
        part_no=part_no or None,
        page=page,
        page_size=page_size,
    )


@router.post("")
async def upload_parts_asset(
    request: Request,
    file: UploadFile = File(...),
    brand: str = Form(""),
    model: str = Form(""),
    part_no: str = Form(""),
    name: str = Form(""),
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    content = await file.read()
    asset = await request.app.state.parts.create_asset(
        db,
        filename=file.filename or "part.bin",
        content=content,
        brand=brand,
        model=model,
        part_no=part_no,
        name=name,
        actor=admin["username"],
    )
    await add_audit(
        db,
        actor=admin["username"],
        action="upload_parts_asset",
        target=str(asset.id),
        detail={"filename": file.filename, "md5": asset.file_md5, "size": asset.file_size},
        client_ip=client_ip(request),
    )
    await db.commit()
    return {
        "ok": True,
        "asset": parts_asset_dict(asset, request.app.state.settings.TZ),
    }
