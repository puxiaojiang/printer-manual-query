"""手册批量导入任务（调用旧工具命令，异步执行；未配置命令则保留 pending 等人工执行）。"""

from __future__ import annotations

import asyncio
import shlex
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.core.utils import utcnow
from app.db.models import ImportJob
from app.services.serializers import import_job_dict

logger = get_logger("imports")


class ImportService:
    """手册 PDF 导入任务（一期调用旧工具，不重写 PDF 入库）。"""

    def __init__(
        self,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory

    # ------------------------------------------------------------------ 保存文件
    def _save_file(self, filename: str, content: bytes) -> Path:
        directory = Path(self.settings.ADMIN_IMPORT_DIR).expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)
        safe_name = Path(filename or "upload.bin").name
        target = directory / f"{uuid.uuid4().hex[:8]}_{safe_name}"
        target.write_bytes(content)
        return target

    # ------------------------------------------------------------------ 创建任务
    async def create_manual_job(
        self,
        db: AsyncSession,
        files: list[tuple[str, bytes]],
        *,
        actor: str,
    ) -> tuple[ImportJob, list[Path]]:
        if not files:
            raise ValueError("未上传文件")
        saved: list[Path] = []
        names: list[str] = []
        total_bytes = 0
        for filename, content in files:
            if not content:
                continue
            path = self._save_file(filename, content)
            saved.append(path)
            names.append(path.name)
            total_bytes += len(content)
        job = ImportJob(
            job_type="manuals",
            status="pending",
            filename=",".join(names)[:1000],
            total=len(saved),
            processed=0,
            accepted=0,
            rejected=0,
            errors=(
                []
                if self.settings.LEGACY_IMPORT_CMD
                else [{"message": "未配置 LEGACY_IMPORT_CMD，任务等待人工执行旧导入工具"}]
            ),
            created_by=actor,
        )
        db.add(job)
        await db.commit()
        logger.info("创建手册导入任务 id=%s files=%s bytes=%s", job.id, len(saved), total_bytes)
        return job, saved

    # ------------------------------------------------------------------ 异步执行
    async def run_manual_job(self, job_id: int, file_paths: list[str]) -> None:
        """后台执行旧导入命令（LEGACY_IMPORT_CMD + 文件路径）。"""
        if not self.settings.LEGACY_IMPORT_CMD or self.session_factory is None:
            return
        async with self.session_factory() as db:
            job = await db.get(ImportJob, job_id)
            if job is None:
                return
            job.status = "running"
            await db.commit()
            errors: list[dict[str, Any]] = []
            try:
                command = shlex.split(self.settings.LEGACY_IMPORT_CMD) + file_paths
                process = await asyncio.create_subprocess_exec(
                    *command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=3600)
                output_tail = (stdout or b"")[-2000:].decode("utf-8", errors="replace")
                error_tail = (stderr or b"")[-2000:].decode("utf-8", errors="replace")
                if process.returncode == 0:
                    job.status = "done"
                    job.processed = job.total
                    job.accepted = job.total
                    job.errors = [{"output": output_tail}] if output_tail else []
                else:
                    job.status = "failed"
                    errors.append({"returncode": process.returncode, "stderr": error_tail})
                    job.errors = errors
            except Exception as exc:  # noqa: BLE001
                logger.exception("手册导入任务执行失败 id=%s", job_id)
                job.status = "failed"
                job.errors = [{"message": str(exc)[:500]}]
            job.finished_at = utcnow()
            await db.commit()

    # ------------------------------------------------------------------ 查询
    async def list_jobs(
        self,
        db: AsyncSession,
        *,
        job_type: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        stmt = select(ImportJob)
        count_stmt = select(func.count()).select_from(ImportJob)
        if job_type:
            stmt = stmt.where(ImportJob.job_type == job_type)
            count_stmt = count_stmt.where(ImportJob.job_type == job_type)
        total = int((await db.execute(count_stmt)).scalar_one() or 0)
        rows = (
            await db.execute(
                stmt.order_by(ImportJob.id.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
        return {
            "ok": True,
            "items": [import_job_dict(item, self.settings.TZ) for item in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def get_job(self, db: AsyncSession, job_id: int) -> dict[str, Any]:
        job = await db.get(ImportJob, int(job_id))
        if job is None:
            raise NotFoundError("导入任务不存在")
        return {"ok": True, "job": import_job_dict(job, self.settings.TZ)}
