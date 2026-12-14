# 印维通 v2 · 打印机维修手册查询系统

> 开源协作版 · 采用 [MIT 许可证](LICENSE)，欢迎 Fork、提 Issue 与 PR 一起共建，见 [CONTRIBUTING.md](CONTRIBUTING.md)。
>
> 技术栈：FastAPI（Python 后端）· Vue3 + Vite + Element Plus（管理后台）· UniApp（客户端）· PostgreSQL + Redis。

**参与共建**：[提交 Issue](https://github.com/puxiaojiang/printer-manual-query/issues/new/choose) · [认领新手任务](https://github.com/puxiaojiang/printer-manual-query/labels/good%20first%20issue) · [贡献指南](CONTRIBUTING.md) · [讨论区 Issues](https://github.com/puxiaojiang/printer-manual-query/issues)

> 本次改造对线上项目 `\\your-legacy-server\manuals-db`（旧 Web + 旧 APK + SQLite FTS5 引擎）**零改动**。
> 新能力全部落在本目录，独立部署、独立数据库、可一键回滚；旧站/旧 APK 继续原样服务。

> ⚠️ 版权说明：本仓库仅包含程序源码、接口契约与开发文档；各打印机厂商原厂维修手册/故障排除 PDF 受版权保护，**不随本仓库分发**，需由部署方自行取得并合法使用。APK 与本机测试包作为 Release 附件单独发布，不进入源码仓库。

## 1. 一句话架构

**旧引擎不动，新 FastAPI 编排层包一层**：UniApp 先查本地 SQLite → 未命中走 `/api/v2/search` → Redis → PostgreSQL 故障库 → 旧引擎（过渡期复用）→ AI 兜底（待审核入库）；Vue3 后台提供观测面板与 AI 审核；离线库按版本分块增量下发。

```text
UniApp(SQLite WAL/FTS5) ──┐
旧 Web/旧 APK（不改）──────┤→ Nginx → FastAPI → Redis / PostgreSQL(pgvector 预留) / 旧引擎 / AI 主备
Vue3 管理后台（/admin/）───┘
```

## 2. 交付物索引

| 交付顺序 | 内容 | 位置 |
|---|---|---|
| 第一步 | 改造评估、复用清单、风险说明 | [docs/00-改造评估与复用清单.md](docs/00-改造评估与复用清单.md) |
| 第二步 | 目标架构、目录结构、接口契约、数据库设计（含监控日志表、AI 审核表） | [docs/01](docs/01-目标架构与目录结构.md) · [docs/02](docs/02-接口契约与兼容适配.md) · [docs/03](docs/03-数据库设计.md) |
| 第三步 | UniApp / Vue3 后台 / FastAPI 增量代码 | [uniapp/](uniapp/) · [admin-web/](admin-web/) · [backend/](backend/) |
| 第四步 | docker-compose、环境变量、测试用例、部署步骤 | [deploy/](deploy/) · [docs/08](docs/08-环境变量与配置.md) · [docs/09](docs/09-部署手册.md) · [docs/10](docs/10-测试与联调用例.md) |
| 专项方案 | 离线库增量同步 / 缓存失效 / AI 兜底降级 / 监控告警 | [docs/04](docs/04-离线库增量同步方案.md) · [docs/05](docs/05-缓存策略与失效.md) · [docs/06](docs/06-AI兜底与降级方案.md) · [docs/07](docs/07-监控指标与告警.md) |
| 风险/验收 | 风险回滚、交付验收清单 | [docs/11](docs/11-风险清单与回滚预案.md) · [docs/12](docs/12-交付验收清单.md) |
| 实施记录 | v2 程序级优化 16 项（2026-12-02） | [docs/13-程序级优化实施记录-20261202.md](docs/13-程序级优化实施记录-20261202.md) |
| 实施记录 | 线上旧引擎修复 5 项（2026-12-13，含版本闸/后台入口/检索超时/代码解释） | [docs/14-线上实施记录-20261213.md](docs/14-线上实施记录-20261213.md) |
| 数据/运维 | ETL、日志清理、离线包构建、Nginx/PG 初始化、备份脚本 | [scripts/](scripts/) · [deploy/](deploy/) |
| 兼容基线 | 旧接口真实返回样本、旧库 schema | [contracts/](contracts/) |
| 可选补丁 | 旧服务最小补丁（二期容器化用，默认不应用） | [patches/legacy/](patches/legacy/) |

## 3. 快速开始（开发/验收）

### 3.0 体验版（APK / 本机测试包）

安卓体验版 APK 与本机测试包**不随源码仓库分发**，可在本仓库 Releases 页面下载；源码环境按下文 3.1–3.4 自行启动即可预览。

用法：解压测试包 → 双击 `启动测试服务.bat` → 手机装 APK，与电脑同一 Wi-Fi；APK 默认连 `http://127.0.0.1:8080/`，IP 不同时在 App「服务器地址」里改成窗口打印的地址。管理后台 `http://电脑IP:8080/admin/`，本地演示账号 `admin`，默认演示密码见开发脚本（**仅本地 Demo 使用，正式部署前必须通过环境变量 `ADMIN_BOOTSTRAP_PASSWORD` 重新设置，切勿复用**）。

> 注意：这是 **WebView 壳 + H5** 的体验版，用于先看 UI/流程；正式 APK 需用 HBuilderX 打包（原生 SQLite/离线同步），见 [uniapp/README.md](uniapp/README.md)。

### 3.1 全部服务（推荐）

```bash
cp .env.example deploy/.env
# 编辑 deploy/.env：POSTGRES_PASSWORD、REDIS_PASSWORD、AUTH_SECRET、OFFLINE_SIGN_KEY、
# APP_API_KEY、ADMIN_BOOTSTRAP_PASSWORD、AI_*、LEGACY_BASE_URL/USERNAME/PASSWORD
cd deploy
docker compose up -d --build
# 后台 http://127.0.0.1:8088/admin/
# 健康 http://127.0.0.1:8088/healthz  /readyz
```

### 3.2 后端单测（无需 Docker）

```powershell
$py='python'
& $py -m pip install -r backend/requirements.txt
cd backend; & $py -m pytest tests -q
```

### 3.3 管理后台

```powershell
$node='node'
$pnpm='pnpm'
cd admin-web; & $node $pnpm install; & $node $pnpm dev   # 或 build
```

### 3.4 UniApp

```powershell
cd uniapp
& $node $pnpm install
& $node $pnpm build:h5    # H5 预览/验证；APK 用 HBuilderX，见 uniapp/README.md
& $node --test tests
```

## 4. 核心行为（验收口径）

1. **本地优先**：本地 SQLite 命中时不发网络请求、不调 AI，直接返回故障说明/排查步骤/配件信息。
2. **后端顺序**：校验 → 鉴权 → 限流 → Redis → PG 故障库 → 旧引擎（过渡期）→ AI 兜底。
3. **AI 不直接入库**：AI 结果写 `ai_fallback_records(pending)` + 短 TTL 缓存；后台审核通过才写 `fault_cards`（正式库）并失效缓存，之后同词搜索不再调用模型。
4. **旧端不变**：旧 Web/旧 APK 仍走旧接口；新端返回在旧 JSON 上只加 `fault_card/source/cached/offline` 等字段。
5. **AI 失败降级**：超时/熔断/额度用尽返回 `暂无相关资料`（HTTP 200），不阻塞用户。
6. **离线库版本可追踪**：后台能看到每台设备的 APP 版本 + 离线库版本 + 最后在线；离线包支持增量/分块/MD5/签名校验。
7. **日志自动清理**：`search_logs` 按保留天数分批删除，防止数据库无限膨胀。
8. **慢查询阈值可配**：环境变量 + 后台系统设置双通道，监控面板实时生效。

## 5. 安全

- AI Key、DB/Redis 密码、签名密钥、管理员初始密码**全部环境变量**；`.env` 不入库、权限 600。
- 管理接口需管理员 Cookie；App 接口需设备 Token；入参 Pydantic 校验 + 参数化 SQL。
- 离线包 manifest HMAC 签名 + 分块 MD5/SHA256 + 版本单调，防下载篡改/损坏。
- 旧系统不受影响、不被写入；回滚只需停新 compose。

## 6. 目录

```text
printer-manual-query/
├─ backend/       FastAPI 编排层（搜索/缓存/AI/审核/监控/离线包/清理/限流/健康检查）
├─ admin-web/     Vue3 + Vite + Element Plus 管理后台（观测面板/AI 审核/离线库/日志/缓存/设置）
├─ uniapp/        UniApp 客户端（本地 SQLite 优先、增量同步、离线可用）
├─ deploy/        docker-compose、PostgreSQL 初始化、Nginx、备份/健康检查脚本
├─ scripts/       ETL（旧库→PG）、离线包构建、日志清理
├─ contracts/     旧接口契约基线（兼容性测试）
├─ patches/legacy 旧服务可选最小补丁（默认不应用）
└─ docs/          00–14 交付与实施文档（更新历史见 CHANGELOG.md）
```

## 7. 旧项目对应关系

| 旧资产 | 处理 |
|---|---|
| `app/server.py`（14,947 行） | 不修改；作为内部检索服务复用 |
| `data/manuals_v2.db`（2.45 GB） | 不修改；旧引擎继续使用，ETL 可选导入 PG |
| `app/web/`、旧 APK、`accounts.db` | 不修改；旧客户端继续直连 |
| `app/web/dashboard.html` | 不修改；新后台沿用其配色与信息架构 |
| `app/data/ai_cache.db` | 不修改；新系统用 Redis 替代缓存职责 |

> 注：2026-12-13 那一轮热修复是**直接改在线上旧引擎上的**（不在本仓库源码内），改了什么、怎么验的、怎么回滚见 [docs/14](docs/14-线上实施记录-20261213.md)；v2 需对齐的 4 点也在该文第 8 节。

## 8. 已知边界

- 新后端在本机可运行单元/集成测试；真实 PostgreSQL/Redis/旧引擎/Nginx 编排需在支持 Docker 的服务器上执行（开发机无 Docker）。
- UniApp 输出 APK 需要 HBuilderX/Android SDK；本仓库提供完整工程与打包步骤，构建 H5 用于验证。
- 旧引擎容器化、2.45 GB SQLite 全量迁 PG 属于二期（脚本与 pgvector 字段已预留）。

## 9. 本次实测结果（2026-12-02，可复现）

| 验证项 | 结果 |
|---|---|
| 后端单元 + 集成测试（`cd backend && pytest tests -q`） | **68 passed**（38 unit + 30 integration），0 failed（含 2026-12-02 程序级优化新增用例） |
| 旧接口契约回归（`python scripts/verify_contract.py`） | 通过：旧字段 36 个**零丢失、零修改**，`results[]` 一致，新字段齐全 |
| API 冒烟（`python tests/smoke_api.py`，dev 后端） | 通过：健康、管理员登录、监控、设备 Token、搜索、`fault_card`、离线 latest、版本上报 |
| 管理后台 | `pnpm build` 成功（`dist` 1.75 MB / `dist-admin` 1.75 MB）；真实后端联调 8 页面 **0 JS 错误 / 0 warning**；AI 审核通过、新建故障卡、离线 manifest、设置保存均通过 |
| UniApp | `node --test tests` **31 passed**；`build:h5` / `build:app` 均成功；APP 产物含 `plus.sqlite`，H5 产物不含 |
| Docker 容器 | 本机无 Docker，**未实测**；YAML 已校验，需在服务器按 [docs/09](docs/09-部署手册.md) 执行 `docker compose up` |

> 详细用例与证据见 [docs/10-测试与联调用例.md](docs/10-测试与联调用例.md) 第 8 节；管理后台真实联调截图见 [docs/验收截图/](docs/验收截图/)（观测面板、AI 审核、离线库、故障库、日志等）。

## 10. 更新记录

完整历史（含日期、改动摘要、验证数据、回滚方式）见 [CHANGELOG.md](CHANGELOG.md)。最近两次：

| 日期 | 内容 | 文档 |
|---|---|---|
| 2026-12-13 | 线上旧引擎 5 项修复：版本闸分段比较（`20261206.8` 不再被当成比 `.12` 新）、后台接口不再被 Nginx 按来源 IP 误拦、联网兜底 10s→3s、`/api/code-explain` 查手册页索引（`741006` 命中 `741-006`）、`/api/interpret` 参数报错文案 | [docs/14](docs/14-线上实施记录-20261213.md) |
| 2026-12-02 | v2 程序级优化 16 项：AI 总预算、旧引擎熔断、PBKDF2 移出事件循环、登录限速、离线 dual 鉴权等（68 passed） | [docs/13](docs/13-程序级优化实施记录-20261202.md) |
