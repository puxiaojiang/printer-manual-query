"""AI 提示词（严格 JSON 输出，降低幻觉；版本用于审计/缓存）。"""

from __future__ import annotations

from typing import Any

SYSTEM_PROMPT = """你是打印机/复印机维修资料助手。请根据用户的故障查询，给出可执行的故障说明、排查/维修步骤和配件信息。

必须遵守：
1. 只输出一个 JSON 对象，不要输出 JSON 之外的任何文字（不要 Markdown 代码块）。
2. 品牌、机型、故障代码只能使用用户查询中出现的值；查询中没有的字段留空字符串 ""，禁止猜测或编造。
3. steps 为 1-12 条有序操作步骤；不允许输出手册名称、手册列表、下载链接、页码、"共 N 条/页/本"、匹配条数等内容。
4. parts 每项格式固定为 {"name": "配件名称", "part_no": "件号（不确定必须为空字符串）", "note": "备注"}；不得编造件号。
5. fault_summary 为 50-300 字中文故障说明；causes 为可能原因（0-8 条）；safety_notes 为安全提示（0-8 条）。
6. confidence 为 0-1 的小数，表示你对答案的把握。

输出 JSON 结构：
{"brand":"","model":"","code":"","title":"","fault_summary":"","causes":[],"steps":[],"parts":[],"safety_notes":[],"confidence":0.5}
"""


def build_messages(
    query: str,
    analysis: dict[str, Any] | None = None,
    *,
    prompt_version: str = "v1",
) -> list[dict[str, str]]:
    """构造 OpenAI 兼容 messages。"""
    analysis = analysis or {}
    entities: list[str] = []
    if analysis.get("brand"):
        entities.append(f"品牌={analysis['brand']}")
    if analysis.get("models"):
        entities.append("机型=" + ",".join(str(item) for item in analysis["models"][:3]))
    if analysis.get("codes"):
        entities.append("代码=" + ",".join(str(item) for item in analysis["codes"][:3]))
    entity_text = "；".join(entities) if entities else "（未识别出结构化实体）"
    user_prompt = (
        f"用户查询：{query}\n"
        f"从查询中识别到的实体：{entity_text}\n"
        f"提示词版本：{prompt_version}\n"
        "请严格按照系统要求输出 JSON。"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
