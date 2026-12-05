#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""旧接口契约校验（兼容性回归防线）。

用真实旧接口返回样本 contracts/legacy_search_payload.json 过一遍 v2 兼容适配器，
断言：
  1. 旧 JSON 的每一个字段在新响应中仍存在；
  2. 旧字段的值一个都没改（严格相等）；
  3. results[] 逐条一致；
  4. 新增字段类型/取值符合 docs/02。

用法（项目根目录）:
    python scripts/verify_contract.py
    python scripts/verify_contract.py --verbose
"""
from __future__ import annotations

import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

REQUIRED_NEW_FIELDS = {
    "source": str,
    "source_detail": str,
    "cached": bool,
    "cache_ttl_seconds": int,
    "request_id": str,
    "warnings": list,
    "offline": dict,
    "fault_card": (dict, type(None)),
}

FAULT_CARD_KEYS = {
    "id", "brand", "model", "code", "code_key", "title", "fault_summary",
    "causes", "steps", "parts", "safety_notes", "source", "review_status",
    "confidence", "manual_id", "page_no", "image_url", "updated_at",
}


def load_fixture(name: str) -> dict:
    path = ROOT / "contracts" / name
    if not path.exists():
        raise SystemExit(f"缺少契约样本: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def check_legacy_passthrough(fixture: dict, verbose: bool = False) -> list[str]:
    errors: list[str] = []
    try:
        from app.services.compat_adapter import adapt_legacy_search
    except Exception as exc:  # pragma: no cover - 环境未装依赖时给出明确提示
        raise SystemExit(f"无法导入后端兼容适配器（先安装 backend/requirements.txt）: {exc!r}")

    original = deepcopy(fixture)
    v2 = adapt_legacy_search(fixture, request_id="contract-test")

    for key, value in original.items():
        if key not in v2:
            errors.append(f"旧字段丢失: {key}")
            continue
        if v2[key] != value:
            errors.append(f"旧字段被修改: {key} (old={value!r} new={v2[key]!r})")
        elif verbose:
            print(f"  [OK] 旧字段保持不变: {key}")

    for key, expected_type in REQUIRED_NEW_FIELDS.items():
        if key not in v2:
            errors.append(f"缺少新增字段: {key}")
            continue
        if not isinstance(v2[key], expected_type):
            errors.append(f"新增字段类型错误: {key}={type(v2[key]).__name__}，期望 {expected_type}")
        elif verbose:
            print(f"  [OK] 新增字段: {key}")

    card = v2.get("fault_card")
    if isinstance(card, dict):
        missing = FAULT_CARD_KEYS - set(card.keys())
        if missing:
            errors.append(f"fault_card 缺字段: {sorted(missing)}")
        if card.get("source") not in ("legacy_page", "manual", "ai_reviewed", "ai_fallback", "none"):
            errors.append(f"fault_card.source 非法: {card.get('source')!r}")
        for key in ("steps", "parts", "causes", "safety_notes"):
            if not isinstance(card.get(key), list):
                errors.append(f"fault_card.{key} 必须是数组")
    elif card is not None:
        errors.append("fault_card 必须是 dict 或 None")

    if original.get("results") != v2.get("results"):
        errors.append("results[] 被修改")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    total_errors = 0
    for fixture_name in ("legacy_search_payload.json", "legacy_disassembly_payload.json"):
        path = ROOT / "contracts" / fixture_name
        if not path.exists():
            print(f"[SKIP] 无样本 {fixture_name}")
            continue
        fixture = load_fixture(fixture_name)
        print(f"\n[契约] {fixture_name}（旧字段 {len(fixture)} 个，query={fixture.get('query')!r}）")
        errors = check_legacy_passthrough(fixture, args.verbose)
        if errors:
            total_errors += len(errors)
            for err in errors:
                print(f"  [FAIL] {err}")
        else:
            print("  [PASS] 旧字段零丢失、零修改；新增字段齐全；results 一致")

    if total_errors:
        print(f"\n契约校验失败：{total_errors} 个问题")
        return 1
    print("\n契约校验通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
