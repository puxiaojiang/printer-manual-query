# admin-web · 印维通查询手册数据库管理后台

Vue 3 + Vite + Element Plus 的管理后台，复用旧看板 `web/dashboard.html` 的暖色视觉
（ink `#17140E` / yellow `#F0C400` / cream `#F4EFE1` / card `#FFFDF6` / line `#E2D7BE`），
重新实现观测面板、AI 兜底审核、故障库、离线库版本、搜索日志、缓存、系统设置与旧后台兼容入口。

> 只改 `admin-web/`：旧 Web / 旧 APK / 旧接口 / 旧看板零改动。

## 1. 技术栈

| 项 | 选择 |
|---|---|
| 框架 | Vue 3 `<script setup>` + JavaScript（无 TS） |
| 构建 | Vite 5 + `@vitejs/plugin-vue` |
| UI | Element Plus（按全量引入）+ `@element-plus/icons-vue` |
| 路由 | vue-router 4（history 模式，`import.meta.env.BASE_URL`） |
| 状态 | pinia，仅存「管理员信息 + mock 开关 / 健康状态」 |
| 图表 | **手写 SVG / CSS**：`CssPieChart`（conic-gradient）、`SvgBarChart`、`SvgLineChart`、`StackedBar`。未引入 ECharts/AntV/Chart.js |

## 2. 快速开始（PowerShell）

本机 DSH 运行时的 node/pnpm 不在 PATH 中，且 pnpm 安装阶段 `esbuild`/`vue-demi`
的 postinstall 需要 `node` 命令，请先补 PATH（本项目已用 `pnpm-workspace.yaml` 的
`allowBuilds` 允许这两个构建脚本）：

```powershell
$node = 'node'
$pnpm = 'pnpm'

cd 'admin-web'
& $node $pnpm install        # 已带 pnpm-lock.yaml，可重复执行
```

### 开发模式

```powershell
& $node $pnpm dev            # 等价 npm run dev（本运行时未内置 npm，推荐 pnpm）
# http://127.0.0.1:5173
```

Vite 开发代理：`/api` → `http://127.0.0.1:8000`（`VITE_PROXY_TARGET` 可改）。
后端本地联调可另开终端执行：

```powershell
powershell -ExecutionPolicy Bypass -File ...\manual-query-v2\backend\run_dev.ps1
# 管理后台登录：admin / Admin-123456
```

### 生产构建 / 本地预览

```powershell
& $node $pnpm build          # 产物：admin-web\dist（约 1.75 MB，主 JS gzip 约 413 KB）
& $node $pnpm preview        # http://127.0.0.1:4173（同样代理 /api → 8000）
```

两个构建产物（均已验证）：

| 产物 | 构建命令 | base | 用途 |
|---|---|---|---|
| `admin-web/dist` | `& $node $pnpm build` | `/` | 本地 `pnpm preview` / 根路径托管 |
| `admin-web/dist-admin` | `$env:VITE_BASE='/admin/'; $env:VITE_OUT_DIR='dist-admin'; & $node $pnpm build` | `/admin/` | Nginx `/admin/` 子路径部署（`deploy/nginx` + Dockerfile 使用），把 `dist-admin/` 内容拷到 `/usr/share/nginx/html/admin/` |

```powershell
# Nginx /admin/ 子路径构建（PowerShell 一行版）
$env:VITE_BASE='/admin/'; $env:VITE_OUT_DIR='dist-admin'
& $node $pnpm build
Remove-Item Env:VITE_BASE, Env:VITE_OUT_DIR
# 产物：admin-web\dist-admin\index.html 引用 /admin/assets/...
```

- dist 绝对路径：`admin-web\dist`
- 生产/镜像构建若关闭接口失败自动降级：`$env:VITE_MOCK_FALLBACK='false'`，此时后端不可达显示
  「无法连接后端服务」错误提示 +「后端未启动」空态，不会自动显示演示数据（已用
  `scripts/error-state-check.mjs` 验证）。
- 其他构建变量见 `.env.example`。

### 重新验收（可选）

项目内含两个无头浏览器验收脚本（需要本机 Edge + `--remote-debugging-port=9222`，
且已启动 `pnpm preview`/`pnpm dev`）：

```powershell
& $node scripts/ui-check.mjs          # 8 页 + 4 个关键交互 + 可选 AI 审核通过
# 环境变量：
#   CHECK_BASE=http://127.0.0.1:4173  被测地址
#   CHECK_USER / CHECK_PASSWORD       登录账号（默认 admin/admin123）
#   CHECK_MUTATE=1                    额外执行「审核通过」写库流程（仅限演示数据）
# 输出截图与 report.json 到 .ui-check/

& $node scripts/error-state-check.mjs # 「后端未启动」错误提示 + 空态（需 VITE_MOCK_FALLBACK=false 构建）
```

## 3. 数据模式（真实接口 / 演示数据）

| 模式 | 触发 | 行为 |
|---|---|---|
| 真实接口 | 默认 | 请求 `/api/v1/admin/*`（`credentials: include`），Cookie 失效自动跳登录 |
| 自动降级 | `VITE_MOCK_FALLBACK` 未设为 false | 后端不可达（网络错误 / 代理 5xx 空响应）时自动切到内置演示数据，顶部固定「演示数据」横幅 + 一次性错误提示；刷新页面可重试真实后端 |
| 强制演示 | `VITE_USE_MOCK=true` | 完全不出网，所有页面使用内存演示数据；审核、发布、编辑、缓存刷新等操作仅在本页内存生效（刷新重置） |

演示账号：

- 演示数据模式：`admin / admin123`
- 本地后端 `backend/run_dev.ps1`：`admin / Admin-123456`（仅在 localhost/127.0.0.1 登录页显示提示）
- 生产环境不展示任何默认密码提示（仅 `VITE_USE_MOCK=true` 时展示演示账号）。

强制演示数据构建/验收方式：

```powershell
$env:VITE_USE_MOCK='true'; & $node $pnpm build
# 或用 ui-check 对 dev/preview 环境验证：CHECK_MUTATE=1 可验证 AI 审核通过写入流程
```

## 4. 环境变量

见 `.env.example`：

| 变量 | 默认 | 说明 |
|---|---|---|
| `VITE_USE_MOCK` | `false` | 强制演示数据 |
| `VITE_MOCK_FALLBACK` | `true` | 接口失败自动降级演示数据 |
| `VITE_API_BASE` | `/api/v1/admin` | 管理接口前缀 |
| `VITE_PROXY_TARGET` | `http://127.0.0.1:8000` | dev/preview 代理目标 |
| `VITE_BASE` | `/` | 部署子路径（`/admin/` 时设置） |
| `VITE_LEGACY_DASHBOARD_URL` | 空 | 旧看板 iframe 地址；留空显示配置说明 |
| `VITE_REQUEST_TIMEOUT` | `20000` | 请求超时（ms） |

## 5. 页面与路由

| 路由 | 页面 | 主要功能 / 接口 |
|---|---|---|
| `/login` | `Login.vue` | 登录（`POST /auth/login`）、失败中文提示、本地演示账号提示、后端可达性检测 |
| `/` | `Dashboard.vue` | KPI（总请求量/今日搜索/缓存命中率/AI 兜底）、来源分布饼图、热门搜索 TOP20、异常统计、响应耗时（平均/P50/P95/慢查询列表/阈值）、在线客户端与 APP/离线库版本分布、近 7 天趋势、时间筛选（今日/本周/自选）、日志 CSV 导出、告警条；`GET /monitor/overview`、`/monitor/export.csv` |
| `/ai-review` | `AiReview.vue` | 状态/品牌/关键词/时间筛选、分页表格、详情抽屉（原始查询/模型/耗时/token/AI 原文 JSON/校验告警）、可编辑故障说明/原因/步骤/配件/安全提示/置信度、通过（写正式库+缓存失效）、驳回、批量通过；`/ai-records*` |
| `/fault-cards` | `FaultCards.vue` | 搜索/新建/编辑/发布/归档/CSV 导入/导出，来源与审核状态；`/fault-cards*` |
| `/offline` | `OfflineLibrary.vue` | 版本列表（draft/published/archived）、构建新版本、发布/归档、manifest 查看（分块 MD5/SHA256/签名）、在线客户端与 APP/离线库版本分布、设备明细（device_id/APP 版本/离线库版本/最后在线/IP/错误）、发布说明；`/offline/*` |
| `/logs` | `SearchLogs.vue` | 来源/成功/关键词/时间筛选、分页表格、行展开详情、按条件导出 CSV；`GET /monitor/logs`、`/monitor/export.csv` |
| `/cache` | `CacheManage.vue` | 命中率/键数/内存/TTL 策略、按查询词/品牌/机型失效、全量刷新、脱敏键列表；`/cache/*` |
| `/settings` | `Settings.vue` | 慢查询阈值、日志保留天数、AI 失败率/慢请求/兜底突增告警阈值表单（`GET/PUT /settings`）、依赖健康、环境变量覆盖说明 |
| `/legacy` | `LegacyAdmin.vue` | 旧看板 iframe / 新窗口打开、`VITE_LEGACY_DASHBOARD_URL` 配置说明、旧后台代理 503 配置提示（`LEGACY_ADMIN_*`）、兼容代理接口清单 |

## 6. 组件

`src/components/`：

- `PageHeader.vue` — 页面标题/副标题/操作区
- `StatCard.vue` — KPI 卡片（左侧强调色、delta、sub）
- `CssPieChart.vue` — conic-gradient 环形图 + 图例/百分比
- `SvgBarChart.vue` — 手写 SVG 横向条形榜（TOP20）
- `SvgLineChart.vue` — 手写 SVG 折线/面积趋势图（多序列、网格、原生 tooltip）
- `StackedBar.vue` — 手写 SVG 堆叠条（版本分布）
- `AlertBar.vue` — 告警条（error/warning/info/success + 当前值/阈值）
- `MockBanner.vue` — 演示数据横幅
- `EmptyState.vue` — 空态 / 「后端未启动」提示 + 重试
- `SourceTag.vue` / `StatusTag.vue` — 来源 / 状态徽标
- `JsonBlock.vue` — JSON 展示 + 复制（AI 原文、manifest 等）

布局：`src/layout/AdminLayout.vue`（固定深色侧边栏 + 吸顶顶栏：服务健康轮询、管理员下拉、退出登录、演示数据标识）。

## 7. 目录结构

```text
admin-web/
├─ package.json / pnpm-lock.yaml / pnpm-workspace.yaml / .npmrc
├─ vite.config.js            # /api → 8000 代理、base 可配、build outDir 可配（VITE_OUT_DIR）
├─ index.html
├─ .env.example
├─ scripts/
│  ├─ ui-check.mjs           # 无头 Edge CDP 页面/交互冒烟检查
│  └─ error-state-check.mjs  # 后端不可达错误态验收
├─ dist/                     # pnpm build 产物（提交时按需忽略）
└─ src/
   ├─ main.js / App.vue
   ├─ router/index.js        # 9 条路由 + 登录守卫/会话恢复
   ├─ stores/app.js          # pinia：管理员 + mock/健康状态
   ├─ styles/theme.css       # 旧看板 token + Element Plus 主色覆盖 + 通用卡片/表格
   ├─ layout/AdminLayout.vue
   ├─ api/
   │  ├─ client.js           # 统一 fetch：credentials/include、X-Request-Id、401、错误提示、超时、mock 降级、blob 导出
   │  ├─ errors.js
   │  ├─ auth.js / monitor.js / aiReview.js / faultCards.js / offline.js / logs.js / cache.js / settings.js / legacy.js
   │  ├─ mockData.js         # 内置演示数据生成（确定性、含告警窗口数据）
   │  └─ mock/index.js       # 演示 API（与 /api/v1/admin 契约同形）
   ├─ utils/format.js        # 日期/数字/百分比/字节/CSV/下载/字段提取
   ├─ utils/normalize.js     # 接口响应宽容适配（字段缺失/别名/数组或对象）
   ├─ components/            # 见上
   └─ views/                 # 9 个页面（含 Login）
```

## 8. API 层行为

- 基础路径 `/api/v1/admin`（`VITE_API_BASE`），`credentials: 'include'`（HttpOnly Cookie）。
- 每个请求带 `X-Request-Id: adm_<uuid>`，错误提示使用后端 `{ok:false,error,code,request_id}` 的 `error`。
- 401：清除本地管理员并跳 `/login?redirect=...`；登录接口 401 不跳转、显示后端原文（如「用户名或密码错误」）。
- 400/403/409/422/429/5xx：`ElMessage` 中文错误；5xx 且响应非结构化（本地无后端时 Vite 代理返回的 500 空响应）触发演示数据降级。
- 支持 JSON、multipart（CSV 导入）与 blob（CSV 导出，UTF-8 BOM 由后端提供）。
- 所有响应交给 `src/utils/normalize.js` 归一化，缺失字段不导致白屏。

## 9. 与 docs/02 契约的对齐 / 需要后端注意的点

| 项 | 对齐情况 |
|---|---|
| `/monitor/overview` | 使用 `kpis/source_distribution/top_queries/anomalies/latency/clients/trend/alerts`；`range` 兼容字符串或对象，`from/to` 兼容顶层；慢查询总数优先 `latency.slow_count`（后端已补） |
| 分页响应 | 统一兼容 `{items,total,page,page_size}`，同时兼容数组、`list/data/records`、`count/total_count` |
| `/offline/versions` | 兼容裸数组与 `{items}`；字段用 docs/03 命名 |
| `/offline/stats` | 兼容 `total_devices` 与 `total_clients`、`window_minutes` |
| `/offline/versions/{id}/manifest` | `{ok,manifest}` 或裸 manifest；`chunks[].size_bytes` 兼容 `size`；`deletes` 为 public_id 数组时展示数量并保留 raw |
| `/settings` | 兼容扁平 `{ok,slow_query_threshold_ms,...}` 与 `{ok,settings:{...}}`；TTL 字段兼容 `cache_ttl_*_seconds` 与 `cache_ttl_*` |
| `/cache/stats`、`/cache/keys` | `memory_used` 为 `"n/a"` 时显示 0；键支持 `{key,ttl}` 或字符串、`count`/`total` |
| `/health` | 兼容 `{ok,status,dependencies:{postgres/redis/legacy/ai}}`；`degraded`、`not_configured`、`disabled` 分别展示 |
| `/legacy/*` | 503 `dependency_unavailable` 时展示 `LEGACY_ADMIN_*` 配置提示，不影响新功能 |
| 认证 | `POST /auth/login` → `{ok,user}` + Set-Cookie；`GET /auth/me`；`POST /auth/logout` |
| CSV | `/monitor/export.csv`、`/fault-cards/export.csv` 以 blob 下载，后端需返回 UTF-8 BOM |
| 导入 | `POST /fault-cards/import` 使用 multipart 字段名 **`file`**（已与后端确认） |

如后端字段调整，优先改 `src/utils/normalize.js`；页面层无需改动。

## 10. 验收记录（2026-12-02）

- `pnpm install`：成功（56 个包；`pnpm-workspace.yaml` 允许 esbuild/vue-demi 构建脚本）。
- `pnpm build`：成功，默认 base `/` 产物 `dist/`：38 个文件、**1.75 MB**；主 JS
  `index-D-Poqvnr.js` 1,271.55 kB（gzip 413.17 kB），主 CSS 372.44 kB（gzip 51 kB）。
- `VITE_BASE=/admin/` + `VITE_OUT_DIR=dist-admin`：成功，`dist-admin/` 38 个文件、**1.75 MB**，
  `index.html` 引用 `/admin/assets/*`，可直接用于 `deploy/nginx` 的 `/admin/` 子路径。
- **真实后端联调**（`backend/run_dev.ps1` + `pnpm preview`，账号 `admin / Admin-123456`）：
  - 登录成功；8 个路由页面全部加载，`path/activeNav` 正确，1366 宽无横向溢出；
  - **0 JS 异常、0 console warning**；控制台仅 1 条预期网络日志（`/legacy/dashboard` 503，未配置 LEGACY_ADMIN_*）；
  - AI 详情抽屉、新建故障卡弹窗、离线 manifest 弹窗、系统设置保存（PUT）均通过；
  - 截图与报告：`.ui-check/`（`report.json`、`*-full.png`）。
- **强制演示数据构建**（`VITE_USE_MOCK=true`）：
  - 8 页 + 4 交互全部通过；**0 网络错误、0 JS 错误**；
  - 额外验证「AI 审核通过」：成功写入正式库、提示缓存失效键数、待审核计数递减；截图 `interaction-ai-review-approve.png`。
- **后端不可达 + 关闭自动降级**（`VITE_MOCK_FALLBACK=false`）：
  - 登录失败显示「无法连接后端服务」；
  - 已登录态观测面板显示「后端未启动或观测接口不可用」空态，顶栏状态「后端未连接」；
  - 报告：`.ui-check/error-state-report.json`。

### 已知限制 / 后续优化

1. Element Plus 全量引入导致主 chunk 约 1.27 MB；如部署带宽敏感，可改为按需引入（`unplugin-vue-components`）拆分。
2. 旧看板 iframe 可能被旧页面 `X-Frame-Options / CSP` 阻止，页面已提供「新窗口打开」兜底；地址来自构建期 `VITE_LEGACY_DASHBOARD_URL`。
3. 旧后台代理（用户/公告/活跃）本版本仅在「旧后台兼容」页展示状态与接口清单，未逐项重做旧管理 UI（旧 Web 原页面继续可用）。
4. 演示数据为内存态：审核/发布/设置等操作刷新后重置；真实后端下持久化。
5. 本运行时未内置 npm；README 同时给出 `pnpm` 与 `npm run dev` 等价命令，实际以 pnpm 验证。
