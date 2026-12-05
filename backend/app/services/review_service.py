"""AI 兜底审核服务：审核通过在同一事务写 fault_cards + 更新记录状态，
提交后失效 Redis 相关缓存并写 audit_events（docs/01 第 2.3 节）。"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.logging import get_logger
from app.core.utils import local_day_start_utc, normalize_code, normalize_text, utcnow
from app.db.models import AIFallbackRecord, FaultCard
from app.schemas.admin import AIRecordUpdate
from app.services.audit import add_audit
from app.services.cache_service import CacheService
from app.services.fault_service import build_search_text
from app.services.serializers import ai_record_brief, ai_record_detail

logger = get_logger("review_service")


class ReviewService:
    """AI 兜底记录审核。"""

    def __init__(self, settings: Settings, cache: CacheService) -> None:
        self.settings = settings
        self.cache = cache
        self.tz = settings.TZ

    # ------------------------------------------------------------------ 查询
    async def list_records(
        self,
        db: AsyncSession,
        *,
        status: str | None = "pending",
        q: str | None = None,
        brand: str | None = None,
        date_from=None,
        date_to=None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[AIFallbackRecord], int]:
        conditions = []
        if status:
            conditions.append(AIFallbackRecord.status == status)
        if q:
            like = f"%{normalize_text(q)}%"
            conditions.append(AIFallbackRecord.request_query.ilike(like))
        if brand:
            conditions.append(AIFallbackRecord.brand == normalize_text(brand))
        if date_from is not None:
            conditions.append(AIFallbackRecord.created_at >= date_from)
        if date_to is not None:
            conditions.append(AIFallbackRecord.created_at <= date_to)
        stmt = select(AIFallbackRecord)
        count_stmt = select(func.count()).select_from(AIFallbackRecord)
        for condition in conditions:
            stmt = stmt.where(condition)
            count_stmt = count_stmt.where(condition)
        total = int((await db.execute(count_stmt)).scalar_one() or 0)
        stmt = (
            stmt.order_by(AIFallbackRecord.created_at.desc(), AIFallbackRecord.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return list(rows), total

    async def get_record(self, db: AsyncSession, record_id: int) -> AIFallbackRecord:
        record = await db.get(AIFallbackRecord, int(record_id))
        if record is None:
            raise NotFoundError("AI 兜底记录不存在")
        return record

    async def stats(self, db: AsyncSession) -> dict[str, Any]:
        rows = (
            await db.execute(
                select(AIFallbackRecord.status, func.count()).group_by(AIFallbackRecord.status)
            )
        ).all()
        counts = {str(status): int(count) for status, count in rows}
        day_start = local_day_start_utc(utcnow(), self.tz)
        today_count = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(AIFallbackRecord)
                    .where(AIFallbackRecord.created_at >= day_start)
                )
            ).scalar_one()
            or 0
        )
        approved = counts.get("approved", 0)
        rejected = counts.get("rejected", 0)
        reviewed = approved + rejected
        return {
            "ok": True,
            "pending": counts.get("pending", 0),
            "approved": approved,
            "rejected": rejected,
            "superseded": counts.get("superseded", 0),
            "today_count": today_count,
            "failure_rate": round(rejected / reviewed, 4) if reviewed else 0.0,
        }

    # ------------------------------------------------------------------ 编辑
    async def update_record(
        self,
        db: AsyncSession,
        record_id: int,
        data: AIRecordUpdate,
        *,
        actor: str,
    ) -> AIFallbackRecord:
        record = await self.get_record(db, record_id)
        if record.status != "pending":
            raise ConflictError("仅 pending 状态的记录可编辑")
        payload = dict(record.payload or {})
        updates = data.model_dump(exclude_unset=True, exclude_none=True)
        for key, value in updates.items():
            if key == "parts":
                payload[key] = [
                    part.model_dump(exclude_none=True) if hasattr(part, "model_dump") else part
                    for part in value
                ]
            else:
                payload[key] = [normalize_text(item) for item in value] if isinstance(value, list) else normalize_text(str(value)) if isinstance(value, str) else value
        record.payload = payload
        await db.commit()
        await self._invalidate(record)
        logger.info("编辑 AI 记录 id=%s actor=%s", record.id, actor)
        return record

    # ------------------------------------------------------------------ 通过
    @staticmethod
    def _card_fields_from_record(record: AIFallbackRecord) -> dict[str, Any]:
        payload = record.payload or {}
        brand = normalize_text(str(payload.get("brand") or record.brand or ""))
        model = normalize_text(str(payload.get("model") or record.model or "")).upper()
        code = normalize_text(str(payload.get("code") or record.code or ""))
        summary = normalize_text(str(payload.get("fault_summary") or ""))
        if not summary:
            raise ValidationAppError("AI 记录缺少故障说明，无法入库")
        title = normalize_text(str(payload.get("title") or "")) or summary[:60]
        causes = payload.get("causes") or []
        steps = payload.get("steps") or []
        parts = payload.get("parts") or []
        safety_notes = payload.get("safety_notes") or []
        confidence = payload.get("confidence")
        if not isinstance(confidence, (int, float)):
            confidence = None
        return {
            "brand": brand,
            "model": model,
            "code": code,
            "code_key": normalize_code(code),
            "title": title,
            "fault_summary": summary,
            "causes": causes,
            "steps": steps,
            "parts": parts,
            "safety_notes": safety_notes,
            "confidence": float(confidence) if confidence is not None else None,
        }

    def _make_fault_card(self, record: AIFallbackRecord, *, actor: str) -> FaultCard:
        fields = self._card_fields_from_record(record)
        card = FaultCard(
            **fields,
            source="ai_reviewed",
            review_status="published",
            ai_record_id=record.id,
            created_by=actor,
            updated_by=actor,
        )
        card.search_text = build_search_text(
            brand=card.brand,
            model=card.model,
            code=card.code,
            code_key=card.code_key,
            title=card.title,
            fault_summary=card.fault_summary,
            causes=card.causes,
            steps=card.steps,
            parts=card.parts,
            safety_notes=card.safety_notes,
        )
        return card

    async def approve(
        self,
        db: AsyncSession,
        record_id: int,
        *,
        actor: str,
        review_note: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        """审核通过：同一事务写 fault_cards + 更新记录 + 审计；提交后失效缓存。"""
        record = await self.get_record(db, record_id)
        if record.status != "pending":
            raise ConflictError(f"记录当前状态为 {record.status}，不能重复审核")
        card = self._make_fault_card(record, actor=actor)
        db.add(card)
        await db.flush()
        record.status = "approved"
        record.fault_card_id = card.id
        record.reviewed_by = actor
        record.reviewed_at = utcnow()
        record.review_note = review_note or ""
        await add_audit(
            db,
            actor=actor,
            action="approve_ai",
            target=str(record.id),
            detail={
                "fault_card_id": card.id,
                "fault_card_public_id": card.public_id,
                "query": record.request_query,
                "review_note": review_note or "",
            },
            client_ip=client_ip,
        )
        # 同一事务提交：fault_cards + 记录状态 + audit_events
        await db.commit()
        invalidated = await self._invalidate(record)
        logger.info(
            "AI 审核通过 record=%s fault_card=%s actor=%s 失效缓存=%s",
            record.id,
            card.id,
            actor,
            len(invalidated),
        )
        return {
            "ok": True,
            "fault_card_id": card.id,
            "fault_card_public_id": card.public_id,
            "invalidated_cache_keys": invalidated,
        }

    async def reject(
        self,
        db: AsyncSession,
        record_id: int,
        *,
        reason: str,
        actor: str,
        client_ip: str = "",
    ) -> dict[str, Any]:
        record = await self.get_record(db, record_id)
        if record.status != "pending":
            raise ConflictError(f"记录当前状态为 {record.status}，不能重复审核")
        record.status = "rejected"
        record.review_note = reason
        record.reviewed_by = actor
        record.reviewed_at = utcnow()
        await add_audit(
            db,
            actor=actor,
            action="reject_ai",
            target=str(record.id),
            detail={"reason": reason, "query": record.request_query},
            client_ip=client_ip,
        )
        await db.commit()
        invalidated = await self._invalidate(record)
        logger.info("AI 审核驳回 record=%s actor=%s", record.id, actor)
        return {"ok": True, "invalidated_cache_keys": invalidated}

    async def batch_approve(
        self,
        db: AsyncSession,
        ids: list[int],
        *,
        actor: str,
        review_note: str = "",
        client_ip: str = "",
    ) -> dict[str, Any]:
        """批量通过（≤100）：单事务处理全部记录。

        性能优化（新增）：一次 IN 查询取回记录、一次 flush 拿卡片 id、提交后一次
        invalidate_many 批量失效，避免 100 条时 100 次 get/查询与索引全量读。
        """
        if len(ids) > 100:
            raise ValidationAppError("批量审核单次最多 100 条")
        approved: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        id_list = [int(item) for item in ids]
        rows = (
            await db.execute(select(AIFallbackRecord).where(AIFallbackRecord.id.in_(id_list)))
        ).scalars().all()
        by_id = {record.id: record for record in rows}
        pending_pairs: list[tuple[AIFallbackRecord, FaultCard]] = []
        seen: set[int] = set()
        for record_id in id_list:
            if record_id in seen:
                skipped.append({"id": record_id, "reason": "duplicate"})
                continue
            seen.add(record_id)
            record = by_id.get(record_id)
            if record is None:
                skipped.append({"id": record_id, "reason": "not_found"})
                continue
            if record.status != "pending":
                skipped.append({"id": record_id, "reason": f"status={record.status}"})
                continue
            pending_pairs.append((record, self._make_fault_card(record, actor=actor)))

        if pending_pairs:
            for _record, card in pending_pairs:
                db.add(card)
            await db.flush()  # 一次 flush 给所有卡片分配 id
            specs: list[dict[str, Any]] = []
            for record, card in pending_pairs:
                record.status = "approved"
                record.fault_card_id = card.id
                record.reviewed_by = actor
                record.reviewed_at = utcnow()
                record.review_note = review_note or ""
                specs.append(
                    {
                        "query": record.request_query,
                        "brand": record.brand,
                        "model": record.model,
                        "code": record.code,
                    }
                )
                approved.append({"id": record.id, "fault_card_id": card.id})
        else:
            specs = []
        await add_audit(
            db,
            actor=actor,
            action="batch_approve_ai",
            target=",".join(str(item) for item in ids)[:200],
            detail={"approved": len(approved), "skipped": len(skipped), "review_note": review_note or ""},
            client_ip=client_ip,
        )
        await db.commit()
        invalidated = await self.cache.invalidate_many(specs) if specs else []
        logger.info("AI 批量审核通过 approved=%s skipped=%s actor=%s", len(approved), len(skipped), actor)
        return {
            "ok": True,
            "approved": approved,
            "skipped": skipped,
            "invalidated_cache_keys": invalidated,
        }

    # ------------------------------------------------------------------ 缓存失效
    async def _invalidate(self, record: AIFallbackRecord) -> list[str]:
        return await self.cache.invalidate(
            query=record.request_query,
            brand=record.brand,
            model=record.model,
            code=record.code,
        )

    # ------------------------------------------------------------------ 序列化辅助
    def brief(self, record: AIFallbackRecord) -> dict[str, Any]:
        return ai_record_brief(record, self.tz)

    def detail(self, record: AIFallbackRecord) -> dict[str, Any]:
        return ai_record_detail(record, self.tz)
