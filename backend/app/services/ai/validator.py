"""AI 输出强校验 / 幻觉过滤（docs/02、需求 4）。

规则：
- 只接受严格 JSON（允许 ```json 代码块包裹，剥离后解析）。
- 必填 fault_summary，steps 1-12 条，parts 格式固定，confidence 0-1。
- 品牌/机型/代码必须能在用户查询中找到（不得脱离请求），否则整体判为无效。
- 禁止输出手册名称/列表、下载链接、页码、匹配条数等内容。
- 返回归一化 payload（未知字段丢弃），非法输出返回 ok=False + error + warnings。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.core.utils import normalize_text

MAX_STEPS = 12
MIN_STEPS = 1
MAX_CAUSES = 8
MAX_PARTS = 10
MAX_SAFETY = 8
MAX_TITLE = 300
MAX_SUMMARY = 800
MAX_STEP_LEN = 400

FORBIDDEN_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"https?://", re.I), "下载链接"),
    (re.compile(r"www\.", re.I), "下载链接"),
    (re.compile(r"\.pdf\b", re.I), "手册文件"),
    (re.compile(r"\.zip\b", re.I), "手册文件"),
    (re.compile(r"下载\s*链接|点击下载|百度网盘|网盘", re.I), "下载链接"),
    (re.compile(r"第\s*\d+\s*[-~至]?\s*\d*\s*页"), "页码"),
    (re.compile(r"手册(名称|列表|目录|下载)"), "手册列表"),
    (re.compile(r"共\s*\d+\s*[条页本个]"), "匹配条数"),
    (re.compile(r"匹配\s*\d+\s*条|找到\s*\d+\s*条"), "匹配条数"),
]

_JSON_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

PART_ALLOWED_KEYS = ("name", "part_no", "note", "qty")


@dataclass
class ValidationResult:
    """校验结果。"""

    ok: bool
    payload: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    error: str = ""


def _clean_text(value: Any, limit: int = 400) -> str:
    if value is None:
        return ""
    text = normalize_text(str(value))
    text = _CONTROL.sub("", text)
    return text[:limit]


def strip_code_fences(text: str) -> str:
    """剥离 ```json ... ``` 包裹。"""
    stripped = text.strip()
    stripped = _JSON_FENCE.sub("", stripped).strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`").strip()
        if stripped.lower().startswith("json"):
            stripped = stripped[4:].strip()
    return stripped


def parse_model_json(text: str) -> dict[str, Any] | None:
    """解析模型输出 JSON；失败返回 None。"""
    if not text:
        return None
    candidate = strip_code_fences(text)
    try:
        data = json.loads(candidate)
    except Exception:  # noqa: BLE001
        # 宽松兜底：截取第一个 { 到最后一个 }
        start, end = candidate.find("{"), candidate.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            data = json.loads(candidate[start : end + 1])
        except Exception:  # noqa: BLE001
            return None
    return data if isinstance(data, dict) else None


def _normalized_query(text: str) -> str:
    return normalize_text(text).casefold()


def _grounded(value: str, query: str, extra_tokens: list[str]) -> bool:
    """AI 输出的实体是否能在用户请求中找到（不得脱离请求）。"""
    token = normalize_text(value).casefold()
    if not token:
        return True
    if token in _normalized_query(query):
        return True
    for allowed in extra_tokens:
        allowed_norm = normalize_text(str(allowed)).casefold()
        if not allowed_norm:
            continue
        if token == allowed_norm or token in allowed_norm or allowed_norm in token:
            return True
    return False


def _find_forbidden(field_name: str, text: str) -> str | None:
    for pattern, label in FORBIDDEN_PATTERNS:
        if pattern.search(text):
            return f"{field_name} 包含禁止内容（{label}）"
    return None


def _clean_str_list(
    raw: Any,
    *,
    field_name: str,
    limit: int,
    warnings: list[str],
    max_len: int = MAX_STEP_LEN,
) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        warnings.append(f"{field_name} 不是数组，已忽略")
        return []
    items: list[str] = []
    for item in raw:
        if isinstance(item, (dict, list)):
            warnings.append(f"{field_name} 含非文本元素，已忽略")
            continue
        text = _clean_text(item, max_len)
        if not text:
            continue
        if any(text == existing for existing in items):
            continue
        items.append(text)
        if len(items) >= limit:
            break
    return items


def validate_ai_output(
    raw_text: str,
    *,
    query: str,
    analysis: dict[str, Any] | None = None,
    max_steps: int = MAX_STEPS,
) -> ValidationResult:
    """校验并归一化 AI JSON 输出。"""
    analysis = analysis or {}
    warnings: list[str] = []

    if not isinstance(raw_text, str) or not raw_text.strip():
        return ValidationResult(False, error="AI 输出为空")

    data = parse_model_json(raw_text)
    if data is None:
        return ValidationResult(False, error="AI 输出不是合法 JSON")

    # ---------------- 品牌/机型/代码：不得脱离请求（强校验）
    extra_tokens: list[str] = []
    if analysis.get("brand"):
        extra_tokens.append(str(analysis["brand"]))
    for key in ("models", "codes"):
        for item in analysis.get(key) or []:
            extra_tokens.append(str(item))
    brand = _clean_text(data.get("brand"), 100)
    model = _clean_text(data.get("model"), 100)
    code = _clean_text(data.get("code"), 100)
    hallucinated: list[str] = []
    if brand and not _grounded(brand, query, extra_tokens):
        hallucinated.append(f"品牌={brand}")
    if model and not _grounded(model, query, extra_tokens):
        hallucinated.append(f"机型={model}")
    if code and not _grounded(code, query, extra_tokens):
        hallucinated.append(f"代码={code}")
    if hallucinated:
        warnings.append("AI 输出包含查询之外的实体，已判定为幻觉：" + "，".join(hallucinated))
        return ValidationResult(
            False,
            warnings=warnings,
            error="AI 输出包含查询之外的品牌/机型/代码（" + "，".join(hallucinated) + "）",
        )

    # ---------------- 正文
    title = _clean_text(data.get("title"), MAX_TITLE)
    summary = _clean_text(data.get("fault_summary"), MAX_SUMMARY)
    if not summary:
        return ValidationResult(False, warnings=warnings, error="AI 输出缺少 fault_summary")

    causes = _clean_str_list(
        data.get("causes"), field_name="causes", limit=MAX_CAUSES, warnings=warnings, max_len=200
    )
    steps = _clean_str_list(
        data.get("steps"), field_name="steps", limit=max_steps + 1, warnings=warnings
    )
    safety_notes = _clean_str_list(
        data.get("safety_notes"),
        field_name="safety_notes",
        limit=MAX_SAFETY,
        warnings=warnings,
        max_len=200,
    )
    if not steps:
        return ValidationResult(False, warnings=warnings, error="AI 输出缺少排查步骤")
    if len(steps) > max_steps:
        return ValidationResult(
            False,
            warnings=warnings,
            error=f"AI 排查步骤为 {len(steps)} 条，超过 {max_steps} 条上限",
        )

    # ---------------- 配件格式
    parts_raw = data.get("parts")
    parts: list[dict[str, Any]] = []
    if parts_raw is not None:
        if not isinstance(parts_raw, list):
            return ValidationResult(False, warnings=warnings, error="AI parts 不是数组")
        for index, item in enumerate(parts_raw):
            if not isinstance(item, dict):
                return ValidationResult(False, warnings=warnings, error=f"AI parts[{index}] 不是对象")
            name = _clean_text(item.get("name"), 100)
            if not name:
                return ValidationResult(False, warnings=warnings, error=f"AI parts[{index}] 缺少 name")
            part = {
                "name": name,
                "part_no": _clean_text(item.get("part_no"), 100),
                "note": _clean_text(item.get("note"), 200),
            }
            qty = item.get("qty")
            if isinstance(qty, int) and 0 <= qty <= 9999:
                part["qty"] = qty
            unknown = [key for key in item if key not in PART_ALLOWED_KEYS]
            if unknown:
                warnings.append(f"parts[{index}] 已忽略未知字段：{','.join(str(k) for k in unknown)}")
            parts.append(part)
            if len(parts) >= MAX_PARTS:
                break

    # ---------------- 置信度
    confidence_raw = data.get("confidence")
    confidence: float | None = None
    if confidence_raw is not None:
        try:
            confidence = float(confidence_raw)
        except (TypeError, ValueError):
            warnings.append("confidence 非数值，已忽略")
            confidence = None
        else:
            if confidence > 1.0:
                warnings.append("confidence 超过 1，已截断")
                confidence = 1.0
            elif confidence < 0.0:
                warnings.append("confidence 低于 0，已截断")
                confidence = 0.0

    # ---------------- 禁止内容（手册列表/链接/匹配条数）
    scan_fields: list[tuple[str, str]] = [
        ("title", title),
        ("fault_summary", summary),
    ]
    scan_fields += [(f"steps[{i}]", item) for i, item in enumerate(steps)]
    scan_fields += [(f"causes[{i}]", item) for i, item in enumerate(causes)]
    scan_fields += [(f"safety_notes[{i}]", item) for i, item in enumerate(safety_notes)]
    scan_fields += [(f"parts[{i}].name", item["name"]) for i, item in enumerate(parts)]
    scan_fields += [(f"parts[{i}].note", item["note"]) for i, item in enumerate(parts) if item["note"]]
    for field_name, text in scan_fields:
        if not text:
            continue
        hit = _find_forbidden(field_name, text)
        if hit:
            warnings.append(hit)
            return ValidationResult(False, warnings=warnings, error=f"AI 输出包含禁止内容：{hit}")

    payload: dict[str, Any] = {
        "title": title or summary[:60],
        "fault_summary": summary,
        "causes": causes,
        "steps": steps,
        "parts": parts,
        "safety_notes": safety_notes,
        "confidence": confidence,
    }
    if brand:
        payload["brand"] = brand
    if model:
        payload["model"] = model
    if code:
        payload["code"] = code

    return ValidationResult(True, payload=payload, warnings=warnings)
