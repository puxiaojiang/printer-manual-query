#!/usr/bin/env bash
# 新服务健康检查（用于宿主机 cron/监控系统）
# 用法: ./healthcheck.sh [base_url]
set -u
BASE="${1:-http://127.0.0.1:8088}"
FAIL=0

check() {
  local name="$1" url="$2"
  local code
  code=$(curl -o /dev/null -s -w '%{http_code}' --max-time 8 "$url" || echo "000")
  if [ "$code" = "200" ]; then
    echo "[OK]   $name $url -> $code"
  else
    echo "[FAIL] $name $url -> $code"
    FAIL=1
  fi
}

check "nginx"  "$BASE/admin/"
check "health" "$BASE/healthz"
check "ready"  "$BASE/readyz"

if [ "$FAIL" -ne 0 ]; then
  echo "健康检查失败" >&2
  exit 1
fi
echo "全部正常"
