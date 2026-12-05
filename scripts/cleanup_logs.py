#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""日志清理 CLI（与后端后台任务同一规则，供运维手动执行/定时兜底）。

默认读取 DATABASE_URL；只删除超过保留期的数据，已审核 AI 记录不删。
用法:
    python scripts/cleanup_logs.py --dry-run
    python scripts/cleanup_logs.py --days 30 --batch-size 5000 --max-batches 200
    DATABASE_URL=postgresql+asyncpg://... python scripts/cleanup_logs.py --also-clients
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from urllib.parse import urlparse


def norm_dsn(raw: str) -> str:
    return raw.strip().replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg://", "postgresql://")


async def delete_batched(db, sql: str, params: tuple, batch: int, max_batches: int, dry_run: bool, label: str) -> int:
    """sql 形如 DELETE FROM t WHERE id IN (SELECT id FROM t WHERE ... LIMIT {batch})。"""
    total = 0
    for _ in range(max_batches):
        if dry_run:
            import re
            m = re.match(
                r"DELETE FROM (\w+) WHERE (\w+) IN \(SELECT \2 FROM \1 WHERE (.*?) LIMIT \{batch\}\)",
                sql, re.S,
            )
            if not m:
                raise SystemExit(f"无法解析清理 SQL: {sql}")
            count_sql = f"SELECT count(*) AS n FROM {m.group(1)} WHERE {m.group(3)}"
            rows = await db.fetch(count_sql, *params)
            total += int(rows[0]["n"] or 0)
            break
        result = await db.execute(sql.replace("{batch}", str(batch)), *params)
        # asyncpg execute 返回 "DELETE n"
        n = int(str(result).split()[-1] or 0) if result else 0
        total += n
        print(f"[cleanup] {label}: 本批删除 {n} 行，累计 {total}")
        if n < batch:
            break
        await asyncio.sleep(0.05)
    return total


async def run(args: argparse.Namespace) -> int:
    import asyncpg

    dsn = norm_dsn(args.dsn or os.environ.get("DATABASE_URL", ""))
    if not dsn:
        raise SystemExit("未提供 --dsn 或 DATABASE_URL")
    print(f"[cleanup] PG {urlparse(dsn).hostname} 保留天数={args.days} dry_run={args.dry_run}")
    db = await asyncpg.connect(dsn=dsn)
    total = 0
    try:
        # 1) search_logs
        total += await delete_batched(
            db,
            "DELETE FROM search_logs WHERE id IN (SELECT id FROM search_logs WHERE created_at < now() - ($1 || ' days')::interval ORDER BY created_at LIMIT {batch})",
            (str(args.days),), args.batch_size, args.max_batches, args.dry_run, "search_logs",
        )
        # 2) 未审核 AI 记录
        if args.ai_days > 0:
            total += await delete_batched(
                db,
                "DELETE FROM ai_fallback_records WHERE id IN (SELECT id FROM ai_fallback_records WHERE status IN ('pending','rejected') AND created_at < now() - ($1 || ' days')::interval ORDER BY created_at LIMIT {batch})",
                (str(args.ai_days),), args.batch_size, args.max_batches, args.dry_run, "ai_fallback_records",
            )
        # 3) 客户端心跳（可选）
        if args.also_clients:
            total += await delete_batched(
                db,
                "DELETE FROM client_versions WHERE device_id IN (SELECT device_id FROM client_versions WHERE last_seen < now() - ($1 || ' days')::interval ORDER BY last_seen LIMIT {batch})",
                (str(args.client_days),), args.batch_size, args.max_batches, args.dry_run, "client_versions",
            )
        # 4) 审计
        if not args.dry_run:
            await db.execute(
                "INSERT INTO audit_events(actor, action, target, detail) VALUES ($1,$2,$3,$4::jsonb)",
                args.actor, "cleanup_logs", "search_logs",
                '{"days": %d, "rows": %d, "manual": true}' % (args.days, total),
            )
            await db.execute("ANALYZE search_logs")
    finally:
        await db.close()
    print(f"[cleanup] 完成，共删除 {total} 行")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="日志自动清理 CLI")
    parser.add_argument("--dsn", default="")
    parser.add_argument("--days", type=int, default=int(os.environ.get("LOG_RETENTION_DAYS", "30")))
    parser.add_argument("--ai-days", type=int, default=int(os.environ.get("AI_RECORD_RETENTION_DAYS", "180")))
    parser.add_argument("--client-days", type=int, default=int(os.environ.get("CLIENT_REPORT_RETENTION_DAYS", "90")))
    parser.add_argument("--batch-size", type=int, default=int(os.environ.get("LOG_CLEANUP_BATCH_SIZE", "5000")))
    parser.add_argument("--max-batches", type=int, default=int(os.environ.get("LOG_CLEANUP_MAX_BATCHES", "200")))
    parser.add_argument("--also-clients", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--actor", default="cli")
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
