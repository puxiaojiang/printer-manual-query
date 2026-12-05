"""安全：PBKDF2 密码、HMAC 签名 Token / Cookie、离线包 manifest 签名。

约定：
- 管理员 Cookie 与 App 设备 Token 都使用 AUTH_SECRET 做 HMAC-SHA256 签名（无状态）。
- Token 载荷含 scope/exp/iat，校验时强制校验 scope 与过期时间。
- 离线包 manifest 使用 OFFLINE_SIGN_KEY 对 canonical JSON 签名（docs/02 第 5 节）。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

PBKDF2_ALGORITHM = "sha256"
DEFAULT_ITERATIONS = 200000


class TokenError(Exception):
    """Token 校验失败。"""

    def __init__(self, message: str = "登录已失效，请重新登录", code: str = "auth_required") -> None:
        self.message = message
        self.code = code
        super().__init__(message)


# --------------------------------------------------------------------------- PBKDF2
def hash_password(
    password: str,
    *,
    salt: str | None = None,
    iterations: int = DEFAULT_ITERATIONS,
) -> tuple[str, str, int]:
    """生成密码哈希，返回 (base64_hash, salt_hex, iterations)。"""
    salt_bytes = secrets.token_bytes(16) if not salt else bytes.fromhex(salt)
    digest = hashlib.pbkdf2_hmac(PBKDF2_ALGORITHM, password.encode("utf-8"), salt_bytes, iterations)
    return base64.b64encode(digest).decode("ascii"), salt_bytes.hex(), iterations


def verify_password(
    password: str,
    password_hash: str,
    salt: str,
    iterations: int = DEFAULT_ITERATIONS,
) -> bool:
    """常量时间校验密码。"""
    try:
        salt_bytes = bytes.fromhex(salt)
        digest = hashlib.pbkdf2_hmac(
            PBKDF2_ALGORITHM, password.encode("utf-8"), salt_bytes, int(iterations or DEFAULT_ITERATIONS)
        )
        expected = base64.b64decode(password_hash.encode("ascii"))
        return hmac.compare_digest(digest, expected)
    except Exception:
        return False


# --------------------------------------------------------------------------- HMAC Token
def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def sign_payload(payload: dict[str, Any], secret: str) -> str:
    """签名任意 JSON 载荷，输出 '<b64(payload)>.<hex_sig>'。"""
    body = _b64encode(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signature = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def create_token(payload: dict[str, Any], secret: str, ttl_seconds: int) -> str:
    """创建带过期时间的 Token。"""
    now = int(time.time())
    claims = dict(payload)
    claims.setdefault("iat", now)
    claims["exp"] = now + max(1, int(ttl_seconds))
    return sign_payload(claims, secret)


def decode_token(token: str, secret: str, *, required_scope: str | None = None) -> dict[str, Any]:
    """校验签名/过期/scope，返回 claims；失败抛 TokenError。"""
    if not token or "." not in token:
        raise TokenError()
    body, _, signature = token.rpartition(".")
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise TokenError()
    try:
        payload = json.loads(_b64decode(body).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise TokenError() from exc
    if not isinstance(payload, dict):
        raise TokenError()
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp < time.time():
        raise TokenError("登录已过期，请重新登录")
    if required_scope and payload.get("scope") != required_scope:
        raise TokenError("权限不足", code="forbidden")
    return payload


# --------------------------------------------------------------------------- 业务 Token 构造
def create_admin_session_token(
    *,
    username: str,
    role: str,
    display_name: str,
    secret: str,
    ttl_seconds: int,
    token_version: int = 0,
) -> str:
    return create_token(
        {
            "sub": username,
            "scope": "admin",
            "role": role,
            "display_name": display_name,
            "ver": int(token_version or 0),
        },
        secret,
        ttl_seconds,
    )


def create_app_token(
    *,
    username: str,
    display_name: str,
    device_id: str,
    secret: str,
    ttl_seconds: int,
    platform: str = "",
    app_version: str = "",
) -> str:
    return create_token(
        {
            "sub": device_id or username,
            "scope": "app",
            "username": username,
            "display_name": display_name,
            "role": "user" if username else "device",
            "device_id": device_id,
            "platform": platform,
            "app_version": app_version,
        },
        secret,
        ttl_seconds,
    )


# --------------------------------------------------------------------------- manifest 签名
def canonical_json(value: Any) -> str:
    """离线包/缓存用 canonical JSON（排序、紧凑、UTF-8 保留中文）。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def hmac_sha256_hex(secret: str, message: str | bytes) -> str:
    data = message.encode("utf-8") if isinstance(message, str) else message
    return hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()


def sign_manifest(manifest: dict[str, Any], secret: str) -> str:
    """对 manifest（不含 signature）做 HMAC 签名。"""
    unsigned = {key: value for key, value in manifest.items() if key != "signature"}
    return hmac_sha256_hex(secret, canonical_json(unsigned))


def verify_manifest_signature(manifest: dict[str, Any], secret: str) -> bool:
    """校验 manifest 签名（测试与客户端同算法）。"""
    signature = str(manifest.get("signature") or "")
    if not signature:
        return False
    return hmac.compare_digest(sign_manifest(manifest, secret), signature)
