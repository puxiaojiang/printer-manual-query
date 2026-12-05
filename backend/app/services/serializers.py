"""ORM → 响应 dict 的序列化（统一时间格式与字段名）。

所有时间按配置时区输出 ISO8601（例如 2026-12-02T13:10:00+08:00）。
"""

from __future__ import annotations

from typing import Any

from app.core.utils import ensure_utc, to_local_iso
from app.db.models import (
    AdminUser,
    AIFallbackRecord,
    AuditEvent,
    ClientVersion,
    FaultCard,
    ImportJob,
    OfflineLibraryVersion,
    PartsAsset,
    SearchLog,
)

DEFAULT_TZ = "Asia/Shanghai"

# 数据库 source → 对外 fault_card.source 映射（docs/02 第 3 节）
_FAULT_SOURCE_MAP = {
    "ai_reviewed": "ai_reviewed",
    "ai_fallback": "ai_fallback",
    "legacy_import": "legacy_page",
    "legacy_page": "legacy_page",
    "manual": "manual",
    "import": "manual",
}


def _iso(value, tz: str = DEFAULT_TZ) -> str | None:
    return to_local_iso(ensure_utc(value), tz)


def _review_status(value: str) -> str:
    return "approved" if value == "published" else "none"


def fault_card_admin_dict(card: FaultCard, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    """管理端故障卡（数字 id + public_id 同时返回）。"""
    return {
        "id": card.id,
        "public_id": card.public_id,
        "brand": card.brand or "",
        "model": card.model or "",
        "code": card.code or "",
        "code_key": card.code_key or "",
        "title": card.title or "",
        "fault_summary": card.fault_summary or "",
        "causes": card.causes or [],
        "steps": card.steps or [],
        "parts": card.parts or [],
        "safety_notes": card.safety_notes or [],
        "source": card.source or "manual",
        "review_status": card.review_status or "published",
        "confidence": card.confidence,
        "ai_record_id": card.ai_record_id,
        "manual_id": card.legacy_manual_id,
        "page_no": card.legacy_page_no,
        "created_at": _iso(card.created_at, tz),
        "updated_at": _iso(card.updated_at, tz),
        "created_by": card.created_by or "",
        "updated_by": card.updated_by or "",
    }


def fault_card_search_dict(card: FaultCard, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    """搜索响应中的 fault_card（docs/02 第 3 节字段）。"""
    source = _FAULT_SOURCE_MAP.get(card.source or "", "manual")
    return {
        "id": card.public_id,
        "brand": card.brand or "",
        "model": card.model or "",
        "code": card.code or "",
        "code_key": card.code_key or "",
        "title": card.title or "",
        "fault_summary": card.fault_summary or "",
        "causes": card.causes or [],
        "steps": card.steps or [],
        "parts": card.parts or [],
        "safety_notes": card.safety_notes or [],
        "source": source,
        "review_status": _review_status(card.review_status or ""),
        "confidence": card.confidence,
        "manual_id": card.legacy_manual_id,
        "page_no": card.legacy_page_no,
        "image_url": None,
        "updated_at": _iso(card.updated_at, tz),
    }


def fault_card_offline_dict(card: FaultCard, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    """离线包分块 JSONL 中的 fault_card 对象（另加 deleted 字段）。"""
    payload = fault_card_search_dict(card, tz)
    payload["deleted"] = False
    return payload


def ai_record_brief(record: AIFallbackRecord, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    payload = record.payload or {}
    return {
        "id": record.id,
        "public_id": record.public_id,
        "request_query": record.request_query or "",
        "normalized_query": record.normalized_query or "",
        "brand": record.brand or "",
        "model": record.model or "",
        "code": record.code or "",
        "model_name": record.model_name or "",
        "latency_ms": record.latency_ms or 0,
        "status": record.status or "",
        "source": record.source or "",
        "created_at": _iso(record.created_at, tz),
        "payload": payload,
        "title": payload.get("title", ""),
        "fault_summary": payload.get("fault_summary", ""),
    }


def ai_record_detail(record: AIFallbackRecord, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    detail = ai_record_brief(record, tz)
    detail.update(
        {
            "provider": record.provider or "",
            "raw_response": record.raw_response,
            "validation_warnings": record.validation_warnings or [],
            "prompt_tokens": record.prompt_tokens or 0,
            "completion_tokens": record.completion_tokens or 0,
            "review_note": record.review_note or "",
            "reviewed_by": record.reviewed_by or "",
            "reviewed_at": _iso(record.reviewed_at, tz),
            "fault_card_id": record.fault_card_id,
            "error": record.error or "",
        }
    )
    return detail


def search_log_dict(log: SearchLog, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    return {
        "id": log.id,
        "request_id": log.request_id or "",
        "device_id": log.device_id or "",
        "username": log.username or "",
        "query": log.query or "",
        "normalized_query": log.normalized_query or "",
        "brand": log.brand or "",
        "model": log.model or "",
        "code": log.code or "",
        "source": log.source or "",
        "source_detail": log.source_detail or "",
        "success": bool(log.success),
        "elapsed_ms": log.elapsed_ms or 0,
        "cached": bool(log.cached),
        "throttled": bool(log.throttled),
        "throttle_reason": log.throttle_reason or "",
        "ai_attempted": bool(log.ai_attempted),
        "ai_ok": bool(log.ai_ok),
        "ai_error": log.ai_error or "",
        "app_version": log.app_version or "",
        "offline_version": log.offline_version or "",
        "platform": log.platform or "",
        "client_ip": log.client_ip or "",
        "user_agent": log.user_agent or "",
        "created_at": _iso(log.created_at, tz),
    }


def client_version_dict(client: ClientVersion, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    return {
        "device_id": client.device_id,
        "username": client.username or "",
        "app_version": client.app_version or "",
        "offline_version": client.offline_version or "",
        "platform": client.platform or "",
        "channel": client.channel or "",
        "first_seen": _iso(client.first_seen, tz),
        "last_seen": _iso(client.last_seen, tz),
        "report_count": client.report_count or 0,
        "last_ip": client.last_ip or "",
        "last_error": client.last_error or "",
    }


def offline_version_dict(version: OfflineLibraryVersion, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    return {
        "id": version.id,
        "version": version.version,
        "status": version.status,
        "base_version": version.base_version,
        "card_count": version.card_count or 0,
        "adds": version.adds or 0,
        "updates": version.updates or 0,
        "deletes": version.deletes or 0,
        "size_bytes": version.size_bytes or 0,
        "chunk_count": version.chunk_count or 0,
        "created_at": _iso(version.created_at, tz),
        "published_at": _iso(version.published_at, tz),
        "notes": version.notes or "",
    }


def audit_event_dict(event: AuditEvent, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    return {
        "id": event.id,
        "actor": event.actor or "",
        "action": event.action or "",
        "target": event.target or "",
        "detail": event.detail or {},
        "client_ip": event.client_ip or "",
        "created_at": _iso(event.created_at, tz),
    }


def import_job_dict(job: ImportJob, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    return {
        "id": job.id,
        "job_type": job.job_type or "",
        "status": job.status or "",
        "filename": job.filename or "",
        "total": job.total or 0,
        "processed": job.processed or 0,
        "accepted": job.accepted or 0,
        "rejected": job.rejected or 0,
        "errors": job.errors or [],
        "created_by": job.created_by or "",
        "created_at": _iso(job.created_at, tz),
        "finished_at": _iso(job.finished_at, tz),
    }


def parts_asset_dict(asset: PartsAsset, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    return {
        "id": asset.id,
        "brand": asset.brand or "",
        "model": asset.model or "",
        "part_no": asset.part_no or "",
        "name": asset.name or "",
        "file_path": asset.file_path or "",
        "file_md5": asset.file_md5 or "",
        "file_size": asset.file_size or 0,
        "uploaded_by": asset.uploaded_by or "",
        "created_at": _iso(asset.created_at, tz),
    }


def admin_user_dict(user: AdminUser, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    return {
        "username": user.username,
        "display_name": user.display_name or "",
        "role": user.role or "admin",
        "status": user.status or "active",
        "last_login_at": _iso(user.last_login_at, tz),
    }
