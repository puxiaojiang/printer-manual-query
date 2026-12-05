"""数据库模型（按 docs/03 设计，一期新表；旧 SQLite 不迁移、不改动）。

可移植性说明（docs/03 / 任务要求）：
- JSON 列使用 SQLAlchemy JSON（SQLite/PG 通用），不声明 JSONB。
- pgvector/tsvector 列只存在于 deploy/postgres/init/001_schema.sql，ORM 不声明。
- 时间统一 UTC（aware），SQLite 读回为 naive，展示层用 core.utils 归一。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.utils import new_public_id, utcnow
from app.db.base import Base, BigIntPK


def _now() -> datetime:
    return utcnow()


class FaultCard(Base):
    """正式故障库：AI 审核通过 / 人工录入 / ETL 导入。"""

    __tablename__ = "fault_cards"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(String(36), unique=True, default=new_public_id)
    brand: Mapped[str] = mapped_column(String(100), default="", index=True)
    model: Mapped[str] = mapped_column(String(100), default="", index=True)
    code: Mapped[str] = mapped_column(String(100), default="")
    code_key: Mapped[str] = mapped_column(String(100), default="", index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    fault_summary: Mapped[str] = mapped_column(Text, default="")
    causes: Mapped[list] = mapped_column(JSON, default=list)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    parts: Mapped[list] = mapped_column(JSON, default=list)
    safety_notes: Mapped[list] = mapped_column(JSON, default=list)
    source: Mapped[str] = mapped_column(String(30), default="manual")
    review_status: Mapped[str] = mapped_column(String(20), default="published", index=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    ai_record_id: Mapped[int | None] = mapped_column(
        BigIntPK, ForeignKey("ai_fallback_records.id", ondelete="SET NULL"), nullable=True
    )
    legacy_manual_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    legacy_page_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    search_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    created_by: Mapped[str] = mapped_column(String(100), default="")
    updated_by: Mapped[str] = mapped_column(String(100), default="")

    __table_args__ = (
        Index("idx_fault_brand_model", "brand", "model"),
        Index("idx_fault_code_key", "code_key"),
        Index("idx_fault_status", "review_status"),
        Index("idx_fault_updated", "updated_at"),
    )


class AIFallbackRecord(Base):
    """AI 兜底原始记录 + 审核状态机。"""

    __tablename__ = "ai_fallback_records"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    public_id: Mapped[str] = mapped_column(String(36), unique=True, default=new_public_id)
    request_query: Mapped[str] = mapped_column(Text, default="")
    normalized_query: Mapped[str] = mapped_column(String(300), default="", index=True)
    brand: Mapped[str] = mapped_column(String(100), default="")
    model: Mapped[str] = mapped_column(String(100), default="")
    code: Mapped[str] = mapped_column(String(100), default="")
    model_name: Mapped[str] = mapped_column(String(100), default="")
    provider: Mapped[str] = mapped_column(String(100), default="")
    raw_response: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    validation_warnings: Mapped[list] = mapped_column(JSON, default=list)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    review_note: Mapped[str] = mapped_column(Text, default="")
    reviewed_by: Mapped[str] = mapped_column(String(100), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fault_card_id: Mapped[int | None] = mapped_column(BigIntPK, nullable=True)
    source: Mapped[str] = mapped_column(String(30), default="ai")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    __table_args__ = (
        Index("idx_ai_records_status", "status", "created_at"),
        Index("idx_ai_records_brand", "brand", "model", "code"),
    )


class SearchLog(Base):
    """全量搜索埋点（监控、导出、日志清理重点）。"""

    __tablename__ = "search_logs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    device_id: Mapped[str] = mapped_column(String(128), default="")
    username: Mapped[str] = mapped_column(String(100), default="")
    query: Mapped[str] = mapped_column(Text, default="")
    normalized_query: Mapped[str] = mapped_column(String(300), default="")
    brand: Mapped[str] = mapped_column(String(100), default="")
    model: Mapped[str] = mapped_column(String(100), default="")
    code: Mapped[str] = mapped_column(String(100), default="")
    source: Mapped[str] = mapped_column(String(30), default="", index=True)
    source_detail: Mapped[str] = mapped_column(String(30), default="")
    success: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    cached: Mapped[bool] = mapped_column(Boolean, default=False)
    throttled: Mapped[bool] = mapped_column(Boolean, default=False)
    throttle_reason: Mapped[str] = mapped_column(String(50), default="")
    ai_attempted: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_error: Mapped[str] = mapped_column(Text, default="")
    app_version: Mapped[str] = mapped_column(String(50), default="")
    offline_version: Mapped[str] = mapped_column(String(50), default="")
    platform: Mapped[str] = mapped_column(String(30), default="")
    client_ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    __table_args__ = (
        Index("idx_logs_source", "source", "created_at"),
        Index("idx_logs_success", "success", "created_at"),
        Index("idx_logs_app", "app_version", "offline_version"),
        Index("idx_logs_device", "device_id", "created_at"),
    )


class OfflineLibraryVersion(Base):
    """离线库版本（草稿 / 发布 / 归档）。"""

    __tablename__ = "offline_library_versions"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(50), unique=True)
    base_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    card_count: Mapped[int] = mapped_column(Integer, default=0)
    adds: Mapped[int] = mapped_column(Integer, default=0)
    updates: Mapped[int] = mapped_column(Integer, default=0)
    deletes: Mapped[int] = mapped_column(Integer, default=0)
    size_bytes: Mapped[int] = mapped_column(BigIntPK, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    manifest: Mapped[dict] = mapped_column(JSON, default=dict)
    signature: Mapped[str] = mapped_column(Text, default="")
    storage_dir: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("idx_offline_versions_status", "status", "created_at"),)


class OfflinePackageChunk(Base):
    """离线包分块元数据。"""

    __tablename__ = "offline_package_chunks"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    version_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("offline_library_versions.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer, default=1)
    md5: Mapped[str] = mapped_column(String(32), default="")
    sha256: Mapped[str] = mapped_column(String(64), default="")
    size_bytes: Mapped[int] = mapped_column(BigIntPK, default=0)
    file_path: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (UniqueConstraint("version_id", "seq", name="uq_offline_chunk_seq"),)


class ClientVersion(Base):
    """客户端版本/心跳（设备维度 upsert）。"""

    __tablename__ = "client_versions"

    device_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    username: Mapped[str] = mapped_column(String(100), default="")
    app_version: Mapped[str] = mapped_column(String(50), default="")
    offline_version: Mapped[str] = mapped_column(String(50), default="")
    platform: Mapped[str] = mapped_column(String(30), default="")
    channel: Mapped[str] = mapped_column(String(50), default="")
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    report_count: Mapped[int] = mapped_column(Integer, default=1)
    last_ip: Mapped[str] = mapped_column(String(64), default="")
    last_error: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (
        Index("idx_clients_offline", "offline_version"),
        Index("idx_clients_app", "app_version"),
    )


class AdminUser(Base):
    """后台管理员账号（PBKDF2-SHA256 200,000 次迭代）。"""

    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(100), unique=True)
    display_name: Mapped[str] = mapped_column(String(100), default="")
    password_hash: Mapped[str] = mapped_column(Text, default="")
    salt: Mapped[str] = mapped_column(String(64), default="")
    iterations: Mapped[int] = mapped_column(Integer, default=200000)
    role: Mapped[str] = mapped_column(String(20), default="admin")
    status: Mapped[str] = mapped_column(String(20), default="active")
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SystemSetting(Base):
    """运行时配置（白名单键，30 秒缓存刷新）。"""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | str | int | float | None] = mapped_column(JSON, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AuditEvent(Base):
    """管理操作审计（审核/发布/清理/配置变更/导入）。"""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(100), default="")
    action: Mapped[str] = mapped_column(String(100), default="")
    target: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    client_ip: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class ImportJob(Base):
    """批量导入任务（手册 PDF / 故障卡 / 配件）。"""

    __tablename__ = "import_jobs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    job_type: Mapped[str] = mapped_column(String(30), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    filename: Mapped[str] = mapped_column(Text, default="")
    total: Mapped[int] = mapped_column(Integer, default=0)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    accepted: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PartsAsset(Base):
    """配件资料元数据（文件落卷）。"""

    __tablename__ = "parts_assets"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    brand: Mapped[str] = mapped_column(String(100), default="")
    model: Mapped[str] = mapped_column(String(100), default="")
    part_no: Mapped[str] = mapped_column(String(100), default="")
    name: Mapped[str] = mapped_column(String(200), default="")
    file_path: Mapped[str] = mapped_column(Text, default="")
    file_md5: Mapped[str] = mapped_column(String(32), default="")
    file_size: Mapped[int] = mapped_column(BigIntPK, default=0)
    uploaded_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SchemaMigration(Base):
    """迁移版本记录。"""

    __tablename__ = "schema_migrations"

    version: Mapped[str] = mapped_column(String(50), primary_key=True)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
