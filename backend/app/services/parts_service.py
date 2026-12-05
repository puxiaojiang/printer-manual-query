"""配件资料上传（文件落卷，元数据入 parts_assets）。"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import BadRequestError
from app.core.logging import get_logger
from app.core.utils import normalize_text
from app.db.models import PartsAsset
from app.services.serializers import parts_asset_dict

logger = get_logger("parts")


class PartsService:
    """配件资料元数据管理。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def create_asset(
        self,
        db: AsyncSession,
        *,
        filename: str,
        content: bytes,
        brand: str = "",
        model: str = "",
        part_no: str = "",
        name: str = "",
        actor: str = "",
    ) -> PartsAsset:
        if not content:
            raise BadRequestError("上传文件为空")
        directory = Path(self.settings.PARTS_STORAGE_DIR).expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename or "part.bin").name
        target = directory / f"{uuid.uuid4().hex[:10]}_{safe_name}"
        target.write_bytes(content)
        asset = PartsAsset(
            brand=normalize_text(brand),
            model=normalize_text(model).upper(),
            part_no=normalize_text(part_no),
            name=normalize_text(name) or safe_name,
            file_path=str(target),
            file_md5=hashlib.md5(content).hexdigest(),  # noqa: S324 - 文件校验用途
            file_size=len(content),
            uploaded_by=actor,
        )
        db.add(asset)
        await db.commit()
        logger.info("配件资料上传 id=%s file=%s", asset.id, target.name)
        return asset

    async def list_assets(
        self,
        db: AsyncSession,
        *,
        brand: str | None = None,
        model: str | None = None,
        part_no: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        conditions = []
        if brand:
            conditions.append(PartsAsset.brand == normalize_text(brand))
        if model:
            conditions.append(PartsAsset.model == normalize_text(model).upper())
        if part_no:
            conditions.append(PartsAsset.part_no == normalize_text(part_no))
        stmt = select(PartsAsset)
        count_stmt = select(func.count()).select_from(PartsAsset)
        for condition in conditions:
            stmt = stmt.where(condition)
            count_stmt = count_stmt.where(condition)
        total = int((await db.execute(count_stmt)).scalar_one() or 0)
        rows = (
            await db.execute(
                stmt.order_by(PartsAsset.id.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
        return {
            "ok": True,
            "items": [parts_asset_dict(item, self.settings.TZ) for item in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
