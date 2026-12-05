"""鉴权相关入参/出参（docs/02 第 2、4 节）。"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator

from app.core.utils import normalize_text

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class DeviceInfo(BaseModel):
    """设备信息（注册/登录/搜索均携带）。"""

    device_id: str = Field(default="", max_length=128)
    app_version: str = Field(default="", max_length=50)
    offline_version: str = Field(default="", max_length=50)
    platform: str = Field(default="", max_length=30)

    @field_validator("device_id", "app_version", "offline_version", "platform")
    @classmethod
    def _clean(cls, value: str) -> str:
        text = normalize_text(value or "")
        if _CONTROL_CHARS.search(text):
            raise ValueError("包含非法控制字符")
        return text


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    device: DeviceInfo | None = None


class AdminLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class DeviceRegisterRequest(DeviceInfo):
    device_id: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    ok: bool = True
    token: str
    token_type: str = "Bearer"
    expires_in: int
    user: dict


class UserInfo(BaseModel):
    username: str = ""
    display_name: str = ""
    role: str = ""
