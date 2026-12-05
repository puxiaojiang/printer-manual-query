"""兼容适配器：旧 /api/search JSON → v2 JSON（只加不改），并生成 fault_card。

核心约束（docs/02 第 9 节）：
1. 旧 JSON 深拷贝，全部旧字段与值原样保留（唯一例外：适配层不修改旧值）。
2. 追加 source/source_detail/cached/cache_ttl_seconds/request_id/warnings/offline。
3. 有 results[0] → fault_summary 取 snippet 清洗值，steps 取 steps_zh 否则 steps；
   有 code_hint → title 取 code_hint.title，steps 取 code_hint.actions。
4. 旧结果为空 → fault_card 为 None，由编排层决定 AI 兜底或占位。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.core.utils import (
    clean_snippet,
    extract_entities,
    normalize_code,
    normalize_text,
    to_local_iso,
    truncate,
    utcnow,
)
from app.db.models import FaultCard
from app.services.serializers import fault_card_search_dict

DEFAULT_TZ = "Asia/Shanghai"


# --------------------------------------------------------------------------- 空旧响应模板
def empty_legacy_payload(query: str) -> dict[str, Any]:
    """合成一份完整的旧搜索响应（字段集合与 contracts/legacy_search_payload.json 对齐）。"""
    return {
        "ok": True,
        "query": query,
        "analysis": {
            "brand": "",
            "models": [],
            "codes": [],
            "code_fixes": [],
            "keywords": [],
            "sentence_cleaned": "",
            "sentence_stripped": False,
            "query_original": "",
            "dropped_words": [],
            "intent": "",
            "intent_label": "",
            "terms": [],
            "phrases": [],
            "code_format": None,
            "code_family_label": "",
            "code_scope": "",
            "code_exact_hit": False,
            "code_page_hits": 0,
            "hit_level": "",
            "page_hits": 0,
            "manual_hits": 0,
            "exact_manual_boost": False,
            "weak_only": False,
            "manual_matches": [],
            "web_verified": None,
            "prefix_assumed": "",
            "prefix_assumed_from": "",
            "result_capped_from": 0,
            "code_list_query": False,
            "disassembly_query": False,
            "disassembly_direction": "",
        },
        "summary": "",
        "missing_code": False,
        "common_code": False,
        "code_hint": None,
        "code_card": False,
        "code_scope": "",
        "model_scope": "",
        "code_family_label": "",
        "code_exact_hit": False,
        "code_page_hits": 0,
        "code_list_query": False,
        "probe_used": False,
        "disassembly_query": False,
        "disassembly_direction": "",
        "hit_level": "",
        "page_hits": 0,
        "manual_hits": 0,
        "exact_manual_boost": False,
        "weak_only": False,
        "brand_missing": False,
        "model_missing": False,
        "missing_card": None,
        "count": 0,
        "result_capped_from": 0,
        "elapsed_ms": 0,
        "stats": {"manual_count": 0, "page_count": 0},
        "strategy": [],
        "results": [],
        "web_fallback": {"checked": False, "reason": "", "results": [], "count": 0},
        "ai_fallback": False,
        "ai": {"attempted": False, "ok": True, "reason": ""},
        "ai_note": "",
        "_cached_at": 0.0,
    }


# --------------------------------------------------------------------------- 实体解析
def analysis_dict(query: str) -> dict[str, Any]:
    """根据查询生成旧格式 analysis（新链路 PG/AI 响应使用）。"""
    entities = extract_entities(query)
    return {
        "brand": entities["brand"],
        "models": list(entities["models"]),
        "codes": list(entities["codes"]),
        "code_fixes": [],
        "keywords": list(entities["keywords"]),
        "sentence_cleaned": "",
        "sentence_stripped": False,
        "query_original": "",
        "dropped_words": [],
        "intent": entities["intent"],
        "intent_label": entities["intent_label"],
        "terms": list(entities["keywords"][:6]),
        "phrases": list(entities["models"]) + ([entities["brand"]] if entities["brand"] else []),
        "code_format": None,
        "code_family_label": "",
        "code_scope": "",
        "code_exact_hit": False,
        "code_page_hits": 0,
        "hit_level": "",
        "page_hits": 0,
        "manual_hits": 0,
        "exact_manual_boost": False,
        "weak_only": False,
        "manual_matches": [],
        "web_verified": None,
        "prefix_assumed": "",
        "prefix_assumed_from": "",
        "result_capped_from": 0,
        "code_list_query": entities["code_list_query"],
        "disassembly_query": entities["disassembly_query"],
        "disassembly_direction": entities["disassembly_direction"],
    }


def apply_analysis(payload: dict[str, Any], query: str) -> dict[str, Any]:
    payload["analysis"] = analysis_dict(query)
    return payload


# --------------------------------------------------------------------------- 旧引擎适配
def legacy_has_content(legacy: dict[str, Any]) -> bool:
    """旧结果是否有可用内容（决定是否触发 AI 兜底）。"""
    if not isinstance(legacy, dict):
        return False
    if legacy.get("results"):
        return True
    if isinstance(legacy.get("code_hint"), dict) and legacy["code_hint"]:
        return True
    return False


def build_fault_card_from_legacy(legacy: dict[str, Any], tz: str = DEFAULT_TZ) -> dict[str, Any] | None:
    """旧 JSON → fault_card（docs/02 第 9.4 节算法）。无内容返回 None。"""
    if not isinstance(legacy, dict):
        return None
    analysis = legacy.get("analysis") if isinstance(legacy.get("analysis"), dict) else {}
    results = legacy.get("results") if isinstance(legacy.get("results"), list) else []
    first = results[0] if results and isinstance(results[0], dict) else None
    hint = legacy.get("code_hint") if isinstance(legacy.get("code_hint"), dict) else None

    if first is None and not hint:
        return None

    brand = str(analysis.get("brand") or "") or (str(first.get("brand") or "") if first else "")
    models = analysis.get("models") if isinstance(analysis.get("models"), list) else []
    model = str(models[0]) if models else (str(first.get("model") or "") if first else "")
    codes = analysis.get("codes") if isinstance(analysis.get("codes"), list) else []
    code = str(codes[0]) if codes else ""

    title = ""
    summary = ""
    steps: list[str] = []
    manual_id: int | None = None
    page_no: int | None = None
    image_url: str | None = None

    if hint:
        title = str(hint.get("title") or hint.get("name") or "")
        summary = str(hint.get("summary") or hint.get("description") or "")
        actions = hint.get("actions") or hint.get("steps") or []
        if isinstance(actions, list):
            steps = [str(item) for item in actions if item]
        if not code:
            code = str(hint.get("code") or "")

    if first:
        if not summary:
            summary = clean_snippet(str(first.get("snippet") or ""), 800)
        if not steps:
            raw_steps = first.get("steps_zh") or first.get("steps") or []
            if isinstance(raw_steps, list):
                steps = [str(item) for item in raw_steps if item]
        if not title:
            title = str(
                first.get("process_title")
                or first.get("page_title")
                or first.get("title")
                or ""
            )
        brand = brand or str(first.get("brand") or "")
        model = model or str(first.get("model") or "")
        manual_id = first.get("manual_id") if isinstance(first.get("manual_id"), int) else None
        page_no = first.get("page_no") if isinstance(first.get("page_no"), int) else None
        image_url = str(first.get("image_url") or "") or None

    steps = [truncate(normalize_text(item), 400) for item in steps if normalize_text(item)][:12]
    summary = truncate(summary, 800)
    if not title:
        title = truncate(summary, 60) or f"{brand} {model} {code}".strip() or "旧库检索结果"
    if not summary and steps:
        summary = truncate("；".join(steps[:3]), 800)

    public_id = f"legacy_{manual_id}_{page_no}" if manual_id is not None else None
    return {
        "id": public_id,
        "brand": normalize_text(brand),
        "model": normalize_text(model),
        "code": normalize_text(code),
        "code_key": normalize_code(code),
        "title": truncate(normalize_text(title), 120),
        "fault_summary": summary,
        "causes": [],
        "steps": steps,
        "parts": [],
        "safety_notes": [],
        "source": "legacy_page",
        "review_status": "approved",
        "confidence": None,
        "manual_id": manual_id,
        "page_no": page_no,
        "image_url": image_url,
        "updated_at": to_local_iso(utcnow(), tz),
    }


def adapt_legacy_search(
    legacy: dict[str, Any],
    *,
    request_id: str,
    offline: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    tz: str = DEFAULT_TZ,
) -> dict[str, Any]:
    """旧 JSON 原样透传 + 追加新字段 + fault_card（唯一改动是追加字段）。"""
    response = deepcopy(legacy)
    response["fault_card"] = build_fault_card_from_legacy(legacy, tz)
    return apply_new_fields(
        response,
        source="database",
        source_detail="legacy",
        request_id=request_id,
        offline=offline,
        warnings=warnings,
        cached=False,
        cache_ttl_seconds=0,
    )


# --------------------------------------------------------------------------- 新字段
def default_offline_info() -> dict[str, Any]:
    return {
        "current_version": "",
        "latest_version": "",
        "update_available": False,
        "update_required": False,
    }


def apply_new_fields(
    payload: dict[str, Any],
    *,
    source: str,
    source_detail: str,
    request_id: str,
    offline: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    cached: bool = False,
    cache_ttl_seconds: int = 0,
) -> dict[str, Any]:
    """统一追加 v2 新字段（旧字段不动）。"""
    payload["source"] = source
    payload["source_detail"] = source_detail
    payload["cached"] = cached
    payload["cache_ttl_seconds"] = int(cache_ttl_seconds)
    payload["request_id"] = request_id
    payload["warnings"] = list(warnings or [])
    payload["offline"] = offline or default_offline_info()
    return payload


# --------------------------------------------------------------------------- fault_card 构造
def placeholder_fault_card(tz: str = DEFAULT_TZ) -> dict[str, Any]:
    """「暂无相关资料」占位 fault_card（source=none）。"""
    return {
        "id": None,
        "brand": "",
        "model": "",
        "code": "",
        "code_key": "",
        "title": "暂无相关资料",
        "fault_summary": "暂无相关资料",
        "causes": [],
        "steps": [],
        "parts": [],
        "safety_notes": [],
        "source": "none",
        "review_status": "none",
        "confidence": None,
        "manual_id": None,
        "page_no": None,
        "image_url": None,
        "updated_at": to_local_iso(utcnow(), tz),
    }


def fault_card_from_ai_payload(
    payload: dict[str, Any],
    *,
    analysis: dict[str, Any] | None = None,
    record_id: int | None = None,
    tz: str = DEFAULT_TZ,
    source: str = "ai_fallback",
) -> dict[str, Any]:
    """AI 归一化 payload → 搜索响应 fault_card（review_status=pending）。"""
    analysis = analysis or {}
    models = analysis.get("models") if isinstance(analysis.get("models"), list) else []
    codes = analysis.get("codes") if isinstance(analysis.get("codes"), list) else []
    confidence = payload.get("confidence")
    return {
        "id": f"ai_{record_id}" if record_id is not None else None,
        "brand": normalize_text(str(payload.get("brand") or analysis.get("brand") or "")),
        "model": normalize_text(str(payload.get("model") or (models[0] if models else ""))),
        "code": normalize_text(str(payload.get("code") or (codes[0] if codes else ""))),
        "code_key": normalize_code(str(payload.get("code") or (codes[0] if codes else ""))),
        "title": truncate(normalize_text(str(payload.get("title") or "")), 120),
        "fault_summary": truncate(normalize_text(str(payload.get("fault_summary") or "")), 800),
        "causes": list(payload.get("causes") or []),
        "steps": list(payload.get("steps") or []),
        "parts": list(payload.get("parts") or []),
        "safety_notes": list(payload.get("safety_notes") or []),
        "source": source,
        "review_status": "pending",
        "confidence": float(confidence) if isinstance(confidence, (int, float)) else None,
        "manual_id": None,
        "page_no": None,
        "image_url": None,
        "updated_at": to_local_iso(utcnow(), tz),
    }


def fault_card_from_db(card: FaultCard, tz: str = DEFAULT_TZ) -> dict[str, Any]:
    """PG fault_cards → 搜索响应 fault_card。"""
    return fault_card_search_dict(card, tz)
