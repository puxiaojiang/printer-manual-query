"""手册批量导入任务接口（docs/02 第 6.8 节）。"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import client_ip, get_db, require_admin
from app.core.errors import BadRequestError
from app.services.audit import add_audit
from app.services.serializers import import_job_dict

router = APIRouter(prefix="/imports", tags=["admin-imports"])


@router.get("/jobs")
async def list_import_jobs(
    request: Request,
    job_type: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.imports.list_jobs(
        db, job_type=job_type or None, page=page, page_size=page_size
    )


@router.get("/jobs/{job_id}")
async def get_import_job(
    job_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.imports.get_job(db, job_id)


@router.post("/manuals")
async def upload_manuals(
    request: Request,
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    settings = request.app.state.settings
    service = request.app.state.imports
    payloads: list[tuple[str, bytes]] = []
    for upload in files:
        content = await upload.read()
        if content:
            payloads.append((upload.filename or "manual.pdf", content))
    if not payloads:
        raise BadRequestError("未上传有效文件")
    if not settings.LEGACY_IMPORT_CMD:
        # 未配置旧工具命令：仍创建任务（pending），由运维手工执行
        pass
    job, saved_paths = await service.create_manual_job(db, payloads, actor=admin["username"])
    if settings.LEGACY_IMPORT_CMD:
        background_tasks.add_task(service.run_manual_job, job.id, [str(item) for item in saved_paths])
    await add_audit(
        db,
        actor=admin["username"],
        action="upload_manuals",
        target=str(job.id),
        detail={"files": [name for name, _ in payloads], "command_configured": bool(settings.LEGACY_IMPORT_CMD)},
        client_ip=client_ip(request),
    )
    await db.commit()
    return {
        "ok": True,
        "job": import_job_dict(job, settings.TZ),
        "files": [item.name for item in saved_paths],
        "command_configured": bool(settings.LEGACY_IMPORT_CMD),
    }
