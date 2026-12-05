# tests · 跨端验收说明

| 文件/目录 | 用途 |
|---|---|
| `smoke_api.py` | 真实环境（docker-compose）API 冒烟：健康、后台登录、监控、设备注册、搜索、fault_card、离线库、可选限流 |
| `../backend/tests/` | pytest 单元 + 集成（SQLite/fakeredis/MockTransport，无需 Docker） |
| `../uniapp/tests/` | Node `node --test`：本地 SQLite 检索、增量应用、MD5、签名 |
| `../docs/10-测试与联调用例.md` | 全场景矩阵 T01–T26 与手工联调步骤 |

运行冒烟（需先 `deploy/docker compose up -d`，并配置好 `.env`）：

```bash
python tests/smoke_api.py --base http://127.0.0.1:18000 \
  --admin-user admin --admin-pass '你的后台密码' --app-key "$APP_API_KEY"
```

注意：`--base` 指向 FastAPI（compose 默认 127.0.0.1:18000），也可指向 Nginx `http://127.0.0.1:8088`。
