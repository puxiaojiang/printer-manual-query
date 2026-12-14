# 旧服务可选最小补丁（默认不应用）

> **重要**：一期改造不需要修改旧项目任何文件（FastAPI 用服务账号登录旧接口）。本目录补丁只用于二期做「旧引擎容器化 / 内部调用免登录 / 健康检查」。
> 应用前必须在**旧项目副本**上操作并跑完整回归，禁止直接改线上目录。

> 另见：[2026-12-13-线上热修对照.md](2026-12-13-%E7%BA%BF%E4%B8%8A%E7%83%AD%E4%BF%AE%E5%AF%B9%E7%85%A7.md)。
> 那份是**已经直接应用在线上旧引擎上的改动**（版本闸、后台入口、检索超时、代码解释页索引、散项），含修改前后代码与实测数据，不是待应用的补丁；本文三个补丁仍是“默认不应用”。

## 补丁 1：`GET /api/health`（供新后端探测旧引擎存活）

位置：`app/server.py` 的 `Handler.do_GET()` 内，`try:` 之后、现有路由判断之前（约 14141 行附近），新增：

```python
            # [PATCH-v2] 健康检查：不泄露敏感信息，仅探活与版本
            if path == "/api/health":
                return self.send_json({
                    "ok": True,
                    "service": "manual-legacy",
                    "version": "1.6.1",
                    "db": DB_PATH.name,
                    "uptime_s": int(time.time() - STARTED_AT) if "STARTED_AT" in globals() else 0,
                    "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                })
```

（`STARTED_AT` 如不存在，可在 `main()` 启动处加 `STARTED_AT = time.time()`；或直接省略该字段。）

## 补丁 2：配置路径支持环境变量（便于 Docker 挂载）

位置：`app/server.py` 第 103 行：

```python
CONFIG_PATH = BASE_DIR / "config.json"
```

改为：

```python
# [PATCH-v2] 允许容器/多环境通过环境变量指定配置，默认行为不变
CONFIG_PATH = Path(os.environ.get("MH_CONFIG_PATH") or (BASE_DIR / "config.json"))
```

## 补丁 3（可选）：内部调用 Token，免去服务账号登录

位置：`Handler.do_GET()` 中 `/api/search` 分支前（约 14396 行）加：

```python
            # [PATCH-v2] 内部服务调用：只允许内网 + 固定 Token
            if path == "/api/search" and (self.headers.get("X-Internal-Token") or "") == os.environ.get("MH_INTERNAL_TOKEN", ""):
                # 跳过 require_auth 的等价效果：直接进入原有搜索逻辑（不复制业务代码）
                pass  # 需按原文件结构将搜索分支提取为方法后调用，改动量较大，二期再做
```

> 说明：补丁 3 涉及把 700KB 单文件中的搜索分支抽成方法，改动量高于「小改动」原则，**一期不推荐**；一期继续用服务账号 Cookie 方案（零改动）。

## 应用方式

1. 复制旧项目到测试机（`robocopy` / `rsync`），不要动线上。
2. 按上表修改并加 `[PATCH-v2]` 注释。
3. 重启旧服务，验证旧 Web/APK 全部功能。
4. 在测试机通过后，才进入二期容器化流程。
