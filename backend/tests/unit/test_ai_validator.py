"""单元测试：AI 输出强校验 / 幻觉过滤 / 禁止内容。"""

from __future__ import annotations

import json

from app.services.ai.validator import parse_model_json, validate_ai_output
from app.services.compat_adapter import analysis_dict
from tests.helpers import DEFAULT_AI_PAYLOAD, HALLUCINATION_PAYLOAD

QUERY = "惠普 M706 报 59"
ANALYSIS = analysis_dict(QUERY)


def _validate(payload: dict, *, query: str = QUERY, analysis: dict | None = None):
    return validate_ai_output(
        json.dumps(payload, ensure_ascii=False),
        query=query,
        analysis=analysis or ANALYSIS,
    )


def test_valid_payload_passes_and_normalizes():
    result = _validate(DEFAULT_AI_PAYLOAD)
    assert result.ok is True
    assert result.error == ""
    payload = result.payload
    assert payload["title"] == "59 定影器故障"
    assert len(payload["steps"]) == 3
    assert payload["parts"][0]["name"] == "定影组件"
    assert payload["confidence"] == 0.62
    assert payload["brand"] == "惠普"
    assert payload["code"] == "59"


def test_fenced_json_is_accepted():
    fenced = "```json\n" + json.dumps(DEFAULT_AI_PAYLOAD, ensure_ascii=False) + "\n```"
    result = validate_ai_output(fenced, query=QUERY, analysis=ANALYSIS)
    assert result.ok is True


def test_invalid_json_rejected():
    result = validate_ai_output("这不是 JSON", query=QUERY, analysis=ANALYSIS)
    assert result.ok is False
    assert "JSON" in result.error
    assert parse_model_json("{bad json}") is None


def test_hallucinated_brand_rejected():
    result = _validate(HALLUCINATION_PAYLOAD)
    assert result.ok is False
    assert "品牌" in result.error
    assert any("幻觉" in warning for warning in result.warnings)


def test_hallucinated_code_not_in_query_rejected():
    payload = dict(DEFAULT_AI_PAYLOAD, code="E999")
    result = _validate(payload)
    assert result.ok is False
    assert "代码" in result.error


def test_too_many_steps_rejected():
    payload = dict(DEFAULT_AI_PAYLOAD)
    payload["steps"] = [f"第 {index} 步" for index in range(1, 14)]
    result = _validate(payload)
    assert result.ok is False
    assert "12" in result.error


def test_empty_steps_rejected():
    payload = dict(DEFAULT_AI_PAYLOAD, steps=[])
    result = _validate(payload)
    assert result.ok is False
    assert "步骤" in result.error


def test_bad_parts_format_rejected():
    payload = dict(DEFAULT_AI_PAYLOAD, parts=[{"part_no": "X1"}])
    result = _validate(payload)
    assert result.ok is False
    assert "parts" in result.error

    payload["parts"] = [{"name": "定影组件", "part_no": "", "note": "", "unknown": 1}]
    accepted = _validate(payload)
    assert accepted.ok is True
    assert "unknown" not in accepted.payload["parts"][0]
    assert accepted.warnings


def test_forbidden_manual_list_or_link_rejected():
    payload = dict(DEFAULT_AI_PAYLOAD, fault_summary="请参考维修手册第 12 页，或访问 http://example.com 下载")
    result = _validate(payload)
    assert result.ok is False
    assert "禁止内容" in result.error or "链接" in result.error

    payload2 = dict(DEFAULT_AI_PAYLOAD, steps=["查看手册列表", "重启"])
    result2 = _validate(payload2)
    assert result2.ok is False


def test_confidence_clamped():
    payload = dict(DEFAULT_AI_PAYLOAD, confidence=1.8)
    result = _validate(payload)
    assert result.ok is True
    assert result.payload["confidence"] == 1.0
    assert result.warnings
