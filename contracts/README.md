# contracts · 旧接口契约基线

这些文件是**线上旧系统真实返回**的只读样本，用于确保改造后旧字段零丢失、零修改。

| 文件 | 来源 | 用途 |
|---|---|---|
| `legacy_search_payload.json` | 旧服务 `data/ai_cache.db` 的 `search_cache` 真实缓存样本（query: `m1136 拆影器装`） | 契约测试 `scripts/verify_contract.py`、后端单测 |
| `legacy_disassembly_payload.json` | 旧服务拆装类查询真实返回 | 同上（若无该文件则跳过） |
| `legacy_manuals_schema.json` | 旧库 `manuals_v2.db` 的 `sqlite_master` 全量 schema（含列/索引） | ETL 映射、表结构核对 |

## 冻结规则

1. 旧 `/api/search` 返回的字段名、类型、含义不得变化；新系统只允许**追加**字段。
2. 适配器不得修改旧字段值（`elapsed_ms` 等动态字段在响应层可更新，但适配函数本身不改）。
3. 修改 `backend/app/services/compat_adapter.py` 后必须运行：

```bash
python scripts/verify_contract.py
```

4. 样本不得包含账号、密码、Key、手机号等敏感信息（当前样本为查询结果，无敏感字段）。
