"""App 离线库接口（docs/02 第 5 节）：latest / manifest / chunk(Range) / report / full。

新增：离线接口鉴权（OFFLINE_AUTH_MODE=public|dual|token）+ chunk 条件请求 304。
- dual：Bearer 设备 Token 或 X-App-Key 二选一（兼容过渡期）；
- token：只认设备 Token；
- public：保持旧行为（仅建议本地测试）。
"""

from __future__ import annotations

import asyncio
import base64
import hmac
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import client_ip, get_db
from app.core.errors import AuthRequiredError, NotFoundError
from app.core.security import TokenError, decode_token
from app.schemas.offline import OfflineReportRequest

router = APIRouter(prefix="/offline", tags=["v2-offline"])


def _bearer_claims(request: Request) -> dict | None:
    settings = request.app.state.settings
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not token:
        return None
    try:
        return decode_token(token, settings.AUTH_SECRET, required_scope="app")
    except TokenError:
        return None


async def offline_access(request: Request) -> None:
    """离线接口鉴权依赖（新增）：按 OFFLINE_AUTH_MODE 放行。"""
    settings = request.app.state.settings
    mode = str(settings.OFFLINE_AUTH_MODE or "dual").strip().lower()
    if mode == "public":
        return
    if _bearer_claims(request) is not None:
        return
    if mode == "dual":
        app_key = request.headers.get("X-App-Key", "")
        if app_key and hmac.compare_digest(app_key, str(settings.APP_API_KEY or "")):
            return
    raise AuthRequiredError("离线库下载需要 App 鉴权（Bearer Token 或 X-App-Key）")


@router.get("/latest")
async def offline_latest(
    request: Request,
    current_version: str = Query("", max_length=50),
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(offline_access),
) -> dict:
    return await request.app.state.offline.latest_response(db, current_version)


@router.get("/manifest/{version}")
async def offline_manifest(
    version: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(offline_access),
) -> dict:
    manifest = await request.app.state.offline.manifest_for_app(db, version)
    if manifest is None:
        raise NotFoundError("离线库版本不存在")
    return {"ok": True, "manifest": manifest}


@router.get("/chunk/{version}/{seq}")
async def offline_chunk(
    version: str,
    seq: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(offline_access),
) -> Response:
    found = await request.app.state.offline.get_chunk(db, version, seq)
    if found is None:
        raise NotFoundError("离线包分块不存在")
    _row, chunk = found
    path = Path(chunk.file_path)
    etag = f'"{chunk.md5}"'
    common_headers = {
        "ETag": etag,
        "Cache-Control": "public, max-age=31536000, immutable",
    }
    # 条件请求命中：未变化直接 304，省一次文件读取与传输。
    if request.headers.get("If-None-Match", "").strip() == etag:
        return Response(status_code=304, headers=common_headers)
    data = await asyncio.to_thread(path.read_bytes)
    total = len(data)
    headers = {
        "Content-MD5": base64.b64encode(bytes.fromhex(chunk.md5)).decode("ascii"),
        "Accept-Ranges": "bytes",
        "X-Chunk-SHA256": chunk.sha256,
        **common_headers,
    }
    range_header = request.headers.get("Range", "")
    if range_header.startswith("bytes="):
        spec = range_header[6:].split(",", 1)[0].strip()
        try:
            start_text, _, end_text = spec.partition("-")
            start = int(start_text) if start_text else 0
            end = int(end_text) if end_text else total - 1
        except ValueError:
            start, end = 0, total - 1
        start = max(0, min(start, max(0, total - 1)))
        end = max(start, min(end, total - 1))
        sliced = data[start : end + 1]
        headers.update(
            {
                "Content-Range": f"bytes {start}-{end}/{total}",
                "Content-Length": str(len(sliced)),
            }
        )
        return Response(
            content=sliced, status_code=206, media_type="application/gzip", headers=headers
        )
    headers["Content-Length"] = str(total)
    return Response(content=data, status_code=200, media_type="application/gzip", headers=headers)


@router.post("/report")
async def offline_report(
    body: OfflineReportRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(offline_access),
) -> dict:
    client = await request.app.state.offline.report_client(
        db,
        device_id=body.device_id,
        app_version=body.app_version,
        offline_version=body.offline_version,
        platform=body.platform,
        error=body.error,
        client_ip=client_ip(request),
    )
    await db.commit()
    return {
        "ok": True,
        "device_id": client.device_id,
        "offline_version": client.offline_version,
        "server_time": str(client.last_seen),
    }


@router.get("/full/{version}")
async def offline_full(
    version: str,
    request: Request,
    _auth: None = Depends(offline_access),
) -> Response:
    """整库 SQLite 包（可选，默认关闭）。"""
    settings = request.app.state.settings
    if not settings.OFFLINE_FULL_ENABLED:
        raise NotFoundError("整库包下载未启用")
    path = request.app.state.offline.full_package_path(version)
    if not path.exists():
        raise NotFoundError("整库包不存在")
    data = await asyncio.to_thread(path.read_bytes)
    return Response(
        content=data,
        media_type="application/gzip",
        headers={
            "Content-Disposition": f'attachment; filename="{version}.sqlite.gz"',
            "Content-Length": str(len(data)),
        },
    )
