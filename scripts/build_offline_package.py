#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线库版本构建/发布 CLI（调用管理后台 API；逻辑由后端统一实现，不在脚本重复）。

用法:
    python scripts/build_offline_package.py --api http://127.0.0.1:18000 \
        --user admin --password '***' --notes "本周审核入库 12 条"
    python scripts/build_offline_package.py ... --publish
    python scripts/build_offline_package.py ... --list
    python scripts/build_offline_package.py ... --publish-id 3

只使用 Python 标准库。管理员账号也可用环境变量 ADMIN_USERNAME/ADMIN_PASSWORD。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from http.cookiejar import CookieJar


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method: str, path: str, payload: dict | None = None) -> dict:
        url = self.base + path
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", "application/json; charset=utf-8")
        try:
            with self.opener.open(req, timeout=120) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            raise SystemExit(f"[离线包] HTTP {exc.code} {url}: {body[:800]}")
        except urllib.error.URLError as exc:
            raise SystemExit(f"[离线包] 无法连接 {url}: {exc}")

    def login(self, username: str, password: str) -> None:
        result = self.call("POST", "/api/v1/admin/auth/login", {"username": username, "password": password})
        if not result.get("ok"):
            raise SystemExit(f"[离线包] 登录失败: {result}")
        print(f"[离线包] 已登录: {result.get('user', {}).get('username')}")


def main() -> int:
    parser = argparse.ArgumentParser(description="离线库构建/发布 CLI")
    parser.add_argument("--api", default=os.environ.get("ADMIN_API_BASE", "http://127.0.0.1:18000"))
    parser.add_argument("--user", default=os.environ.get("ADMIN_USERNAME", "admin"))
    parser.add_argument("--password", default=os.environ.get("ADMIN_PASSWORD", ""))
    parser.add_argument("--base-version", default="", help="增量基准版本；空=全量包")
    parser.add_argument("--notes", default="")
    parser.add_argument("--publish", action="store_true", help="构建后立即发布")
    parser.add_argument("--publish-id", type=int, default=0, help="发布已存在的草稿版本 id")
    parser.add_argument("--list", action="store_true", help="只列出版本")
    args = parser.parse_args()

    if not args.password:
        raise SystemExit("请通过 --password 或 ADMIN_PASSWORD 提供管理员密码")

    api = Api(args.api)
    api.login(args.user, args.password)

    if args.list:
        print(json.dumps(api.call("GET", "/api/v1/admin/offline/versions"), ensure_ascii=False, indent=2))
        return 0

    if args.publish_id:
        result = api.call("POST", f"/api/v1/admin/offline/versions/{args.publish_id}/publish", {})
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    body = {"base_version": args.base_version or None, "notes": args.notes}
    built = api.call("POST", "/api/v1/admin/offline/versions/build", body)
    print(json.dumps(built, ensure_ascii=False, indent=2))
    version_id = (built.get("version") or {}).get("id") if isinstance(built.get("version"), dict) else built.get("version_id")
    if args.publish and version_id:
        published = api.call("POST", f"/api/v1/admin/offline/versions/{version_id}/publish", {})
        print(json.dumps(published, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
