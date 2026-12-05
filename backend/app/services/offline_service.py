"""离线库：构建全量/增量包（分块 gzip JSONL + MD5/SHA256 + manifest HMAC 签名）、
发布/归档、App 侧 latest/manifest/chunk/report，以及客户端版本统计。

设计（docs/01 第 2.4 节、docs/03 第 5 节）：
- 版本号 YYYYMMDD.N（OFFLINE_VERSION_PREFIX 前缀 + 当天自增）。
- 构建时与上一个已发布版本的索引做 diff：adds/updates/deletes；
  全量包包含全部已发布 fault_cards，增量包只包含新增/变更卡片，deletes 为 public_id 列表。
- 每个版本额外保存「全量索引」（id→内容哈希），供后续版本 diff；索引按行流式写出。
- 分块直接写盘（不把全部卡片载入内存），每块记录 MD5/SHA256/压缩后大小。
- manifest 用 OFFLINE_SIGN_KEY 做 HMAC-SHA256 签名（canonical JSON，不含 signature）。
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any, AsyncIterator

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.security import canonical_json, hmac_sha256_hex, sign_manifest, verify_manifest_signature
from app.core.utils import (
    ensure_utc,
    is_version_older_than,
    normalize_text,
    sha256_hex,
    to_local_iso,
    utcnow,
    version_tuple,
)
from app.db.models import ClientVersion, FaultCard, OfflineLibraryVersion, OfflinePackageChunk
from app.services.serializers import fault_card_offline_dict, offline_version_dict

logger = get_logger("offline")

LATEST_CACHE_SECONDS = 10.0


class OfflineBuildError(Exception):
    """离线包构建失败（超限/无数据等）。"""


class OfflineService:
    """离线库版本与分块管理。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.tz = settings.TZ
        self._latest_cache: tuple[float, OfflineLibraryVersion | None] | None = None

    # ------------------------------------------------------------------ 路径
    @property
    def storage_root(self) -> Path:
        return Path(self.settings.OFFLINE_STORAGE_DIR).expanduser().resolve()

    def version_dir(self, version: str) -> Path:
        return self.storage_root / "versions" / version

    def chunk_path(self, version: str, seq: int) -> Path:
        return self.version_dir(version) / f"chunk_{int(seq):04d}.jsonl.gz"

    def index_path(self, version: str) -> Path:
        return self.version_dir(version) / "index.jsonl.gz"

    def manifest_path(self, version: str) -> Path:
        return self.version_dir(version) / "manifest.json"

    def full_package_path(self, version: str) -> Path:
        return self.storage_root / "full" / f"{version}.sqlite.gz"

    # ------------------------------------------------------------------ 版本号/查询
    async def _next_version(self, db: AsyncSession) -> str:
        prefix = self.settings.OFFLINE_VERSION_PREFIX or ""
        today = utcnow().astimezone(self.settings.tzinfo).strftime("%Y%m%d")
        base = f"{prefix}{today}."
        rows = (
            await db.execute(
                select(OfflineLibraryVersion.version).where(
                    OfflineLibraryVersion.version.like(f"{base}%")
                )
            )
        ).scalars().all()
        max_index = 0
        for version in rows:
            suffix = str(version)[len(base):]
            if suffix.isdigit():
                max_index = max(max_index, int(suffix))
        return f"{base}{max_index + 1}"

    async def get_version(self, db: AsyncSession, version_or_id: str | int) -> OfflineLibraryVersion | None:
        if isinstance(version_or_id, int) or str(version_or_id).isdigit():
            return await db.get(OfflineLibraryVersion, int(version_or_id))
        return (
            await db.execute(
                select(OfflineLibraryVersion).where(
                    OfflineLibraryVersion.version == str(version_or_id)
                )
            )
        ).scalar_one_or_none()

    async def latest(self, db: AsyncSession, *, use_cache: bool = True) -> OfflineLibraryVersion | None:
        now = time.monotonic()
        if use_cache and self._latest_cache and (now - self._latest_cache[0]) < LATEST_CACHE_SECONDS:
            return self._latest_cache[1]
        row = (
            await db.execute(
                select(OfflineLibraryVersion)
                .where(OfflineLibraryVersion.status == "published")
                .order_by(OfflineLibraryVersion.published_at.desc(), OfflineLibraryVersion.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        self._latest_cache = (now, row)
        return row

    def invalidate_latest_cache(self) -> None:
        self._latest_cache = None

    async def list_versions(
        self, db: AsyncSession, *, status: str | None = None, limit: int = 200
    ) -> list[OfflineLibraryVersion]:
        stmt = select(OfflineLibraryVersion).order_by(OfflineLibraryVersion.id.desc()).limit(limit)
        if status:
            stmt = stmt.where(OfflineLibraryVersion.status == status)
        return list((await db.execute(stmt)).scalars().all())

    # ------------------------------------------------------------------ 构建
    async def build(
        self,
        db: AsyncSession,
        *,
        base_version: str | None = None,
        notes: str = "",
        created_by: str = "",
    ) -> OfflineLibraryVersion:
        """构建新草稿版本（对 published fault_cards 全量/增量 diff 上一发布版本）。"""
        max_cards = max(1, int(self.settings.OFFLINE_MAX_REBUILD_CARDS))
        base_row: OfflineLibraryVersion | None = None
        if base_version:
            base_row = await self.get_version(db, base_version)
            if base_row is None:
                raise OfflineBuildError(f"基础版本不存在：{base_version}")
        else:
            base_row = await self.latest(db, use_cache=False)

        base_index: dict[str, str] = {}
        if base_row is not None:
            base_index = self._load_index(base_row.version)
            if base_row.card_count and not base_index:
                # 索引文件缺失（历史版本/被清理）→ 退化为全量构建
                logger.warning("基础版本 %s 索引缺失，退化为全量构建", base_row.version)
                base_row = None
                base_index = {}

        version = await self._next_version(db)
        storage_dir = self.version_dir(version)
        storage_dir.mkdir(parents=True, exist_ok=True)

        row = OfflineLibraryVersion(
            version=version,
            base_version=base_row.version if base_row is not None else None,
            status="draft",
            notes=notes or "",
            created_by=created_by or "",
            created_at=utcnow(),
        )
        db.add(row)
        await db.flush()

        chunk_size = max(64 * 1024, int(self.settings.OFFLINE_CHUNK_SIZE_BYTES))
        chunk_lines: list[str] = []
        chunk_line_bytes = 0
        chunks: list[dict[str, Any]] = []
        total_size = 0
        adds = updates = processed = 0
        new_index: dict[str, str] = {}
        seq = 0

        async def flush_chunk() -> None:
            nonlocal chunk_lines, chunk_line_bytes, total_size, seq
            if not chunk_lines:
                return
            seq += 1
            raw = ("\n".join(chunk_lines) + "\n").encode("utf-8")
            # 新增：gzip 压缩与写盘放线程池，避免构建期间阻塞事件循环（B8）。
            compressed = await asyncio.to_thread(gzip.compress, raw, 6)
            path = self.chunk_path(version, seq)
            await asyncio.to_thread(path.write_bytes, compressed)
            chunks.append(
                {
                    "seq": seq,
                    "md5": hashlib.md5(compressed).hexdigest(),  # noqa: S324 - 校验用途
                    "sha256": hashlib.sha256(compressed).hexdigest(),
                    "size": len(compressed),
                    "lines": len(chunk_lines),
                }
            )
            total_size += len(compressed)
            chunk_lines = []
            chunk_line_bytes = 0

        async for card in self._iter_published_cards(db, max_cards=max_cards):
            processed += 1
            payload = fault_card_offline_dict(card, self.tz)
            card_id = str(payload.get("id") or "")
            if not card_id:
                continue
            content_hash = sha256_hex(canonical_json(payload))
            new_index[card_id] = content_hash
            previous_hash = base_index.get(card_id)
            changed = previous_hash is None or previous_hash != content_hash
            if previous_hash is None:
                adds += 1
            elif changed:
                updates += 1
            if not changed:
                # 未变化卡片：仅全量包需要下发
                if base_row is not None:
                    continue
            line = canonical_json(payload)
            chunk_lines.append(line)
            chunk_line_bytes += len(line.encode("utf-8")) + 1
            if chunk_line_bytes >= chunk_size:
                await flush_chunk()
                if len(chunks) > 50000:  # 防御：极端情况下防止无限写
                    raise OfflineBuildError("离线包分块数量异常，已中止构建")
        await flush_chunk()

        deletes = sorted(set(base_index.keys()) - set(new_index.keys()))
        update_type = "delta" if base_row is not None else "full"
        created_at_iso = to_local_iso(utcnow(), self.tz)
        manifest: dict[str, Any] = {
            "version": version,
            "base_version": base_row.version if base_row is not None else None,
            "update_type": update_type,
            "created_at": created_at_iso,
            "card_count": len(new_index),
            "adds": adds,
            "updates": updates,
            "deletes": deletes,
            "chunks": [
                {"seq": item["seq"], "md5": item["md5"], "sha256": item["sha256"], "size": item["size"]}
                for item in chunks
            ],
            "min_supported_version": self.settings.APP_MIN_SUPPORTED_VERSION,
            "prefix": self.settings.OFFLINE_VERSION_PREFIX or "",
        }
        signature = sign_manifest(manifest, self.settings.OFFLINE_SIGN_KEY)

        # 全量索引（供下一版本 diff；流式写盘，内存中仅 id→hash 映射）
        with gzip.open(self.index_path(version), "wt", encoding="utf-8") as handle:
            for card_id in sorted(new_index.keys()):
                handle.write(canonical_json({"id": card_id, "hash": new_index[card_id]}) + "\n")

        self.manifest_path(version).write_text(
            canonical_json({**manifest, "signature": signature}), encoding="utf-8"
        )

        for item in chunks:
            db.add(
                OfflinePackageChunk(
                    version_id=row.id,
                    seq=item["seq"],
                    md5=item["md5"],
                    sha256=item["sha256"],
                    size_bytes=item["size"],
                    file_path=str(self.chunk_path(version, item["seq"])),
                )
            )

        row.base_version = base_row.version if base_row is not None else None
        row.card_count = len(new_index)
        row.adds = adds
        row.updates = updates
        row.deletes = len(deletes)
        row.size_bytes = total_size
        row.chunk_count = len(chunks)
        row.manifest = manifest
        row.signature = signature
        row.storage_dir = str(storage_dir)
        await db.flush()
        self.invalidate_latest_cache()
        logger.info(
            "离线库构建完成 version=%s type=%s cards=%s adds=%s updates=%s deletes=%s chunks=%s size=%s",
            version,
            update_type,
            row.card_count,
            adds,
            updates,
            len(deletes),
            len(chunks),
            total_size,
        )
        return row

    async def _iter_published_cards(
        self, db: AsyncSession, *, max_cards: int, batch_size: int = 1000
    ) -> AsyncIterator[FaultCard]:
        """按 id 键集分页遍历已发布 fault_cards（避免一次性全量载入内存）。"""
        last_id = 0
        processed = 0
        while True:
            rows = (
                await db.execute(
                    select(FaultCard)
                    .where(FaultCard.review_status == "published", FaultCard.id > last_id)
                    .order_by(FaultCard.id)
                    .limit(batch_size)
                )
            ).scalars().all()
            if not rows:
                return
            for card in rows:
                yield card
                processed += 1
                if processed >= max_cards:
                    raise OfflineBuildError(
                        f"已发布故障卡数量超过单次构建上限 OFFLINE_MAX_REBUILD_CARDS={max_cards}"
                    )
            last_id = rows[-1].id

    def _load_index(self, version: str) -> dict[str, str]:
        path = self.index_path(version)
        if not path.exists():
            return {}
        index: dict[str, str] = {}
        try:
            with gzip.open(path, "rt", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    item = json.loads(line)
                    index[str(item.get("id"))] = str(item.get("hash") or "")
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取离线库索引失败 %s：%s", path, exc)
            return {}
        return index

    # ------------------------------------------------------------------ 发布/归档
    async def publish(self, db: AsyncSession, version_id: int) -> OfflineLibraryVersion:
        row = await db.get(OfflineLibraryVersion, version_id)
        if row is None:
            raise OfflineBuildError(f"版本不存在：{version_id}")
        if row.status == "archived":
            raise OfflineBuildError("已归档版本不能直接发布，请重新构建")
        # 旧的已发布版本归档（客户端只提示最新版本）
        previous = (
            await db.execute(
                select(OfflineLibraryVersion).where(
                    OfflineLibraryVersion.status == "published",
                    OfflineLibraryVersion.id != row.id,
                )
            )
        ).scalars().all()
        for item in previous:
            item.status = "archived"
        row.status = "published"
        row.published_at = utcnow()
        await db.flush()
        self.invalidate_latest_cache()
        logger.info("离线库发布 version=%s archived_previous=%s", row.version, len(previous))
        return row

    async def archive(self, db: AsyncSession, version_id: int) -> OfflineLibraryVersion:
        row = await db.get(OfflineLibraryVersion, version_id)
        if row is None:
            raise OfflineBuildError(f"版本不存在：{version_id}")
        row.status = "archived"
        await db.flush()
        self.invalidate_latest_cache()
        return row

    # ------------------------------------------------------------------ App 侧数据
    @staticmethod
    def manifest_payload(row: OfflineLibraryVersion, *, for_admin: bool = False) -> dict[str, Any]:
        """返回带签名的 manifest（chunks 附加 size_bytes 便于前端展示）。"""
        manifest = dict(row.manifest or {})
        manifest["signature"] = row.signature or ""
        chunks = []
        for item in manifest.get("chunks") or []:
            chunk = dict(item)
            if for_admin:
                chunk.setdefault("size_bytes", chunk.get("size", 0))
            chunks.append(chunk)
        manifest["chunks"] = chunks
        if for_admin:
            manifest.setdefault("version", row.version)
            manifest.setdefault("created_at", to_local_iso(ensure_utc(row.created_at)))
        return manifest

    def manifest_fingerprint(self, row: OfflineLibraryVersion) -> tuple[str, str]:
        """manifest 指纹（md5, sha256），用于 latest 响应与客户端快速校验。"""
        canonical = canonical_json(row.manifest or {}).encode("utf-8")
        return hashlib.md5(canonical).hexdigest(), hashlib.sha256(canonical).hexdigest()  # noqa: S324

    async def latest_response(self, db: AsyncSession, current_version: str = "") -> dict[str, Any]:
        """App GET /offline/latest 响应体。"""
        row = await self.latest(db)
        if row is None:
            return {
                "ok": True,
                "latest": None,
                "update_available": False,
                "update_type": "full",
                "min_supported_version": self.settings.APP_MIN_SUPPORTED_VERSION,
            }
        md5, sha256 = self.manifest_fingerprint(row)
        update_available = (current_version or "") != row.version
        base_version = row.base_version or ""
        if not update_available:
            update_type = "none"
        elif base_version and base_version == (current_version or ""):
            update_type = "delta"
        elif not base_version:
            update_type = "full"
        else:
            update_type = "delta"
        return {
            "ok": True,
            "latest": {
                "version": row.version,
                "base_version": row.base_version,
                "md5": md5,
                "sha256": sha256,
                "size": int(row.size_bytes or 0),
                "chunk_count": int(row.chunk_count or 0),
                "signature": row.signature or "",
                "published_at": to_local_iso(ensure_utc(row.published_at), self.tz),
            },
            "update_available": update_available,
            "update_type": update_type,
            "min_supported_version": self.settings.APP_MIN_SUPPORTED_VERSION,
        }

    async def manifest_for_app(self, db: AsyncSession, version: str) -> dict[str, Any] | None:
        row = await self.get_version(db, version)
        if row is None or row.status == "draft":
            return None
        return self.manifest_payload(row)

    async def chunk_count(self, db: AsyncSession, version: str) -> int:
        row = await self.get_version(db, version)
        return int(row.chunk_count or 0) if row is not None else 0

    async def get_chunk(
        self, db: AsyncSession, version: str, seq: int
    ) -> tuple[OfflineLibraryVersion, OfflinePackageChunk] | None:
        row = await self.get_version(db, version)
        if row is None or row.status == "draft":
            return None
        chunk = (
            await db.execute(
                select(OfflinePackageChunk).where(
                    OfflinePackageChunk.version_id == row.id,
                    OfflinePackageChunk.seq == int(seq),
                )
            )
        ).scalar_one_or_none()
        if chunk is None:
            return None
        path = Path(chunk.file_path)
        if not path.exists():
            path = self.chunk_path(row.version, chunk.seq)
        if not path.exists():
            return None
        return row, chunk

    async def report_client(
        self,
        db: AsyncSession,
        *,
        device_id: str,
        app_version: str = "",
        offline_version: str = "",
        platform: str = "",
        error: str = "",
        client_ip: str = "",
    ) -> ClientVersion:
        """App 上报离线库版本（device_versions upsert，写 client_versions）。"""
        now = utcnow()
        row = await db.get(ClientVersion, device_id)
        if row is None:
            row = ClientVersion(
                device_id=device_id,
                app_version=app_version or "",
                offline_version=offline_version or "",
                platform=platform or "",
                first_seen=now,
                last_seen=now,
                report_count=1,
                last_ip=client_ip or "",
                last_error=error or "",
            )
            db.add(row)
        else:
            row.app_version = app_version or row.app_version or ""
            row.offline_version = offline_version or row.offline_version or ""
            row.platform = platform or row.platform or ""
            row.last_seen = now
            row.report_count = int(row.report_count or 0) + 1
            row.last_ip = client_ip or row.last_ip or ""
            row.last_error = error or ""
        await db.flush()
        return row

    async def clients(
        self,
        db: AsyncSession,
        *,
        offline_version: str | None = None,
        app_version: str | None = None,
        online_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ClientVersion], int]:
        stmt = select(ClientVersion)
        count_stmt = select(func.count()).select_from(ClientVersion)
        if offline_version:
            stmt = stmt.where(ClientVersion.offline_version == offline_version)
            count_stmt = count_stmt.where(ClientVersion.offline_version == offline_version)
        if app_version:
            stmt = stmt.where(ClientVersion.app_version == app_version)
            count_stmt = count_stmt.where(ClientVersion.app_version == app_version)
        if online_only:
            cutoff = utcnow().replace(microsecond=0)
            from datetime import timedelta

            cutoff = cutoff - timedelta(minutes=self.settings.ONLINE_CLIENT_WINDOW_MINUTES)
            stmt = stmt.where(ClientVersion.last_seen >= cutoff)
            count_stmt = count_stmt.where(ClientVersion.last_seen >= cutoff)
        total = int((await db.execute(count_stmt)).scalar_one() or 0)
        stmt = (
            stmt.order_by(ClientVersion.last_seen.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = (await db.execute(stmt)).scalars().all()
        return list(rows), total

    async def stats(self, db: AsyncSession) -> dict[str, Any]:
        """离线库统计：在线客户端数、App 版本分布、离线库版本分布。"""
        from datetime import timedelta

        cutoff = utcnow() - timedelta(minutes=self.settings.ONLINE_CLIENT_WINDOW_MINUTES)
        total_devices = int(
            (await db.execute(select(func.count()).select_from(ClientVersion))).scalar_one() or 0
        )
        online_clients = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(ClientVersion)
                    .where(ClientVersion.last_seen >= cutoff)
                )
            ).scalar_one()
            or 0
        )
        app_rows = (
            await db.execute(
                select(ClientVersion.app_version, func.count())
                .group_by(ClientVersion.app_version)
                .order_by(func.count().desc())
                .limit(20)
            )
        ).all()
        offline_rows = (
            await db.execute(
                select(ClientVersion.offline_version, func.count())
                .group_by(ClientVersion.offline_version)
                .order_by(func.count().desc())
                .limit(20)
            )
        ).all()
        return {
            "ok": True,
            "online_clients": online_clients,
            "total_devices": total_devices,
            "window_minutes": self.settings.ONLINE_CLIENT_WINDOW_MINUTES,
            "app_versions": [
                {"version": str(version or ""), "count": int(count)} for version, count in app_rows
            ],
            "offline_versions": [
                {"version": str(version or ""), "count": int(count)}
                for version, count in offline_rows
            ],
        }

    async def app_update_info(
        self,
        db: AsyncSession,
        *,
        current_version: str = "",
        app_version: str = "",
    ) -> dict[str, Any]:
        """搜索响应 offline 字段。"""
        row = await self.latest(db)
        latest_version = row.version if row is not None else ""
        update_available = bool(latest_version and latest_version != (current_version or ""))
        update_required = is_version_older_than(app_version, self.settings.APP_MIN_SUPPORTED_VERSION)
        return {
            "current_version": current_version or "",
            "latest_version": latest_version,
            "update_available": update_available,
            "update_required": update_required,
        }

    # ------------------------------------------------------------------ 数据校验辅助
    def verify_manifest(self, manifest: dict[str, Any]) -> bool:
        """校验 manifest HMAC 签名（测试/运维校验用）。"""
        return verify_manifest_signature(manifest, self.settings.OFFLINE_SIGN_KEY)


def build_manifest_signature(manifest: dict[str, Any], sign_key: str) -> str:
    """独立签名函数（脚本/测试复用）。"""
    return sign_manifest(manifest, sign_key)


def file_hmac(path: Path, sign_key: str) -> str:
    """文件级 HMAC（运维校验用，新增）。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return hmac_sha256_hex(sign_key, digest.hexdigest())


def version_sort_key(version: str) -> tuple[int, ...]:
    return version_tuple(version)


def count_distribution(rows: list[Any]) -> list[dict[str, int]]:
    """通用分布统计（测试/报表辅助）。"""
    counter = Counter(str(item or "") for item in rows)
    return [{"version": key, "count": value} for key, value in counter.most_common(20)]


def ensure_storage_dir(path: str) -> str:
    """创建并返回存储目录（部署初始化脚本复用）。"""
    os.makedirs(path, exist_ok=True)
    return path
