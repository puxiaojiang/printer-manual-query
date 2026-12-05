#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""旧 SQLite 检索库 → PostgreSQL fault_cards 增量 ETL（二期数据迁移用）。

只读旧库，不修改任何旧文件。支持断点续传、dry-run、按表导入。

用法:
    python scripts/etl_legacy_to_pg.py --dry-run
    python scripts/etl_legacy_to_pg.py --tables code_index --limit 1000
    python scripts/etl_legacy_to_pg.py --tables code_index --start-id 50000
    DATABASE_URL=postgresql+asyncpg://user:pwd@host:5432/manual_v2 python scripts/etl_legacy_to_pg.py --tables all

依赖: asyncpg（与 backend requirements 一致）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_SQLITE = r"\\your-legacy-server\manuals-db\data\manuals_v2.db"


def norm_dsn(raw: str) -> str:
    """把 SQLAlchemy URL 转为 asyncpg 可用的 DSN。"""
    raw = raw.strip()
    raw = raw.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")
    return raw


def sqlite_conn(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise SystemExit(f"旧库不存在: {path}")
    uri = f"file:{path}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def compact_text(*parts: str, limit: int = 4000) -> str:
    values = []
    for part in parts:
        text = re.sub(r"\s+", " ", str(part or "")).strip()
        if text and text not in values:
            values.append(text)
    return " ".join(values)[:limit]


def build_search_text(row: dict) -> str:
    return compact_text(
        row.get("brand"), row.get("model"), row.get("code"), row.get("title"),
        row.get("fault_summary"), " ".join(row.get("steps") or []),
        " ".join(x.get("name", "") for x in (row.get("parts") or []) or []),
        limit=8000,
    )


def map_code_index(row: sqlite3.Row) -> dict:
    line = (row["line_text"] or "").strip()
    heading = (row["heading"] or "").strip()
    summary = compact_text(line, heading, limit=1200)
    title = compact_text(row["title"], row["code"], limit=200)
    card = {
        "brand": (row["brand"] or "").strip(),
        "model": (row["model"] or "").strip(),
        "code": (row["code"] or "").strip(),
        "code_key": (row["code_key"] or "").strip(),
        "title": title,
        "fault_summary": summary or f"{row['brand'] or ''} {row['code'] or ''} 相关页面",
        "causes": [],
        "steps": [],
        "parts": [],
        "safety_notes": [],
        "source": "legacy_import",
        "review_status": "published",
        "confidence": float(row["quality"] or 0.5),
        "legacy_manual_id": int(row["manual_id"] or 0) or None,
        "legacy_page_no": int(row["page_no"] or 0) or None,
        "created_by": "etl",
    }
    card["search_text"] = build_search_text(card)
    return card


def map_step_index(row: sqlite3.Row) -> dict:
    part = (row["part_name"] or "").strip()
    action_map = {"install": "安装", "remove": "拆卸", "disassembly": "拆卸", "assembly": "安装"}
    action = action_map.get((row["action"] or "").strip().lower(), (row["action"] or "").strip())
    heading = (row["heading"] or "").strip()
    card = {
        "brand": (row["brand"] or "").strip(),
        "model": (row["model"] or "").strip(),
        "code": "",
        "code_key": f"STEP:{row['part_key'] or part}"[:120],
        "title": compact_text(part, action, row["title"], limit=200),
        "fault_summary": compact_text(part, action, heading, limit=1500) or f"{part} 拆装步骤页",
        "causes": [],
        "steps": [heading] if heading else [],
        "parts": [{"name": part, "part_no": "", "note": "拆装部件（来自旧步骤索引）"}] if part else [],
        "safety_notes": [],
        "source": "legacy_import",
        "review_status": "published",
        "confidence": {"high": 0.85, "medium": 0.6, "low": 0.4}.get((row["quality"] or "").strip(), 0.5),
        "legacy_manual_id": int(row["manual_id"] or 0) or None,
        "legacy_page_no": int(row["page_no"] or 0) or None,
        "created_by": "etl",
    }
    card["search_text"] = build_search_text(card)
    return card


def map_common_code(row: sqlite3.Row) -> dict:
    code = (row["code"] or "").strip()
    summary = (row["summary"] or "").strip()
    checks = (row["checks"] or "").strip()
    steps = [x for x in re.split(r"[；;\n]", checks) if x.strip()][:12]
    card = {
        "brand": (row["brand"] or "").strip(),
        "model": "",
        "code": code,
        "code_key": (row["code_key"] or code.replace(" ", "").replace("-", "")).strip(),
        "title": compact_text(row["brand"], code, "通用代码说明", limit=200),
        "fault_summary": summary or compact_text(code, "品牌通用代码说明"),
        "causes": [],
        "steps": steps,
        "parts": [],
        "safety_notes": [],
        "source": "legacy_import",
        "review_status": "published",
        "confidence": {"high": 0.85, "medium": 0.65, "low": 0.4}.get((row["confidence"] or "").strip(), 0.5),
        "legacy_manual_id": None,
        "legacy_page_no": None,
        "created_by": "etl",
    }
    card["search_text"] = build_search_text(card)
    return card


TABLES = {
    "code_index": {
        "sql": "SELECT * FROM code_index WHERE id > ? ORDER BY id LIMIT ?",
        "last_id_sql": "SELECT COALESCE(MAX(id), 0) FROM code_index",
        "count_sql": "SELECT COUNT(*) FROM code_index",
        "mapper": map_code_index,
    },
    "step_index": {
        "sql": "SELECT * FROM step_index WHERE id > ? ORDER BY id LIMIT ?",
        "last_id_sql": "SELECT COALESCE(MAX(id), 0) FROM step_index",
        "count_sql": "SELECT COUNT(*) FROM step_index",
        "mapper": map_step_index,
    },
    "brand_common_codes": {
        "sql": "SELECT * FROM brand_common_codes WHERE id > ? ORDER BY id LIMIT ?",
        "last_id_sql": "SELECT COALESCE(MAX(id), 0) FROM brand_common_codes",
        "count_sql": "SELECT COUNT(*) FROM brand_common_codes",
        "mapper": map_common_code,
    },
}

INSERT_SQL = """
INSERT INTO fault_cards
  (brand, model, code, code_key, title, fault_summary, causes, steps, parts,
   safety_notes, source, review_status, confidence,
   legacy_manual_id, legacy_page_no, search_text, created_by)
VALUES
  ($1, $2, $3, $4, $5, $6, $7::jsonb, $8::jsonb, $9::jsonb, $10::jsonb,
   $11, $12, $13, $14, $15, $16, $17)
ON CONFLICT DO NOTHING
"""


async def run(args: argparse.Namespace) -> int:
    sqlite_path = Path(args.sqlite)
    conn = sqlite_conn(sqlite_path)
    tables = list(TABLES) if args.tables == "all" else [t.strip() for t in args.tables.split(",") if t.strip()]
    for table in tables:
        if table not in TABLES:
            raise SystemExit(f"未知表: {table}（可选: {', '.join(TABLES)}）")

    db = None
    if not args.dry_run:
        import asyncpg  # 延迟导入：--dry-run 不依赖
        dsn = norm_dsn(args.dsn or os.environ.get("DATABASE_URL", ""))
        if not dsn:
            raise SystemExit("未提供 --dsn 或 DATABASE_URL")
        print(f"[etl] 连接 PG: {urlparse(dsn).hostname}:{urlparse(dsn).port or 5432}")
        db = await asyncpg.connect(dsn=dsn)
        await db.execute("SET statement_timeout = '120s'")

    started = time.time()
    total = 0
    try:
        for table in tables:
            meta = TABLES[table]
            expected = conn.execute(meta["count_sql"]).fetchone()[0]
            print(f"\n[etl] 表 {table}: 旧库共 {expected} 行")
            last_id = args.start_id or 0
            done = 0
            while True:
                rows = conn.execute(meta["sql"], (last_id, args.batch_size)).fetchall()
                if not rows:
                    break
                cards = []
                for row in rows:
                    last_id = max(last_id, int(row["id"]))
                    try:
                        cards.append(meta["mapper"](row))
                    except Exception as exc:  # 单行失败不中断整批
                        print(f"[etl][warn] {table} id={row['id']} 映射失败: {exc!r}")
                if args.dry_run:
                    print(f"[etl][dry-run] {table} 批次 rows={len(cards)} last_id={last_id} 示例={json.dumps(cards[0], ensure_ascii=False)[:400] if cards else '{}'}")
                else:
                    payload = [
                        (
                            c["brand"], c["model"], c["code"], c["code_key"], c["title"],
                            c["fault_summary"], json.dumps(c["causes"], ensure_ascii=False),
                            json.dumps(c["steps"], ensure_ascii=False),
                            json.dumps(c["parts"], ensure_ascii=False),
                            json.dumps(c["safety_notes"], ensure_ascii=False),
                            c["source"], c["review_status"], c["confidence"],
                            c["legacy_manual_id"], c["legacy_page_no"], c["search_text"],
                            c["created_by"],
                        )
                        for c in cards
                    ]
                    async with db.transaction():
                        await db.executemany(INSERT_SQL, payload)
                done += len(cards)
                total += len(cards)
                print(f"[etl] {table} 进度 {done}/{expected} ({(done / max(expected, 1)) * 100:.1f}%) last_id={last_id}")
                if args.limit and done >= args.limit:
                    print(f"[etl] 达到 --limit {args.limit}，停止该表")
                    break
                if not args.dry_run:
                    await asyncio.sleep(args.sleep)
            if not args.dry_run:
                await db.execute("ANALYZE fault_cards")
    finally:
        conn.close()
        if db is not None:
            await db.close()
    cost = time.time() - started
    print(f"\n[etl] 完成，共处理 {total} 行，耗时 {cost:.1f}s")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="旧 SQLite 检索库 → PostgreSQL fault_cards ETL")
    parser.add_argument("--sqlite", default=os.environ.get("LEGACY_DB_PATH", DEFAULT_SQLITE), help="旧 manuals_v2.db 路径")
    parser.add_argument("--dsn", default="", help="PG DSN；默认读 DATABASE_URL")
    parser.add_argument("--tables", default="code_index", help="all 或逗号分隔: code_index,step_index,brand_common_codes")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--start-id", type=int, default=0, help="断点续传起始 id")
    parser.add_argument("--limit", type=int, default=0, help="每张表最多导入行数（0=不限制）")
    parser.add_argument("--sleep", type=float, default=0.05, help="每批间隔秒数，降低 PG 压力")
    parser.add_argument("--dry-run", action="store_true", help="只读旧库并打印映射示例，不连 PG")
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
