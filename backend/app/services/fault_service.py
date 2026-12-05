"""故障库服务：人工 CRUD、导入（CSV/JSONL）、导出、缓存失效。

写入时维护 search_text（brand+model+code+title+summary+steps/causes/parts 拼接，去重空格）。
删除为软删除（review_status=archived）。
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any, AsyncIterator

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import BadRequestError, NotFoundError
from app.core.logging import get_logger
from app.core.utils import normalize_code, normalize_query_key, normalize_text, utcnow
from app.db.models import FaultCard, ImportJob
from app.schemas.admin import FaultCardCreate, FaultCardUpdate
from app.services.cache_service import CacheService
from app.services.serializers import fault_card_admin_dict

logger = get_logger("fault_service")

EXPORT_COLUMNS = [
    "id",
    "public_id",
    "brand",
    "model",
    "code",
    "code_key",
    "title",
    "fault_summary",
    "causes",
    "steps",
    "parts",
    "safety_notes",
    "source",
    "review_status",
    "confidence",
    "manual_id",
    "page_no",
    "created_at",
    "updated_at",
]

IMPORT_COLUMNS = {
    "brand",
    "model",
    "code",
    "title",
    "fault_summary",
    "causes",
    "steps",
    "parts",
    "safety_notes",
    "source",
    "review_status",
    "confidence",
    "legacy_manual_id",
    "legacy_page_no",
}


def build_search_text(
    *,
    brand: str = "",
    model: str = "",
    code: str = "",
    code_key: str = "",
    title: str = "",
    fault_summary: str = "",
    causes: list[Any] | None = None,
    steps: list[Any] | None = None,
    parts: list[Any] | None = None,
    safety_notes: list[Any] | None = None,
) -> str:
    """构建检索文本（去重、压缩空白、截断 8000 字）。"""
    pieces: list[str] = [brand, model, code, code_key, title, fault_summary]
    for group in (steps, causes, safety_notes):
        for item in group or []:
            pieces.append(str(item))
    for part in parts or []:
        if isinstance(part, dict):
            pieces.append(str(part.get("name") or ""))
            pieces.append(str(part.get("part_no") or ""))
            pieces.append(str(part.get("note") or ""))
        else:
            pieces.append(str(part))
    seen: set[str] = set()
    result: list[str] = []
    for piece in pieces:
        text = normalize_text(piece)
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return " ".join(result)[:8000]


def _apply_search_text(card: FaultCard) -> None:
    card.search_text = build_search_text(
        brand=card.brand or "",
        model=card.model or "",
        code=card.code or "",
        code_key=card.code_key or "",
        title=card.title or "",
        fault_summary=card.fault_summary or "",
        causes=card.causes or [],
        steps=card.steps or [],
        parts=card.parts or [],
        safety_notes=card.safety_notes or [],
    )


class FaultService:
    """故障卡 CRUD/导入/导出（写操作后失效相关缓存）。"""

    def __init__(self, settings: Settings, cache: CacheService) -> None:
        self.settings = settings
        self.cache = cache
        self.tz = settings.TZ

    # ------------------------------------------------------------------ 查询
    async def get_card(self, db: AsyncSession, card_id: int) -> FaultCard:
        card = await db.get(FaultCard, int(card_id))
        if card is None:
            raise NotFoundError("故障卡不存在")
        return card

    async def list_cards(
        self,
        db: AsyncSession,
        *,
        q: str | None = None,
        brand: str | None = None,
        model: str | None = None,
        code: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[FaultCard], int]:
        conditions = []
        if q:
            like = f"%{normalize_text(q)}%"
            conditions.append(FaultCard.search_text.ilike(like))
        if brand:
            conditions.append(FaultCard.brand == normalize_text(brand))
        if model:
            conditions.append(FaultCard.model == normalize_text(model).upper())
        if code:
            conditions.append(FaultCard.code_key == normalize_code(code))
        if status:
            conditions.append(FaultCard.review_status == status)
        stmt = select(FaultCard)
        count_stmt = select(func.count()).select_from(FaultCard)
        for condition in conditions:
            stmt = stmt.where(condition)
            count_stmt = count_stmt.where(condition)
        total = int((await db.execute(count_stmt)).scalar_one() or 0)
        stmt = (
            stmt.order_by(FaultCard.updated_at.desc(), FaultCard.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return list(rows), total

    # ------------------------------------------------------------------ 写入
    async def create_card(
        self,
        db: AsyncSession,
        data: FaultCardCreate,
        *,
        actor: str,
    ) -> tuple[FaultCard, list[str]]:
        card = FaultCard(
            public_id=None,  # 由模型默认值生成
            brand=normalize_text(data.brand),
            model=normalize_text(data.model).upper(),
            code=normalize_text(data.code),
            code_key=normalize_code(data.code),
            title=normalize_text(data.title) or normalize_text(data.fault_summary)[:60],
            fault_summary=normalize_text(data.fault_summary),
            causes=data.causes,
            steps=data.steps,
            parts=[part.model_dump(exclude_none=True) for part in data.parts],
            safety_notes=data.safety_notes,
            source=data.source,
            review_status=data.review_status,
            confidence=data.confidence,
            legacy_manual_id=data.legacy_manual_id,
            legacy_page_no=data.legacy_page_no,
            created_by=actor,
            updated_by=actor,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        _apply_search_text(card)
        db.add(card)
        await db.flush()
        await db.commit()
        invalidated = await self._invalidate_for_card(card)
        logger.info("新建故障卡 id=%s actor=%s", card.id, actor)
        return card, invalidated

    async def update_card(
        self,
        db: AsyncSession,
        card_id: int,
        data: FaultCardUpdate,
        *,
        actor: str,
    ) -> tuple[FaultCard, list[str]]:
        card = await self.get_card(db, card_id)
        old_meta = (card.brand, card.model, card.code)
        updates = data.model_dump(exclude_unset=True, exclude_none=True)
        if "parts" in updates and updates["parts"] is not None:
            updates["parts"] = [
                part.model_dump(exclude_none=True) if hasattr(part, "model_dump") else part
                for part in updates["parts"]
            ]
        for key, value in updates.items():
            if key in ("brand", "model", "title", "fault_summary", "code_key"):
                continue
            setattr(card, key, value)
        if "brand" in updates:
            card.brand = normalize_text(str(updates["brand"]))
        if "model" in updates:
            card.model = normalize_text(str(updates["model"])).upper()
        if "code" in updates:
            card.code = normalize_text(str(updates["code"]))
            card.code_key = normalize_code(card.code)
        if "title" in updates:
            card.title = normalize_text(str(updates["title"]))
        if "fault_summary" in updates:
            card.fault_summary = normalize_text(str(updates["fault_summary"]))
        if card.review_status == "published":
            card.updated_at = utcnow()
            card.updated_by = actor
        _apply_search_text(card)
        await db.flush()
        await db.commit()
        invalidated = await self.cache.invalidate(brand=old_meta[0], model=old_meta[1], code=old_meta[2])
        invalidated += await self._invalidate_for_card(card)
        logger.info("更新故障卡 id=%s actor=%s 失效缓存=%s", card.id, actor, len(invalidated))
        return card, invalidated

    async def archive_card(self, db: AsyncSession, card_id: int, *, actor: str) -> tuple[FaultCard, list[str]]:
        card = await self.get_card(db, card_id)
        card.review_status = "archived"
        card.updated_by = actor
        card.updated_at = utcnow()
        await db.commit()
        invalidated = await self._invalidate_for_card(card)
        logger.info("归档故障卡 id=%s actor=%s", card.id, actor)
        return card, invalidated

    async def publish_card(self, db: AsyncSession, card_id: int, *, actor: str) -> tuple[FaultCard, list[str]]:
        card = await self.get_card(db, card_id)
        card.review_status = "published"
        card.updated_by = actor
        card.updated_at = utcnow()
        await db.commit()
        invalidated = await self._invalidate_for_card(card)
        return card, invalidated

    # ------------------------------------------------------------------ 缓存失效
    async def _invalidate_for_card(self, card: FaultCard) -> list[str]:
        if not any([card.brand, card.model, card.code]):
            # 无结构化标识的卡片：无法精确失效，清空搜索缓存保证一致性
            return await self.cache.clear()
        return await self.cache.invalidate(
            brand=card.brand or "", model=card.model or "", code=card.code or ""
        )

    async def invalidate_for_values(
        self,
        *,
        query: str | None = None,
        brand: str | None = None,
        model: str | None = None,
        code: str | None = None,
    ) -> list[str]:
        return await self.cache.invalidate(query=query, brand=brand, model=model, code=code)

    # ------------------------------------------------------------------ 导入
    def _parse_import_rows(self, content: bytes, filename: str) -> list[dict[str, Any]]:
        """解析 CSV / JSONL 为行 dict 列表。"""
        text = content.decode("utf-8-sig", errors="replace")
        rows: list[dict[str, Any]] = []
        if filename.lower().endswith(".csv") or text.lstrip().startswith("brand,"):
            reader = csv.DictReader(io.StringIO(text))
            for raw in reader:
                rows.append({key.strip(): (value or "").strip() if isinstance(value, str) else value for key, value in raw.items() if key})
            return rows
        for line_no, line in enumerate(text.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise BadRequestError(f"JSONL 第 {line_no} 行解析失败：{exc.msg}") from exc
            if not isinstance(item, dict):
                raise BadRequestError(f"JSONL 第 {line_no} 行不是对象")
            rows.append(item)
        return rows

    @staticmethod
    def _decode_json_field(value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return []
            if text[0] in "[{":
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return []
        return value if value is not None else []

    def _coerce_import_row(self, row: dict[str, Any]) -> FaultCardCreate:
        """把 CSV 行的 JSON 字符串字段转换为列表，再交给 Pydantic 校验。"""
        data = {key: value for key, value in row.items() if key in IMPORT_COLUMNS}
        for field in ("causes", "steps", "parts", "safety_notes"):
            if field in data:
                data[field] = self._decode_json_field(data[field])
        if isinstance(data.get("parts"), list):
            data["parts"] = [
                part if isinstance(part, dict) else {"name": str(part)}
                for part in data["parts"]
            ]
        if data.get("review_status") not in ("draft", "published"):
            data.pop("review_status", None)
        if data.get("source") not in ("manual", "legacy_import", "import", "ai_reviewed"):
            data.pop("source", None)
        for field in ("legacy_manual_id", "legacy_page_no", "confidence"):
            value = data.get(field)
            if value in ("", None):
                data.pop(field, None)
            elif isinstance(value, str):
                try:
                    data[field] = int(value) if field != "confidence" else float(value)
                except ValueError:
                    data.pop(field, None)
        return FaultCardCreate(**data)

    async def import_file(
        self,
        db: AsyncSession,
        *,
        content: bytes,
        filename: str,
        actor: str,
    ) -> dict[str, Any]:
        """导入 CSV/JSONL 故障卡，返回 {job_id, accepted, rejected, errors}。"""
        if not content:
            raise BadRequestError("导入文件为空")
        try:
            rows = self._parse_import_rows(content, filename)
        except BadRequestError:
            raise
        total = len(rows)
        accepted = 0
        errors: list[dict[str, Any]] = []
        created_cards: list[FaultCard] = []
        for index, row in enumerate(rows, start=1):
            try:
                data = self._coerce_import_row(row)
                card = FaultCard(
                    brand=normalize_text(data.brand),
                    model=normalize_text(data.model).upper(),
                    code=normalize_text(data.code),
                    code_key=normalize_code(data.code),
                    title=normalize_text(data.title) or normalize_text(data.fault_summary)[:60],
                    fault_summary=normalize_text(data.fault_summary),
                    causes=data.causes,
                    steps=data.steps,
                    parts=[part.model_dump(exclude_none=True) for part in data.parts],
                    safety_notes=data.safety_notes,
                    source=data.source,
                    review_status=data.review_status,
                    confidence=data.confidence,
                    legacy_manual_id=data.legacy_manual_id,
                    legacy_page_no=data.legacy_page_no,
                    created_by=actor,
                    updated_by=actor,
                )
                _apply_search_text(card)
                db.add(card)
                created_cards.append(card)
                accepted += 1
            except Exception as exc:  # noqa: BLE001 - 单行失败不影响整体
                errors.append({"line": index, "error": str(exc)[:300]})
                if len(errors) >= 100:
                    break
        job = ImportJob(
            job_type="fault_cards",
            status="done",
            filename=filename,
            total=total,
            processed=total,
            accepted=accepted,
            rejected=total - accepted,
            errors=errors,
            created_by=actor,
            finished_at=utcnow(),
        )
        db.add(job)
        await db.flush()
        await db.commit()
        if created_cards:
            keys: list[str] = []
            for card in created_cards[:200]:
                keys += await self._invalidate_for_card(card)
        logger.info(
            "导入故障卡 file=%s accepted=%s rejected=%s job=%s", filename, accepted, total - accepted, job.id
        )
        return {
            "ok": True,
            "job_id": job.id,
            "accepted": accepted,
            "rejected": total - accepted,
            "errors": errors,
            "total": total,
        }

    # ------------------------------------------------------------------ 导出
    def _card_to_export_row(self, card: FaultCard) -> dict[str, Any]:
        data = fault_card_admin_dict(card, self.tz)
        return {
            "id": data["id"],
            "public_id": data["public_id"],
            "brand": data["brand"],
            "model": data["model"],
            "code": data["code"],
            "code_key": data["code_key"],
            "title": data["title"],
            "fault_summary": data["fault_summary"],
            "causes": json.dumps(data["causes"], ensure_ascii=False),
            "steps": json.dumps(data["steps"], ensure_ascii=False),
            "parts": json.dumps(data["parts"], ensure_ascii=False),
            "safety_notes": json.dumps(data["safety_notes"], ensure_ascii=False),
            "source": data["source"],
            "review_status": data["review_status"],
            "confidence": "" if data["confidence"] is None else data["confidence"],
            "manual_id": "" if data["manual_id"] is None else data["manual_id"],
            "page_no": "" if data["page_no"] is None else data["page_no"],
            "created_at": data["created_at"],
            "updated_at": data["updated_at"],
        }

    async def export_csv(
        self,
        db: AsyncSession,
        *,
        q: str | None = None,
        brand: str | None = None,
        model: str | None = None,
        code: str | None = None,
        status: str | None = None,
        batch_size: int = 500,
    ) -> AsyncIterator[str]:
        """流式导出 CSV（UTF-8 BOM 由路由加在首行）。"""
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        yield buffer.getvalue()
        page = 1
        while True:
            rows, _total = await self.list_cards(
                db,
                q=q,
                brand=brand,
                model=model,
                code=code,
                status=status,
                page=page,
                page_size=batch_size,
            )
            if not rows:
                break
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
            for card in rows:
                writer.writerow(self._card_to_export_row(card))
            yield buffer.getvalue()
            if len(rows) < batch_size:
                break
            page += 1
