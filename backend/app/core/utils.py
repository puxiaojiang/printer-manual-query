"""通用工具：时间、文本归一化、哈希、实体解析。

说明：
- 数据库统一存储 UTC 时间（SQLite 读回为 naive，使用 ensure_utc 归一）。
- 查询文本统一 NFKC + 去控制字符 + 折叠空白（docs/02 参数校验要求）。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable

# 请求上下文中的 request_id（日志中间件写入，日志格式同步输出）
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WHITESPACE = re.compile(r"\s+")
_CJK = re.compile(r"[\u4e00-\u9fff]+")


# --------------------------------------------------------------------------- 时间
def utcnow() -> datetime:
    """当前 UTC 时间（aware）。写入数据库统一使用该函数。"""
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime | None) -> datetime | None:
    """把 SQLite 读回的 naive datetime 视为 UTC，统一转为 aware。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def to_local_iso(value: datetime | None, tz_name: str = "Asia/Shanghai") -> str | None:
    """按配置时区输出 ISO8601（例如 2026-12-02T13:10:00+08:00）。"""
    from zoneinfo import ZoneInfo

    if value is None:
        return None
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # pragma: no cover
        tz = timezone(timedelta(hours=8))
    return ensure_utc(value).astimezone(tz).isoformat(timespec="seconds")


def local_day_start_utc(now: datetime | None = None, tz_name: str = "Asia/Shanghai") -> datetime:
    """本地时区当日 00:00 对应的 UTC 时间。"""
    from zoneinfo import ZoneInfo

    now = ensure_utc(now or utcnow())
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # pragma: no cover
        tz = timezone(timedelta(hours=8))
    local_now = now.astimezone(tz)
    start_local = datetime.combine(local_now.date(), time.min, tzinfo=tz)
    return start_local.astimezone(timezone.utc)


def parse_datetime(value: str | None, tz_name: str = "Asia/Shanghai") -> datetime | None:
    """解析 from/to 参数：支持 date 与 ISO datetime；date 按本地时区解释。"""
    if not value:
        return None
    from zoneinfo import ZoneInfo

    raw = value.strip()
    if not raw:
        return None
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # pragma: no cover
        tz = timezone(timedelta(hours=8))
    try:
        if len(raw) == 10:
            parsed = date.fromisoformat(raw)
            return datetime.combine(parsed, time.min, tzinfo=tz).astimezone(timezone.utc)
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def version_tuple(version: str | None) -> tuple[int, ...]:
    """把 '2.0.0' 解析为 (2, 0, 0)，非法返回 ()。"""
    if not version:
        return ()
    parts = re.findall(r"\d+", version)
    return tuple(int(part) for part in parts[:4])


def compare_versions(left: str | None, right: str | None) -> int:
    """比较版本：left>right → 1，相等 → 0，小于 → -1。"""
    a, b = version_tuple(left), version_tuple(right)
    if not a or not b:
        return 0
    for x, y in zip(a, b):
        if x != y:
            return 1 if x > y else -1
    if len(a) == len(b):
        return 0
    return 1 if len(a) > len(b) else -1


def is_version_older_than(version: str | None, minimum: str | None) -> bool:
    """version 是否低于 minimum（无法解析时返回 False）。"""
    if not version or not minimum:
        return False
    return compare_versions(version, minimum) < 0


# --------------------------------------------------------------------------- 文本
def normalize_text(value: str) -> str:
    """NFKC 归一 + 去控制字符 + 折叠空白。"""
    text = unicodedata.normalize("NFKC", value or "")
    text = _CONTROL_CHARS.sub("", text)
    return _WHITESPACE.sub(" ", text).strip()


def normalize_query_key(value: str) -> str:
    """缓存键用查询归一：NFKC + 小写 + 空白折叠。"""
    return normalize_text(value).casefold()


def normalize_code(value: str) -> str:
    """代码归一：E-030 = E030 = E 030 → E030（docs/03 code_key 规则）。"""
    text = normalize_text(value).upper()
    return re.sub(r"[^0-9A-Z\u4e00-\u9fff]", "", text)


def like_escape(value: str) -> str:
    """LIKE/ILIKE 通配符转义（配合 escape='\\\\' 使用）。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def sha256_hex(value: str | bytes) -> str:
    data = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(data).hexdigest()


def md5_hex(value: bytes) -> str:
    return hashlib.md5(value).hexdigest()


def new_request_id() -> str:
    return f"req_{uuid.uuid4().hex[:20]}"


def new_public_id() -> str:
    return str(uuid.uuid4())


def truncate(value: str, limit: int) -> str:
    text = (value or "").strip()
    return text if len(text) <= limit else text[:limit]


def clean_snippet(value: str, limit: int = 800) -> str:
    """清洗旧页 snippet：去页码噪声、压缩空白、截断。"""
    text = normalize_text(value or "")
    text = re.sub(r"(?i)\bmachine translated by google\b", " ", text)
    text = re.sub(r"\b第\s*\d+\s*页\b", " ", text)
    text = re.sub(r"\s*\d{1,4}\s*$", "", text)
    text = _WHITESPACE.sub(" ", text).strip()
    return truncate(text, limit)


def first_not_empty(values: Iterable[Any]) -> Any:
    for value in values:
        if value:
            return value
    return None


# --------------------------------------------------------------------------- 查询实体解析（新增）
# 品牌别名表：用于从查询中提取品牌，AI 校验时作为「允许出现的品牌」集合。
BRAND_ALIASES: list[tuple[str, tuple[str, ...]]] = [
    ("惠普", ("惠普", "hp", "h p")),
    ("佳能", ("佳能", "canon")),
    ("爱普生", ("爱普生", "epson")),
    ("兄弟", ("兄弟", "brother")),
    ("施乐", ("施乐", "xerox", "富士施乐")),
    ("理光", ("理光", "ricoh")),
    ("京瓷", ("京瓷", "kyocera")),
    ("柯尼卡美能达", ("柯尼卡美能达", "柯美", "konica", "minolta")),
    ("三星", ("三星", "samsung")),
    ("松下", ("松下", "panasonic")),
    ("夏普", ("夏普", "sharp")),
    ("东芝", ("东芝", "toshiba")),
    ("联想", ("联想", "lenovo")),
    ("得力", ("得力", "deli")),
    ("奔图", ("奔图", "pantum")),
    ("利盟", ("利盟", "lexmark")),
    ("震旦", ("震旦", "aurora")),
    ("方正", ("方正", "founder")),
    ("富士", ("富士", "fuji")),
    ("oki", ("oki",)),
    ("汉光", ("汉光",)),
    ("沧田", ("沧田",)),
    ("映美", ("映美", "jolimark")),
    ("得实", ("得实", "dascom")),
    ("实达", ("实达", "start")),
]

MODEL_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,4}[- ]?\d{2,5}[A-Za-z0-9]*(?:[-/][A-Za-z0-9]+)*)")
CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z]{1,2}[- ]?\d{2,4}|\d{2,4})(?![A-Za-z0-9])",
)

INTENT_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"(代码|错误码|故障码|报错|报)\s*[A-Za-z]?[- ]?\d", re.I), "code", "故障代码"),
    (re.compile(r"定影|加热|热凝|fuser|fixing", re.I), "fuser", "定影 / 加热"),
    (re.compile(r"拆装|拆卸|拆下|安装|组装|更换|卸下|removal|disassembly", re.I), "disassembly", "拆装步骤"),
    (re.compile(r"卡纸|进纸|搓纸", re.I), "paper", "进纸 / 卡纸"),
    (re.compile(r"粉盒|硒鼓|碳粉|toner", re.I), "toner", "耗材 / 成像"),
    (re.compile(r"扫描|scanner|adf", re.I), "scanner", "扫描组件"),
    (re.compile(r"打印|不能打印|打印空白", re.I), "print", "打印故障"),
]

DISASSEMBLY_WORDS = ("拆装", "拆卸", "拆下", "安装", "组装", "更换", "卸下")


def _find_brand(text: str) -> tuple[str, str]:
    """返回 (品牌标准名, 命中的原始别名小写)；未命中返回 ('','')。"""
    lowered = text.casefold()
    for canonical, aliases in BRAND_ALIASES:
        for alias in aliases:
            if alias.casefold() in lowered:
                return canonical, alias.casefold()
    return "", ""


def extract_entities(query: str) -> dict[str, Any]:
    """从原始查询提取品牌/机型/代码/关键词/意图（不依赖旧引擎）。"""
    text = normalize_text(query)
    brand, brand_alias = _find_brand(text)

    models: list[str] = []
    model_spans: list[tuple[int, int]] = []
    for match in MODEL_RE.finditer(text):
        span = match.span(1)
        # 纯数字（无字母前缀）不算机型，避免把故障代码当机型
        if not re.search(r"[A-Za-z]", match.group(1)):
            continue
        model = normalize_text(match.group(1)).upper().replace(" ", "")
        if model not in models:
            models.append(model)
        model_spans.append(span)

    codes: list[str] = []
    for match in CODE_RE.finditer(text):
        start, end = match.span(1)
        if any(start >= s and end <= e for s, e in model_spans):
            continue
        code = normalize_text(match.group(1)).upper()
        # 纯数字 2~4 位视为故障代码；排除年份类 4 位（1900-2100）
        if code.isdigit():
            if len(code) == 4 and 1900 <= int(code) <= 2100:
                continue
        if code and code not in codes:
            codes.append(code)

    keywords: list[str] = []
    for token in _CJK.findall(text):
        if len(token) >= 2 and token not in keywords:
            keywords.append(token)
    if brand:
        keywords.append(brand)

    disassembly_query = any(word in text for word in DISASSEMBLY_WORDS)
    if disassembly_query:
        for word in ("拆装", "拆卸", "安装", "步骤"):
            if word in text and word not in keywords:
                keywords.append(word)

    intent, intent_label = "keyword", "关键词"
    for pattern, name, label in INTENT_RULES:
        if pattern.search(text):
            intent, intent_label = name, label
            break
    if not codes and not disassembly_query and models and intent == "keyword":
        intent, intent_label = "model", "机型"

    direction = ""
    if disassembly_query:
        has_remove = any(word in text for word in ("拆", "卸"))
        has_install = any(word in text for word in ("装", "更换", "安装"))
        direction = "both" if has_remove and has_install else ("remove" if has_remove else "install")

    code_list_query = bool(re.search(r"(代码表|代码列表|所有代码|全部代码|代码大全)", text))

    return {
        "brand": brand,
        "brand_alias": brand_alias,
        "models": models,
        "codes": codes,
        "keywords": keywords[:12],
        "intent": intent,
        "intent_label": intent_label,
        "disassembly_query": disassembly_query,
        "disassembly_direction": direction,
        "code_list_query": code_list_query,
        "normalized": text,
    }


def allowed_entity_tokens(query: str, entities: dict[str, Any] | None = None) -> set[str]:
    """AI 输出校验用：查询中允许出现的品牌/机型/代码 token（小写）。"""
    entities = entities or extract_entities(query)
    tokens: set[str] = set()
    lowered = normalize_text(query).casefold()
    tokens.add(lowered)
    if entities.get("brand"):
        tokens.add(str(entities["brand"]).casefold())
    if entities.get("brand_alias"):
        tokens.add(str(entities["brand_alias"]).casefold())
    for model in entities.get("models", []):
        tokens.add(str(model).casefold())
    for code in entities.get("codes", []):
        tokens.add(str(code).casefold())
    return {token for token in tokens if token}
