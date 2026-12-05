"""管理操作审计（与业务写操作同一事务调用）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent


async def add_audit(
    db: AsyncSession,
    *,
    actor: str,
    action: str,
    target: str = "",
    detail: dict[str, Any] | None = None,
    client_ip: str = "",
) -> AuditEvent:
    """新增审计事件（调用方负责 commit，保证与业务修改同事务）。"""
    event = AuditEvent(
        actor=actor or "",
        action=action,
        target=str(target or "")[:200],
        detail=detail or {},
        client_ip=client_ip or "",
    )
    db.add(event)
    return event
