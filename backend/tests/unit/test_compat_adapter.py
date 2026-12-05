"""单元测试：兼容适配器契约（contracts/legacy_search_payload.json 一个字段不少且值不变）。"""

from __future__ import annotations

import json

from app.services.compat_adapter import (
    adapt_legacy_search,
    analysis_dict,
    build_fault_card_from_legacy,
    empty_legacy_payload,
    legacy_has_content,
    placeholder_fault_card,
)
from tests.helpers import CONTRACT_PATH


def load_contract() -> dict:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def test_legacy_passthrough_keeps_all_old_fields_and_values():
    legacy = load_contract()
    adapted = adapt_legacy_search(legacy, request_id="req_contract_1")

    # 旧字段：一个不少、值不变（适配器只追加）
    for key, value in legacy.items():
        assert key in adapted, f"缺少旧字段 {key}"
        assert adapted[key] == value, f"旧字段 {key} 值被修改"

    # 新增字段
    assert adapted["source"] == "database"
    assert adapted["source_detail"] == "legacy"
    assert adapted["cached"] is False
    assert adapted["cache_ttl_seconds"] == 0
    assert adapted["request_id"] == "req_contract_1"
    assert adapted["warnings"] == []
    assert set(adapted["offline"]) == {
        "current_version",
        "latest_version",
        "update_available",
        "update_required",
    }

    # fault_card：从 results[0] 提取（docs/02 第 9 节算法）
    card = adapted["fault_card"]
    first = legacy["results"][0]
    assert card["manual_id"] == first["manual_id"]
    assert card["page_no"] == first["page_no"]
    assert card["image_url"] == first["image_url"]
    assert len(card["steps"]) == len(first["steps_zh"][:12])
    assert card["steps"][0].startswith("断开一个连接器")
    assert card["steps"][-1].startswith("从导轨上松开线束")
    assert card["fault_summary"].startswith("定影器")
    assert "卸下定影器" in card["fault_summary"] or card["title"]
    assert card["source"] == "legacy_page"
    assert card["review_status"] == "approved"
    assert card["brand"] == "惠普"
    assert card["model"] == "M1136"


def test_empty_template_covers_every_contract_field():
    legacy = load_contract()
    template = empty_legacy_payload("测试")
    assert set(legacy.keys()) <= set(template.keys())
    assert set(legacy["analysis"].keys()) <= set(template["analysis"].keys())
    assert set(legacy["web_fallback"].keys()) <= set(template["web_fallback"].keys())
    assert set(legacy["stats"].keys()) <= set(template["stats"].keys())
    assert set(legacy["ai"].keys()) <= set(template["ai"].keys())
    assert set(legacy["results"][0].keys()) <= {
        "manual_id",
        "page_no",
        "title",
        "page_title",
        "category",
        "category_label",
        "_step_hit",
        "_code_strong",
        "step_heading",
        "step_part",
        "step_count",
        "step_quality",
        "brand",
        "model",
        "pages",
        "score",
        "reasons",
        "snippet",
        "merged_from",
        "image_url",
        "process_title",
        "steps",
        "steps_zh",
        "steps_zh_provider",
        "process_pages",
        "process_page_count",
    }


def test_empty_legacy_payload_has_no_fault_card():
    empty = empty_legacy_payload("惠普 M706 报 59")
    assert build_fault_card_from_legacy(empty) is None
    assert legacy_has_content(empty) is False
    assert legacy_has_content(load_contract()) is True

    placeholder = placeholder_fault_card()
    assert placeholder["source"] == "none"
    assert placeholder["review_status"] == "none"
    assert placeholder["title"] == "暂无相关资料"
    assert placeholder["steps"] == [] and placeholder["parts"] == [] and placeholder["causes"] == []


def test_analysis_dict_extracts_brand_model_code_and_disassembly():
    analysis = analysis_dict("惠普 M706 报 59")
    assert analysis["brand"] == "惠普"
    assert analysis["models"] == ["M706"]
    assert analysis["codes"] == ["59"]
    assert analysis["intent"] == "code"
    assert analysis["code_list_query"] is False

    disassembly = analysis_dict("m1136 定影拆装")
    assert disassembly["models"] == ["M1136"]
    assert disassembly["disassembly_query"] is True
    assert disassembly["disassembly_direction"] == "both"
    assert any("定影" in word for word in disassembly["keywords"])
