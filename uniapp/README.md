# 印维通 UniApp 客户端 2.0（uniapp/）

> 本目录是需求书「新 UniApp 客户端」的完整工程，**只写 `uniapp/`，不改旧系统、不改其它目录**。
> 核心：**本地 SQLite 优先**检索 + 离线库增量同步 + 设备 Token 鉴权 + 埋点上报。

---

## 1. 快速开始

环境要求：Node.js ≥ 22（本机使用 Node 24.21.0）、pnpm 11。

```bash
cd uniapp
pnpm install                 # 首次安装依赖
pnpm run dev:h5              # H5 开发预览（浏览器打开终端提示的地址）
pnpm run build:h5            # H5 生产构建 -> dist/build/h5
pnpm run build:app           # 生成 APP-PLUS 资源 -> dist/build/app（供 HBuilderX 打包）
node --test tests            # Node 24 内置 node:sqlite 单元测试（31 条）
```

本机验证命令（Node/pnpm 不在 PATH 时）：

```powershell
$node='node'
$pnpm='pnpm'
$env:PATH = (Split-Path $node) + ';' + $env:PATH
cd uniapp
& $node --test tests
& $node $pnpm run build:h5
& $node $pnpm run build:app
```

H5 与 APP 的差异（条件编译）：

| 能力 | APP-PLUS（正式发布路径） | H5（仅预览/回归） |
|---|---|---|
| 本地故障库 | `plus.sqlite`（WAL + 普通索引 + FTS5，不可用降级 LIKE，损坏自动重建） | IndexedDB + 内存适配器（无 FTS，页面可预览） |
| 离线包分块缓存 | `_doc/` 文件缓存（分块级断点续传） | 内存 Map |
| 平台代码 | `// #ifdef APP-PLUS` 保留 | H5 构建会裁剪 `plus.*` 代码（已验证产物中无 `plus.sqlite`） |

---

## 2. 目录与模块

```text
uniapp/
├─ package.json / vite.config.js / index.html / pnpm-workspace.yaml / .npmrc
├─ src/
│  ├─ App.vue                  # 启动：初始化本地库 → 上报版本 → 每日自动更新 → 埋点定时上报
│  ├─ main.js / pages.json / manifest.json / uni.scss / config.js
│  ├─ pages/
│  │  ├─ index/index.vue       # 搜索页：品牌快捷、常用机型、最近查询、离线状态条、版本/更新入口
│  │  ├─ result/result.vue     # 结果页：只渲染 fault_card 三类信息 + 来源标识 + AI 待审核提示
│  │  ├─ history/history.vue   # 本地搜索历史（storage，最多 50 条）
│  │  └─ settings/settings.vue # 账号登录、离线库更新（自动/手动/进度/版本/重建）、埋点、服务地址、关于
│  ├─ components/ResultCard.vue# 故障说明 / 排查步骤 / 配件信息 / safety_notes / 来源 / AI 待审核
│  └─ utils/
│     ├─ config 相关：config.js
│     ├─ sqlite-core.js        # 平台无关：SQL 常量、DDL、归一化、FTS 词构造、检索打分、增量计划、行↔对象、runner 执行层
│     ├─ sqlite.js             # 平台适配：plus.sqlite（APP）/ IndexedDB+内存（H5），损坏自动重建
│     ├─ sync.js               # 离线库同步：latest→manifest→HMAC→分块 MD5→gzip→JSONL→事务应用→report
│     ├─ chunk-cache.js        # 分块缓存（断点续传/重试复用，APP 写 _doc，H5 内存）
│     ├─ md5.js                # 纯 JS MD5（RFC 1321，附测试向量）
│     ├─ sha256.js             # 纯 JS SHA-256 + HMAC-SHA256
│     ├─ offline-verify.js     # canonical JSON + manifest HMAC 校验 + 分块 MD5 校验
│     ├─ api.js                # /api/v2 封装：baseURL、设备 Token 自动注册/刷新、搜索/离线/上报、超时重试、错误归一
│     ├─ telemetry.js          # 本地埋点队列 + ≤100 条/批上报 + 失败保留
│     ├─ search-flow.js        # 搜索决策（纯函数、依赖注入）：本地命中不调远端，未命中才调远端
│     ├─ storage.js            # token/设备号/历史/常用机型/同步状态/设置（uni storage 封装）
│     └─ util.js               # 格式化、来源标签、错误信息等
├─ static/logo.svg
└─ tests/                      # node:test + node:sqlite（模拟 APP 端 SQL）
```

### 2.1 搜索业务顺序（需求书 ①）

1. 输入（`q` 去空白 1–150 字符，拒绝控制字符）→ `search-flow.performSearch`；
2. **先查本地 SQLite**：`code_key` 精确 → `brand/model` 匹配 → FTS5 → LIKE 模糊兜底 → 统一打分排序；
3. 本地命中 → **直接返回，不发起任何网络请求**（埋点 source=local 入队）；
4. 本地无命中 → 调用 `POST /api/v2/search`（设备 Token）；
5. 网络失败/离线 → 返回明确中文提示「本地库未收录该故障，当前网络不可用…」，**不回退旧接口**；
6. 远端结果只读取 `fault_card`，**不展示** `results[]` 手册列表、匹配条数、预览链接。

### 2.2 离线库同步（需求书 ④）

```text
启动/手动
  → GET /api/v2/offline/latest?current_version=...
  → 版本单调校验（禁止降级；同版本仅服务端 required 时允许修复重装）
  → GET /api/v2/offline/manifest/{version}
  → verifyManifestSignature(manifest, OFFLINE_VERIFY_KEY)（HMAC-SHA256 + canonical JSON）
  → base_version 是否等于本地版本：相等走增量，否则必须全量（base_version 为空或 update_type=full）
  → 逐块 GET /api/v2/offline/chunk/{version}/{seq}（失败重试 3 次；已校验分块从缓存复用）
  → 每块 MD5 校验（manifest.chunks[].md5）
  → gunzip（fflate）→ UTF-8 → 逐行 JSON 解析
  → buildApplyPlan → SQLite 事务：写 stage 临时表 → upsert/delete → FTS 同步 → meta.offline_version → COMMIT
     （任何失败 ROLLBACK，旧库旧版本保持不变；写 sync_log 记录原因）
  → POST /api/v2/offline/report 上报版本（失败不影响本地更新）
```

进度事件通过 `onSyncProgress(fn)` 订阅（也 `uni.$emit('ywt:sync-progress')`），phase：`checking / manifest / download / verify / apply / done / error`，页面显示百分比与阶段文案。

---

## 3. 配置

`src/config.js` 内置默认值，**全部可用 Vite 环境变量覆盖**（建议 `.env.local`，不提交仓库）：

| 变量 | 说明 | 默认 |
|---|---|---|
| `VITE_API_BASE_URL` | 后端 FastAPI 地址（`/api/v2/*`） | `https://manual-api.example.com`（部署时必改） |
| `VITE_APP_KEY` | 设备注册 `X-App-Key`（与后端 `APP_API_KEY` 一致） | `dev-app-key-please-replace` |
| `VITE_OFFLINE_VERIFY_KEY` | 离线包 manifest HMAC 校验共享密钥（与后端 `OFFLINE_SIGN_KEY` **必须一致**） | `dev-offline-verify-key-please-replace` |

> `OFFLINE_VERIFY_KEY` 是**共享密钥**：用于发现网络篡改/传输损坏/分块错位，不是证书体系；APK 可被逆向取得该密钥，
> 数据可信的根仍是服务端审核流程。更换密钥需要 App 发版与后端同步（见 docs/08 第 10 节）。

设置页提供「服务地址」临时覆盖（调试用，修改后会清除设备 Token 并重新注册），便于 H5 预览连接本地 FastAPI。

---

## 4. 与后端契约对接要点（需后端同学确认）

1. **manifest canonical JSON 规则**（客户端 `src/utils/offline-verify.js` 实现，后端加签必须一致）：
   - 递归按 key 字典序排序；数组保持原序；无空白（`,`/`:` 分隔）；UTF-8；不转义非 ASCII；
   - 等价 Python：`json.dumps(manifest_without_signature, sort_keys=True, ensure_ascii=False, separators=(",", ":"))`；
   - `signature = HMAC-SHA256(OFFLINE_SIGN_KEY, canonical_json(manifest_without_signature))`，小写 hex。
2. `GET /api/v2/offline/latest` 客户端读取：`latest.{version,base_version,md5,sha256,size,chunk_count,published_at}`、
   `update_available`、`update_type`、`min_supported_version`；`required`/`update_required` 可选（用于强制更新提示）。
3. `GET /api/v2/offline/manifest/{version}` 至少包含：`version`（必须等于 latest.version）、`base_version`（空=全量）、
   `chunks[{seq,md5,sha256,size}]`（seq 从 0 连续）、`deletes[]`（id 数组）、`chunk_count`、`size`、`signature`。
4. **分块内容**：gzip 压缩的 JSONL（UTF-8），每行一张故障卡（字段同搜索响应 `fault_card`）；客户端按 `seq` 升序全部解压合并。
   增量包 = 本次新增/修改的卡（客户端统一 upsert）+ manifest.deletes 删除；全量包 = 全量卡（base_version 为空或 update_type=full）。
   全量应用时客户端会删除不在包内的旧卡。
5. 分块下载接口需要返回 `Content-MD5`（可选）、`ETag`、`Accept-Ranges`；客户端目前按整块下载 + 每块重试 + 本地分块缓存复用（分块级断点续传）。
6. 搜索响应：客户端**只消费** `fault_card`（含 `review_status`/`source`/`safety_notes`）与 `source`；`results[]/count/analysis` 一律忽略。
   `source=ai_failed` 时 `fault_card` 为空占位，客户端显示「暂无相关资料」。
7. 鉴权：`POST /api/v2/auth/device`（Header `X-App-Key`）→ 设备 Token；`POST /api/v2/auth/login` 用旧账号密码换同一套 Token；
   Token 过期前 60s 自动刷新（`/api/v2/auth/refresh`），失败自动重新注册设备。
8. 埋点：`POST /api/v2/telemetry {events:[...]}` ≤100 条/批；事件字段 `type/source/query/elapsed_ms/success/created_at/app_version/offline_version/platform/device_id`；
   请求头统一携带 `X-Device-Id`、`X-App-Version`、`X-Offline-Version`、`X-Request-Id`。

---

## 5. 测试

```bash
node --test tests
```

当前覆盖（Node 24 `node:sqlite` 模拟 APP 端 SQL，SQL 全部来自 `sqlite-core` 常量）：

- `sqlite-schema.test.mjs`：PRAGMA（WAL/synchronous/busy_timeout）、表/索引/FTS5 创建、批量插入、FTS 查询、幂等应用；
- `local-search.test.mjs`：品牌+机型命中、代码归一化（`E-030`/`E 030`/`e030`）、中文模糊检索、FTS 不可用降级 LIKE、limit、行↔对象字段；
- `incremental-apply.test.mjs`：增量 add/update/delete、meta.version、全量替换、**失败回滚保留旧版本**、版本单调校验、计划去重；
- `md5.test.mjs`：RFC 1321 全部测试向量、UTF-8（中文/emoji）、二进制分块、分块校验大小写归一；
- `manifest-signature.test.mjs`：canonical JSON、Node `crypto` 独立加签/客户端验签一致、篡改 chunk/版本/deletes 全部失败；
- `search-flow.test.mjs`：本地命中→远端调用次数 0（fake api 断言）；未命中→调用 1 次；网络失败提示；ai_failed；AI 待审核；入参校验。

> `tests/index.js` 是为了兼容 `node --test tests`（Node 24 不再自动展开目录参数）而引入的测试入口。

---

## 6. APK 打包步骤（HBuilderX，本机未安装 SDK，不执行）

前置：HBuilderX 4.x（含 App 真机运行/云打包插件）、DCloud 账号、Android 签名证书。

1. **导入工程**：HBuilderX → 文件 → 导入 → 从本地目录导入 → 选择 `uniapp/` 目录（不是 `src/`）。
2. **配置 AppID**：打开 `src/manifest.json` 可视化界面 → 基础配置 → 重新获取 AppID（当前占位 `__UNI__YWT2V0`）。
3. **检查 App 模块**：App 模块配置 → 勾选 **SQLite**（离线库依赖 `plus.sqlite`）；网络相关无需额外模块。
4. **权限**：manifest 已声明 INTERNET / ACCESS_NETWORK_STATE / ACCESS_WIFI_STATE / READ/WRITE_EXTERNAL_STORAGE。
   如需上架应用商店再按商店要求补充隐私政策与权限说明。
5. **应用信息**：应用名「印维通」、版本 2.0.0 / versionCode 200 已在 `src/manifest.json` 配好；图标需在 HBuilderX 中替换
   （本仓库只放了 `static/logo.svg` 预览用 logo，打包前请按平台要求提供 108/144/192/512 等 PNG 图标与启动图）。
6. **签名证书**：HBuilderX → 发行 → 原生 App-云打包 → Android → 使用自有证书（keystore），填写别名/密码；首次可用
   「使用 DCloud 老版证书」仅用于测试。
7. **打包**：发行 → 原生 App-云打包（或本地打包，需 Android SDK + 离线 SDK）；产物为 APK。
8. **冒烟验证**：安装后首启会创建 `_doc/ywt_offline.db` 并同步离线库；
   设置页可看版本/条数/同步进度；搜索一个离线库内代码确认「本地命中 · 未发网络请求」；
   关闭网络后搜索同一代码验证本地命中，搜索冷门代码验证「网络不可用」提示；
   改服务地址后确认设备重新注册。
9. **发版前检查**：`VITE_API_BASE_URL`、`VITE_APP_KEY`、`VITE_OFFLINE_VERIFY_KEY` 与后端环境一致（建议打包前在
   HBuilderX 里用「发行 → 制作应用 wgt 包」前先执行 `pnpm run build:app`，或直接在 HBuilderX 中「发行」由 HBuilderX 编译）。

---

## 7. 已知限制

1. **未产出 APK**：本机没有 HBuilderX/Android SDK，只验证到 `uni build -p app` 资源产物；APK 需按第 6 节打包。
2. **H5 适配器只是预览**：H5 无 `plus.sqlite`，用 IndexedDB + 内存检索替代，不包含 FTS5/事务增量语义；正式数据只在 APP 端。
3. **manifest 签名是共享密钥 HMAC**：不是非对称证书体系；密钥在 APK 内可被逆向，安全边界是防传输篡改/损坏，非防完整伪造。
4. **版本降级策略**：客户端**拒绝对离线库降级**；服务端 `required` 只允许同版本修复重装，避免服务端回滚导致客户端数据回退。
   如需真正降级，必须由后端发布一个更高版本号的数据集（推荐做法）。
5. **跨版本增量**：增量包要求 `manifest.base_version === 本地版本`；不一致时客户端会中止并提示等待全量包（不会用错误基线硬套）。
6. **分块级断点续传**：已完成校验的分块缓存在 `_doc/`（H5 为内存），重新同步时跳过；单个分块内部不支持 HTTP Range 断点（分块 512KB–2MB 内重试）。
7. **H5 预览默认 API 地址是占位域名**：不配置 `VITE_API_BASE_URL` 时联网查询会显示「网络不可用」，属预期。
8. 依赖版本锁定为 `@dcloudio/* 3.0.0-5030420261029002` + `vite 5.2.8` + `vue 3.4.21`（与 HBuilderX 5.34 编译版本对齐）；
   升级 uni-app 依赖需整体同步版本。
