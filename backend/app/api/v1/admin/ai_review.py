"""AI 兜底审核接口（docs/02 第 6.2 节）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import client_ip, get_db, require_admin
from app.core.utils import parse_datetime
from app.schemas.admin import AIRecordUpdate, ApproveRequest, BatchApproveRequest, RejectRequest

router = APIRouter(prefix="/ai-records", tags=["admin-ai-review"])


def _parse_date(value: str | None) -> object:
    return parse_datetime(value) if value else None


@router.get("")
async def list_ai_records(
    request: Request,
    status: str | None = Query("pending"),
    q: str | None = Query(None),
    brand: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    service = request.app.state.review
    rows, total = await service.list_records(
        db,
        status=status or None,
        q=q,
        brand=brand,
        date_from=_parse_date(date_from),
        date_to=_parse_date(date_to),
        page=page,
        page_size=page_size,
    )
    return {
        "ok": True,
        "items": [service.brief(item) for item in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/stats")
async def ai_record_stats(
    request: Request,
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.review.stats(db)


@router.get("/{record_id}")
async def get_ai_record(
    record_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _admin: dict = Depends(require_admin),
) -> dict:
    record = await request.app.state.review.get_record(db, record_id)
    return {"ok": True, "record": request.app.state.review.detail(record)}


@router.put("/{record_id}")
async def update_ai_record(
    record_id: int,
    body: AIRecordUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    record = await request.app.state.review.update_record(db, record_id, body, actor=admin["username"])
    return {"ok": True, "record": request.app.state.review.detail(record)}


@router.post("/{record_id}/approve")
async def approve_ai_record(
    record_id: int,
    request: Request,
    body: ApproveRequest | None = None,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    review_note = (body.review_note if body else "") or ""
    return await request.app.state.review.approve(
        db,
        record_id,
        actor=admin["username"],
        review_note=review_note,
        client_ip=client_ip(request),
    )


@router.post("/{record_id}/reject")
async def reject_ai_record(
    record_id: int,
    body: RejectRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.review.reject(
        db,
        record_id,
        reason=body.reason,
        actor=admin["username"],
        client_ip=client_ip(request),
    )


@router.post("/batch-approve")
async def batch_approve_ai_records(
    body: BatchApproveRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin: dict = Depends(require_admin),
) -> dict:
    return await request.app.state.review.batch_approve(
        db,
        body.ids,
        actor=admin["username"],
        review_note=body.review_note,
        client_ip=client_ip(request),
    )
