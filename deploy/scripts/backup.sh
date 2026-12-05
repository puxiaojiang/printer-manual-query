#!/usr/bin/env bash
# PG 备份（宿主机 cron 调用）
set -euo pipefail
BACKUP_DIR="${BACKUP_DIR:-/backup}"
PG_CONTAINER="${PG_CONTAINER:-manual-v2-postgres}"
PG_USER="${POSTGRES_USER:-manual}"
PG_DB="${POSTGRES_DB:-manual_v2}"
STAMP=$(date +%Y%m%d_%H%M%S)
mkdir -p "$BACKUP_DIR"
OUT="$BACKUP_DIR/manual_v2_${STAMP}.dump"
docker exec "$PG_CONTAINER" pg_dump -U "$PG_USER" -d "$PG_DB" -Fc > "$OUT"
echo "[backup] $OUT ($(du -h "$OUT" | cut -f1))"
find "$BACKUP_DIR" -name 'manual_v2_*.dump' -mtime +30 -delete
