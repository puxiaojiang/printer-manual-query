# 本地开发联调启动脚本（sqlite + 无 Redis/旧引擎/AI，种子演示数据）
# 用法（在任意目录）：
#   powershell -ExecutionPolicy Bypass -File C:\...\manual-query-v2\backend\run_dev.ps1
#   powershell -ExecutionPolicy Bypass -File ...\backend\run_dev.ps1 -Reset   # 重置演示数据
# 默认监听 127.0.0.1:8000（与 admin-web Vite 代理默认地址一致）
# 管理员账号：admin / Admin-123456
param(
    [switch]$Reset,
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
$backendDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $backendDir

# 1) 选择 Python 3.12 解释器：优先本机 DSH 运行时，其次 PATH 中的 python
$python = 'python'
if (-not (Test-Path $python)) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) { throw '未找到 Python 解释器，请先安装 Python 3.12 或修改脚本中的 $python 路径' }
    $python = $cmd.Source
}
Write-Host "[run_dev] Python: $python"

# 2) 开发环境变量（仅本地联调；切勿用于生产）
$env:APP_ENV = 'development'
$env:LOG_LEVEL = 'INFO'
$env:DATABASE_URL = 'sqlite+aiosqlite:///./data/dev.db'
$env:DB_ECHO = 'false'
$env:AUTO_CREATE_TABLES = 'true'

# 本地无 Redis：关闭缓存与限流（线上按真实 Redis 配置即可，代码本身 fail-open）
$env:CACHE_ENABLED = 'false'
$env:RATE_LIMIT_ENABLED = 'false'

# 以下密钥/密码仅为本地开发 Demo 占位，严禁用于生产；生产环境请通过环境变量重新生成（见 backend/README.md）
$env:AUTH_SECRET = 'dev-only-auth-secret-0123456789abcdef'
$env:APP_API_KEY = 'dev-app-key'
$env:ADMIN_BOOTSTRAP_USERNAME = 'admin'
$env:ADMIN_BOOTSTRAP_PASSWORD = 'ChangeMe-local-demo-only'
$env:ADMIN_PBKDF2_ITERATIONS = '50000'
$env:ADMIN_COOKIE_SECURE = 'false'
$env:APP_TOKEN_TTL_SECONDS = '604800'
$env:ADMIN_SESSION_TTL_SECONDS = '28800'

# 本地无旧引擎/AI：关闭对应链路（搜索会命中 PG 种子数据；未命中返回「暂无相关资料」）
$env:LEGACY_SEARCH_ENABLED = 'false'
$env:LEGACY_USERNAME = ''
$env:LEGACY_PASSWORD = ''
$env:LEGACY_ADMIN_USERNAME = ''
$env:LEGACY_ADMIN_PASSWORD = ''
$env:AI_ENABLED = 'false'
$env:AI_PRIMARY_BASE_URL = ''
$env:AI_PRIMARY_API_KEY = ''

# 离线库/导入/配件落本地 data 目录
$env:OFFLINE_SIGN_KEY = 'dev-only-offline-sign-key'
$env:OFFLINE_STORAGE_DIR = './data/offline'
$env:ADMIN_IMPORT_DIR = './data/imports'
$env:PARTS_STORAGE_DIR = './data/parts'
$env:OFFLINE_CHUNK_SIZE_BYTES = '262144'
$env:APP_MIN_SUPPORTED_VERSION = '1.7.0'
$env:APP_LATEST_VERSION = '2.0.0'

# 后台任务关闭（联调不需要定时清理）
$env:LOG_CLEANUP_ENABLED = 'false'
$env:WORKERS_ENABLED = 'false'

# CORS：admin-web Vite 开发地址
$env:CORS_ORIGINS = 'http://localhost:5173,http://127.0.0.1:5173'

# 3) 重置演示数据（可选）
if ($Reset -and (Test-Path (Join-Path $backendDir 'data'))) {
    Remove-Item -Recurse -Force (Join-Path $backendDir 'data')
    Write-Host '[run_dev] 已清理 data/ 演示数据'
}
New-Item -ItemType Directory -Force (Join-Path $backendDir 'data') | Out-Null

# 4) 写入演示种子数据（幂等：已有数据则跳过）
Write-Host '[run_dev] 准备演示数据（首次约 1-3 秒）...'
& $python -m scripts.dev_seed
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# 5) 启动服务（前台运行，Ctrl+C 停止）
Write-Host ''
Write-Host '============================================================'
Write-Host "  后端地址: http://127.0.0.1:$Port"
Write-Host '  管理后台登录: admin / Admin-123456'
Write-Host '  健康检查: /healthz  /readyz  /metrics'
Write-Host "  admin-web Vite 代理默认 http://127.0.0.1:8000（如改端口需同步 vite.config）"
Write-Host '============================================================'
Write-Host ''
& $python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
