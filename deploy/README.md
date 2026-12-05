# deploy · 部署文件说明

| 文件 | 用途 |
|---|---|
| `docker-compose.yml` | PostgreSQL(pgvector) + Redis(LRU) + FastAPI + Nginx 编排 |
| `nginx/Dockerfile` | 多阶段构建：Node 构建 Vue 后台 → Nginx 托管 + 反代 |
| `nginx/conf.d/default.conf` | `/admin/` 静态、`/api/v1|v2/` 转 FastAPI、压缩、限流、健康检查 |
| `postgres/init/001_schema.sql` | 新业务表（幂等初始化） |
| `scripts/healthcheck.sh` | 宿主机健康检查（cron/监控） |
| `scripts/backup.sh` | PG 备份并清理 30 天前备份 |

使用步骤见 `../docs/09-部署手册.md`。`.env` 从根目录 `.env.example` 复制，**禁止提交真实 `.env`**。
