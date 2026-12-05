# backend · FastAPI 编排层（BFF）

旧检索引擎不改动，本服务在它前面做编排：**Redis 缓存 → PG fault_cards → 旧引擎 HTTP → AI 兜底**，
并承载 AI 审核入库、监控埋点、离线库版本、日志清理、限流熔断、鉴权与健康检查。

> 只写 `backend/` 目录；旧系统、docs、contracts、deploy 等均未修改。

## 1. 快速开始（本地独立运行）

```bash
# 1) 依赖（Python 3.12）
python -m pip install -r backend/requirements.txt

# 2) 最小环境变量（详见 backend/.env.example；不配置 Redis/旧引擎也能启动，自动 fail-open/降级）
export DATABASE_URL="sqlite+aiosqlite:///./data/dev.db"   # 生产用 postgresql+asyncpg://...
export AUTH_SECRET="$(python -c 'import secrets;print(secrets.token_hex(32))')"
export APP_API_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(32))')"
export ADMIN_BOOTSTRAP_USERNAME=admin
export ADMIN_BOOTSTRAP_PASSWORD='ChangeMe-123456'
export OFFLINE_SIGN_KEY="$(python -c 'import secrets;print(secrets.token_hex(32))')"

# 3) 启动（cwd 必须在 backend/）
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

- `GET /healthz` 存活；`GET /readyz` 就绪（PG 不可用 503，Redis/旧引擎不可用为 degraded 200）；`GET /metrics` 文本指标。
- 启动时 `create_all` 幂等建表（`AUTO_CREATE_TABLES`），生产也可继续用 `deploy/postgres/init/001_schema.sql`。
- 首次启动按 `ADMIN_BOOTSTRAP_USERNAME/PASSWORD` 种子管理员；已存在不覆盖。
- 密码哈希 PBKDF2-SHA256 200,000 次（`ADMIN_PBKDF2_ITERATIONS` 可调，测试用低值提速）。

## 2. 目录

```
backend/
├─ app/
│  ├─ main.py                 # 应用工厂：GZip/CORS/RequestId/访问日志/异常/生命周期
│  ├─ core/                   # config、logging、security(HMAC/PBKDF2)、rate_limit、errors、deps、metrics
│  ├─ db/                     # async engine/session、SQLAlchemy 模型（新表）、redis 客户端
│  ├─ schemas/                # Pydantic 入参/出参
│  ├─ services/
│  │  ├─ compat_adapter.py    # 旧 JSON → v2 JSON（只加不改）+ fault_card
│  │  ├─ legacy_client.py     # 旧引擎登录/Cookie/搜索/旧后台代理
│  │  ├─ search_service.py    # 严格顺序编排 + search_logs + 缓存 TTL
│  │  ├─ cache_service.py     # 键规范/数据版本/TTL/按条件失效/命中统计
│  │  ├─ ai/                  # client(重试)、circuit(熔断)、validator(幻觉过滤)、prompt、service
│  │  ├─ review_service.py    # 审核通过同事务入库 + 缓存失效 + 审计
│  │  ├─ fault_service.py     # 故障库 CRUD/导入(CSV/JSONL)/导出
│  │  ├─ monitor_service.py   # overview/slow-queries/logs/export/alerts
│  │  ├─ offline_service.py   # 版本构建/增量 diff/分块/签名/客户端统计
│  │  ├─ telemetry_service.py # App 本地命中埋点（source=local）
│  │  ├─ log_cleanup.py       # 分批清理 + 审计
│  │  ├─ settings_service.py  # 运行时设置（白名单，30s 缓存）+ 正式库数据版本
│  │  └─ imports_service.py / parts_service.py / health_service.py / serializers.py / audit.py
│  ├─ api/v2/                 # auth、search、offline、telemetry
│  ├─ api/v1/admin/           # auth、ai_review、faults、offline、monitor、settings、cache、
│  │                          # legacy_proxy、imports、parts、health
│  ├─ middleware/             # Request-ID、访问日志+指标
│  └─ workers/scheduler.py    # asyncio 日志清理周期任务
├─ tests/unit/                # 兼容契约、AI 校验/重试/熔断、限流、缓存 TTL、离线包、清理 SQL
├─ tests/integration/         # FakeRedis + sqlite + MockTransport(旧引擎/AI) 全链路
├─ requirements.txt / pytest.ini / Dockerfile
```

## 3. 关键口径（与文档/前端对齐）

1. **`search_logs.success` 语义**：请求被正常处理完（含 0 命中、AI 超时降级「暂无相关资料」、429 限流）都记
   `success=true`；“是否搜到”用 `source`/`ai_attempted`/`ai_ok` 表达。只有未捕获异常/依赖故障导致的 5xx 才
   `success=false`（如 `AI_FALLBACK_ON_ERROR=false` 时 AI 异常返回 502）。监控 `anomalies.api_errors`
   = `search_logs.success=false` + 进程内 5xx 指标（`errors_total`）。
2. **缓存键带数据版本**：`key = search:{sha256(归一化query|limit|lib:version)}:{limit}:{version}`，
   `lib:version = sha256(max(fault_cards.updated_at)|published计数)[:16]`（30s 内存缓存）。
   因此 ETL/审核入库后即使主动失效遗漏，也会因版本变化自然换键；后台审核/编辑仍会立即主动失效相关键（双保险）。
3. **TTL**：稳定库/旧引擎结果 `CACHE_TTL_STABLE`；AI 兜底 `CACHE_TTL_AI`；AI 未启用时的负结果
   `CACHE_TTL_NEGATIVE`；`source=ai_failed`（AI 失败/超时/熔断/额度）按 docs/02 **不写缓存**。
4. **AI 结果默认 pending**：成功写 `ai_fallback_records(status=pending)` 返回 `fault_card.review_status=pending`；
   审核通过在同一事务写 `fault_cards(published, source=ai_reviewed)` + 更新记录 + `audit_events`，提交后失效缓存。
5. **旧引擎兼容**：`/api/v2/search` 返回旧 `/api/search` 全部字段（值不变，契约测试断言）+ 新字段；
   `fault_card` 由旧结果 `results[0]/code_hint` 提取；旧引擎不可用/超时按未命中处理并标记 degraded。
6. **鉴权**：App 设备 Token（HMAC，7 天；`/api/v2/auth/login` 代理旧登录、`/api/v2/auth/device` 校验 `X-App-Key`）；
   后台管理员 PBKDF2 + `mh_admin_session` HMAC Cookie（HttpOnly/SameSite=Lax/8h）；`/api/v1/admin/**` 全部要求管理员。
   管理员敏感操作写 `audit_events`。
7. **离线库**：全量/增量（base_version）构建，分块 gzip JSONL，逐块 MD5/SHA256，manifest HMAC-SHA256
   （`OFFLINE_SIGN_KEY`，canonical JSON 不含 signature）；`GET /api/v2/offline/chunk/...` 支持 Range。
   构建按 id 键集分页写文件，单次上限 `OFFLINE_MAX_REBUILD_CARDS`。
8. **可移植 ORM**：JSON 而非 JSONB；不声明 pgvector/tsvector（只在 deploy SQL）；测试 `sqlite+aiosqlite`，
   生产 `postgresql+asyncpg`；`create_all` 测试可建表。

## 4. 测试

```bash
cd backend
python -m pytest tests -q
```

- 单元测试：兼容契约 fixture、AI 校验/重试/熔断、令牌桶限流、缓存 TTL/失效/fail-open、离线包 diff/分块/签名、日志清理分批 SQL。
- 联调测试：FastAPI ASGITransport + sqlite + fakeredis + httpx.MockTransport（假旧引擎/假 AI），覆盖
  本地命中埋点上报、缓存命中、PG 命中、旧引擎命中、全 0 触发 AI、AI 超时/幻觉/熔断降级、限流 429、
  审核通过入库+缓存失效、离线包发布→客户端拉取(Range)→上报版本、日志清理等。

## 5. 与 docs 的少量补充说明（需主 agent 知悉）

- `GET /api/v2/offline/latest|manifest|chunk|report` 按 docs/02 未标注鉴权，一期实现为公开端点
  （manifest 有 HMAC 签名、分块有 MD5；“敏感管理接口”仍全部要求管理员）。
- `POST /api/v1/admin/logs/cleanup` 为新增手动清理端点（docs 提到“可手动触发”，未给路径）。
- AI 单设备每分钟限流/全局日额度用尽时，按搜索链路要求降级为 `source=ai_failed`（HTTP 200、「暂无相关资料」），
  不返回 429；接口级 429 仅用于搜索设备/IP 限流（与旧格式一致）。
- `GET /api/v1/admin/health` 的 legacy 状态在“未配置服务账号”时为 `not_configured`，配置但登录失败为 `degraded`。
- 运行时设置白名单在 `services/settings_service.py::WRITABLE_KEYS`，与 docs/08 第 9 节一致（含缓存 TTL 覆盖）。

## 6. Docker

```bash
docker build -t manual-query-v2-backend backend
docker run --rm -p 8000:8000 --env-file deploy/.env manual-query-v2-backend
```

镜像基于 `python:3.12-slim`，非 root（uid 10001），`HEALTHCHECK` 调用 `/healthz`，uvicorn 单进程启动。
