#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真实环境冒烟脚本（标准库；默认指向 docker-compose 暴露的地址）。

用法:
    python tests/smoke_api.py --base http://127.0.0.1:18000 \
        --admin-user admin --admin-pass '***' --app-key "$APP_API_KEY"

检查项:
  1. /healthz /readyz
  2. 管理员登录 / 监控 overview / 设置读取
  3. 设备注册 / 搜索 / 来源与 fault_card 字段
  4. 离线库 latest / report
  5. 限流响应格式（可选 --rate-test）
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar


class Client:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, method: str, path: str, payload=None, headers=None, expect=None):
        url = self.base + path
        data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json; charset=utf-8")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with self.opener.open(req, timeout=30) as resp:
                raw = resp.read()
                code = resp.status
                ctype = resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            code = exc.code
            ctype = exc.headers.get("Content-Type", "")
        except urllib.error.URLError as exc:
            raise SystemExit(f"[FAIL] 无法连接 {url}: {exc}")
        if expect is not None and code != expect:
            raise SystemExit(f"[FAIL] {method} {path} 期望 {expect} 实际 {code}: {raw[:500]!r}")
        if "json" in ctype:
            return code, json.loads(raw.decode("utf-8"))
        return code, raw


def assert_true(cond: bool, message: str) -> None:
    if not cond:
        raise SystemExit(f"[FAIL] {message}")
    print(f"[OK] {message}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:18000")
    parser.add_argument("--admin-user", default="admin")
    parser.add_argument("--admin-pass", required=True)
    parser.add_argument("--app-key", required=True)
    parser.add_argument("--query", default="惠普 M706 报 59")
    parser.add_argument("--rate-test", action="store_true")
    args = parser.parse_args()

    c = Client(args.base)

    # 1) 健康
    code, body = c.request("GET", "/healthz", expect=200)
    assert_true(body.get("ok") is True, f"/healthz ok=true ({body.get('version')})")
    code, body = c.request("GET", "/readyz")
    print(f"[INFO] /readyz -> {code} {json.dumps(body, ensure_ascii=False)[:300]}")
    assert_true(code in (200, 503), "/readyz 返回 200/503")

    # 2) 管理员
    code, body = c.request("POST", "/api/v1/admin/auth/login", {"username": args.admin_user, "password": args.admin_pass}, expect=200)
    assert_true(body.get("ok") is True, "管理员登录")
    code, body = c.request("GET", "/api/v1/admin/monitor/overview?range=today", expect=200)
    assert_true(body.get("ok") is True and "source_distribution" in body, "监控 overview 字段完整")
    code, body = c.request("GET", "/api/v1/admin/settings", expect=200)
    assert_true("slow_query_threshold_ms" in body, "系统设置可读")

    # 3) 设备 + 搜索
    code, body = c.request(
        "POST", "/api/v2/auth/device",
        {"device_id": "smoke-device", "app_version": "2.0.0", "offline_version": "", "platform": "test"},
        headers={"X-App-Key": args.app_key}, expect=200,
    )
    token = body.get("token")
    assert_true(bool(token), "设备注册拿到 token")
    auth = {"Authorization": f"Bearer {token}", "X-Device-Id": "smoke-device", "X-App-Version": "2.0.0"}
    code, body = c.request("GET", "/api/v2/search?q=" + urllib.parse.quote(args.query), headers=auth, expect=200)
    assert_true(body.get("ok") is True, "搜索 ok=true")
    assert_true("fault_card" in body, "响应包含 fault_card")
    assert_true(body.get("source") in ("cache", "database", "ai_fallback", "ai_failed", "none"), f"source 合法: {body.get('source')}")
    card = body.get("fault_card") or {}
    assert_true(all(k in card for k in ("fault_summary", "steps", "parts")), "fault_card 三要素齐全")

    # 4) 离线库
    code, body = c.request("GET", "/api/v2/offline/latest", headers=auth, expect=200)
    assert_true(body.get("ok") is True, "离线库 latest 可读")
    code, body = c.request(
        "POST", "/api/v2/offline/report",
        {"device_id": "smoke-device", "app_version": "2.0.0", "offline_version": body.get("latest", {}).get("version") or "", "platform": "test"},
        headers=auth, expect=200,
    )
    assert_true(body.get("ok") is True, "离线库版本上报")

    # 5) 限流（可选）
    if args.rate_test:
        codes = []
        for _ in range(80):
            code, _body = c.request("GET", "/api/v2/search?q=" + urllib.parse.quote("rate-test"), headers=auth)
            codes.append(code)
            if code == 429:
                break
        assert_true(429 in codes, "连发后触发 429 限流")

    print("\n[PASS] 冒烟全部通过")
    return 0


if __name__ == "__main__":
    import urllib.parse
    sys.exit(main())
