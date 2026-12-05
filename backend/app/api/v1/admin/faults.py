"""故障库管理接口（docs/02 第 6.3 节）：CRUD / 导入(CSV/JSONL) / 导出 CSV。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import client_ip, get_db, require_admin
from app.core.errors import BadRequestError
from app.schemas.admin import FaultCardCreate, FaultCardUpdate
from app.services.audit import add_audit
from app.services.serializers import fault_card_admin_dict

router = APIRouter(prefix="/fault-cards", tags=["admin-faults"])


@router.get("")
async def list_fault_cards(
    request: Request,
    q: str | None = Query(None),
    brand: str | None = Query(None),
    model: str | None = Query(None),
    code: str | None = Query(None),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    rows, total = await request.app.state.fault.list_cards(
        db,
        q=q,
        brand=brand,
        model=model,
        code=code,
        status=status,
        page=page,
        page_size=page_size,
    )
    return {
        "ok": True,
        "items": [fault_card_admin_dict(item, request.app.state.settings.TZ) for item in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("")
async def create_fault_card(
    body: FaultCardCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    card, invalidated = await request.app.state.fault.create_card(db, body, actor=admin["username"])
    await add_audit(
        db,
        actor=admin["username"],
        action="create_fault_card",
        target=str(card.id),
        detail={"public_id": card.public_id, "brand": card.brand, "model": card.model, "code": card.code},
        client_ip=client_ip(request),
    )
    await db.commit()
    settings = request.app.state.settings
    return {
        "ok": True,
        "fault_card": fault_card_admin_dict(card, settings.TZ),
        "invalidated_cache_keys": invalidated,
    }


@router.post("/import")
async def import_fault_cards(
    request: Request,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    content = await file.read()
    if not content:
        raise BadRequestError("导入文件为空")
    result = await request.app.state.fault.import_file(
        db,
        content=content,
        filename=file.filename or "import.jsonl",
        actor=admin["username"],
    )
    await add_audit(
        db,
        actor=admin["username"],
        action="import_fault_cards",
        target=str(result.get("job_id", "")),
        detail={"filename": file.filename, "accepted": result.get("accepted"), "rejected": result.get("rejected")},
        client_ip=client_ip(request),
    )
    await db.commit()
    return result


@router.get("/export.csv")
async def export_fault_cards(
    request: Request,
    q: str | None = Query(None),
    brand: str | None = Query(None),
    model: str | None = Query(None),
    code: str | None = Query(None),
    status: str | None = Query(None),
    _admin: dict = Depends(require_admin),
) -> StreamingResponse:
    session_factory = request.app.state.sessionmaker
    service = request.app.state.fault

    async def _iterate():
        yield "\ufeff"
        async with session_factory() as session:
            async for chunk in service.export_csv(
                session, q=q, brand=brand, model=model, code=code, status=status
            ):
                yield chunk

    return StreamingResponse(
        _iterate(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="fault_cards.csv"'},
    )


@router.put("/{card_id}")
async def update_fault_card(
    card_id: int,
    body: FaultCardUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    card, invalidated = await request.app.state.fault.update_card(
        db, card_id, body, actor=admin["username"]
    )
    await add_audit(
        db,
        actor=admin["username"],
        action="update_fault_card",
        target=str(card.id),
        detail={"fields": sorted(body.model_dump(exclude_unset=True).keys())},
        client_ip=client_ip(request),
    )
    await db.commit()
    settings = request.app.state.settings
    return {
        "ok": True,
        "fault_card": fault_card_admin_dict(card, settings.TZ),
        "invalidated_cache_keys": invalidated,
    }


@router.delete("/{card_id}")
async def delete_fault_card(
    card_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    card, invalidated = await request.app.state.fault.archive_card(
        db, card_id, actor=admin["username"]
    )
    await add_audit(
        db,
        actor=admin["username"],
        action="archive_fault_card",
        target=str(card.id),
        detail={"public_id": card.public_id},
        client_ip=client_ip(request),
    )
    await db.commit()
    return {"ok": True, "id": card.id, "review_status": card.review_status, "invalidated_cache_keys": invalidated}


@router.post("/{card_id}/publish")
async def publish_fault_card(
    card_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    card, invalidated = await request.app.state.fault.publish_card(
        db, card_id, actor=admin["username"]
    )
    await add_audit(
        db,
        actor=admin["username"],
        action="publish_fault_card",
        target=str(card.id),
        detail={"public_id": card.public_id},
        client_ip=client_ip(request),
    )
    await db.commit()
    return {
        "ok": True,
        "fault_card": fault_card_admin_dict(card, request.app.state.settings.TZ),
        "invalidated_cache_keys": invalidated,
    }
