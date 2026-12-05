"""离线库版本管理接口（docs/02 第 6.4 节）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import client_ip, get_db, require_admin
from app.core.errors import BadRequestError, NotFoundError
from app.schemas.offline import OfflineBuildRequest
from app.services.audit import add_audit
from app.services.offline_service import OfflineBuildError
from app.services.serializers import client_version_dict, offline_version_dict

router = APIRouter(prefix="/offline", tags=["admin-offline"])


@router.get("/versions")
async def list_versions(
    request: Request,
    status: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> list:
    rows = await request.app.state.offline.list_versions(db, status=status, limit=limit)
    return [offline_version_dict(item, request.app.state.settings.TZ) for item in rows]


@router.post("/versions/build")
async def build_version(
    body: OfflineBuildRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    service = request.app.state.offline
    try:
        row = await service.build(
            db,
            base_version=body.base_version,
            notes=body.notes,
            created_by=admin["username"],
        )
    except OfflineBuildError as exc:
        raise BadRequestError(str(exc)) from exc
    await add_audit(
        db,
        actor=admin["username"],
        action="build_offline_version",
        target=row.version,
        detail={
            "base_version": row.base_version,
            "card_count": row.card_count,
            "adds": row.adds,
            "updates": row.updates,
            "deletes": row.deletes,
            "chunks": row.chunk_count,
        },
        client_ip=client_ip(request),
    )
    await db.commit()
    return {"ok": True, "version": offline_version_dict(row, request.app.state.settings.TZ)}


@router.post("/versions/{version_id}/publish")
async def publish_version(
    version_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    service = request.app.state.offline
    try:
        row = await service.publish(db, version_id)
    except OfflineBuildError as exc:
        raise BadRequestError(str(exc)) from exc
    await add_audit(
        db,
        actor=admin["username"],
        action="publish_offline_version",
        target=row.version,
        detail={"card_count": row.card_count, "chunk_count": row.chunk_count},
        client_ip=client_ip(request),
    )
    await db.commit()
    return {"ok": True, "version": offline_version_dict(row, request.app.state.settings.TZ)}


@router.post("/versions/{version_id}/archive")
async def archive_version(
    version_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    service = request.app.state.offline
    try:
        row = await service.archive(db, version_id)
    except OfflineBuildError as exc:
        raise BadRequestError(str(exc)) from exc
    await add_audit(
        db,
        actor=admin["username"],
        action="archive_offline_version",
        target=row.version,
        detail={},
        client_ip=client_ip(request),
    )
    await db.commit()
    return {"ok": True, "version": offline_version_dict(row, request.app.state.settings.TZ)}


@router.get("/versions/{version_id}/manifest")
async def version_manifest(
    version_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    service = request.app.state.offline
    row = await service.get_version(db, version_id)
    if row is None:
        raise NotFoundError("离线库版本不存在")
    manifest = service.manifest_payload(row, for_admin=True)
    return {
        "ok": True,
        "id": row.id,
        "version": row.version,
        "status": row.status,
        "manifest": manifest,
    }


@router.get("/clients")
async def list_clients(
    request: Request,
    offline_version: str | None = Query(None),
    app_version: str | None = Query(None),
    online_only: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    rows, total = await request.app.state.offline.clients(
        db,
        offline_version=offline_version,
        app_version=app_version,
        online_only=online_only,
        page=page,
        page_size=page_size,
    )
    tz = request.app.state.settings.TZ
    return {
        "ok": True,
        "items": [client_version_dict(item, tz) for item in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/stats")
async def offline_stats(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.offline.stats(db)
