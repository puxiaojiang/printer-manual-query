"""单元测试：离线包全量/增量 diff、分块 gzip JSONL、MD5/SHA256、manifest HMAC 签名。"""

from __future__ import annotations

import gzip
import hashlib
import itertools
import json
import re
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.security import verify_manifest_signature
from app.core.utils import normalize_code, utcnow
from app.db.base import Base
from app.db.models import FaultCard, OfflineLibraryVersion, OfflinePackageChunk
from app.services.offline_service import OfflineBuildError, OfflineService
from tests.helpers import make_settings

_counter = itertools.count(1)


def _card(brand: str, model: str, code: str, summary: str) -> FaultCard:
    return FaultCard(
        brand=brand,
        model=model,
        code=code,
        code_key=normalize_code(code),
        title=f"{code} 故障",
        fault_summary=summary,
        causes=["原因1"],
        steps=["步骤1", "步骤2"],
        parts=[],
        safety_notes=[],
        source="manual",
        review_status="published",
    )


@pytest_asyncio.fixture
async def offline_env(tmp_path):
    """返回 (settings, sessionmaker) 工厂，每个测试独立 sqlite。"""
    engines = []

    async def _make(**overrides):
        index = next(_counter)
        db_dir = tmp_path / f"offline-db-{index}"
        db_dir.mkdir(parents=True, exist_ok=True)
        settings = make_settings(
            db_dir, {"OFFLINE_CHUNK_SIZE_BYTES": 4096, "OFFLINE_STORAGE_DIR": str(db_dir / "offline"), **overrides}
        )
        engine = create_async_engine(settings.DATABASE_URL)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        engines.append(engine)
        return settings, async_sessionmaker(engine, expire_on_commit=False)

    yield _make
    for engine in reversed(engines):
        await engine.dispose()


async def test_build_full_package_chunks_and_signature(offline_env):
    settings, sessionmaker = await offline_env()
    service = OfflineService(settings)
    async with sessionmaker() as db:
        for index in range(3):
            db.add(_card("惠普", f"M70{index}", f"E00{index}", f"故障说明 {index}"))
        await db.commit()

        row = await service.build(db, notes="首版全量", created_by="tester")
        await db.commit()

        assert row.status == "draft"
        assert row.card_count == 3
        assert row.adds == 3
        assert row.updates == 0
        assert row.deletes == 0
        assert row.chunk_count >= 1
        assert re.match(r"^\d{8}\.\d+$", row.version)

        chunk_rows = (await db.execute(select(OfflinePackageChunk))).scalars().all()
        assert len(chunk_rows) == row.chunk_count
        total_lines = 0
        for chunk in chunk_rows:
            path = Path(chunk.file_path)
            assert path.exists()
            raw = path.read_bytes()
            assert hashlib.md5(raw).hexdigest() == chunk.md5  # noqa: S324
            assert hashlib.sha256(raw).hexdigest() == chunk.sha256
            assert len(raw) == chunk.size_bytes
            lines = gzip.decompress(raw).decode("utf-8").strip().splitlines()
            total_lines += len(lines)
            first = json.loads(lines[0])
            assert first["deleted"] is False
            assert "fault_summary" in first and "steps" in first
        assert total_lines == 3

        manifest = service.manifest_payload(row)
        assert verify_manifest_signature(manifest, settings.OFFLINE_SIGN_KEY) is True
        tampered = dict(manifest)
        tampered["card_count"] = 999
        assert verify_manifest_signature(tampered, settings.OFFLINE_SIGN_KEY) is False

        published = await service.publish(db, row.id)
        await db.commit()
        assert published.status == "published"
        assert published.published_at is not None

        latest = await service.latest(db, use_cache=False)
        assert latest is not None and latest.version == row.version
        latest_response = await service.latest_response(db, current_version="")
        assert latest_response["update_available"] is True
        assert latest_response["update_type"] == "full"
        assert latest_response["latest"]["chunk_count"] == row.chunk_count
        assert latest_response["latest"]["signature"] == row.signature
        assert latest_response["latest"]["size"] == row.size_bytes
        assert latest_response["latest"]["md5"] and latest_response["latest"]["sha256"]


async def test_incremental_build_diff_adds_updates_deletes(offline_env):
    settings, sessionmaker = await offline_env()
    service = OfflineService(settings)
    async with sessionmaker() as db:
        db.add(_card("惠普", "M706", "E001", "原始故障说明一"))
        db.add(_card("惠普", "M706", "E002", "原始故障说明二"))
        await db.commit()

        v1 = await service.build(db)
        await db.commit()
        await service.publish(db, v1.id)
        await db.commit()

        cards = (await db.execute(select(FaultCard).order_by(FaultCard.id))).scalars().all()
        # 更新一张、归档一张、新增一张
        cards[0].fault_summary = "更新后的故障说明一"
        cards[0].updated_at = utcnow()
        cards[1].review_status = "archived"
        db.add(_card("佳能", "MF113", "E003", "新增故障说明三"))
        await db.commit()

        v2 = await service.build(db)
        await db.commit()
        assert v2.base_version == v1.version
        assert v2.card_count == 2  # 现存 published 卡片数
        assert v2.adds == 1
        assert v2.updates == 1
        assert v2.deletes == 1

        manifest = service.manifest_payload(v2)
        assert manifest["update_type"] == "delta"
        assert manifest["deletes"] == [cards[1].public_id]

        total_lines = 0
        for chunk_row in (await db.execute(select(OfflinePackageChunk).where(OfflinePackageChunk.version_id == v2.id))).scalars().all():
            raw = Path(chunk_row.file_path).read_bytes()
            lines = gzip.decompress(raw).decode("utf-8").strip().splitlines()
            total_lines += len(lines)
            for line in lines:
                payload = json.loads(line)
                assert payload["deleted"] is False
                assert payload["fault_summary"] != "原始故障说明一"  # 旧 content 不再下发
        assert total_lines == 2  # adds + updates

        await service.publish(db, v2.id)
        await db.commit()
        old = await db.get(OfflineLibraryVersion, v1.id)
        assert old.status == "archived"
        latest = await service.latest(db)
        assert latest is not None and latest.version == v2.version

        latest_response = await service.latest_response(db, current_version=v1.version)
        assert latest_response["update_available"] is True
        # 从上一发布版本升级 → 增量包
        assert latest_response["update_type"] == "delta"


async def test_build_limit_guard(offline_env):
    settings, sessionmaker = await offline_env(OFFLINE_MAX_REBUILD_CARDS=2)
    service = OfflineService(settings)
    async with sessionmaker() as db:
        for index in range(3):
            db.add(_card("惠普", f"M80{index}", f"E10{index}", f"说明 {index}"))
        await db.commit()
        with_tmp = await service.latest(db, use_cache=False)
        assert with_tmp is None
        try:
            await service.build(db)
        except OfflineBuildError as exc:
            assert "OFFLINE_MAX_REBUILD_CARDS" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("超过构建上限应抛出 OfflineBuildError")
        await db.rollback()
