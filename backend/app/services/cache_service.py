"""Redis 缓存服务：键规范、TTL 策略、命中统计、按 query/品牌/机型/代码失效。

- 命中缓存存完整响应副本（docs/02：旧字段与首次计算完全一致）。
- 写缓存时把元数据写入索引 hash（供按条件失效），索引不设过期（随键删除清理）。
- Redis 故障 fail-open：读写失败不阻塞主流程，仅记录 degraded。
"""

from __future__ import annotations

import json
from typing import Any

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.metrics import Metrics
from app.core.security import canonical_json
from app.core.utils import normalize_code, normalize_query_key, sha256_hex, utcnow

logger = get_logger("cache")

INDEX_SUFFIX = "cache:index"
STAT_HITS = "cache:stat:hits"
STAT_MISSES = "cache:stat:misses"

TTL_STABLE = "stable"
TTL_AI = "ai"
TTL_NEGATIVE = "negative"


class CacheService:
    """搜索缓存（Redis）。"""

    def __init__(self, settings: Settings, redis_client: Any, metrics: Metrics | None = None) -> None:
        self.settings = settings
        self.redis = redis_client
        self.metrics = metrics
        self.degraded = False
        self.last_error = ""

    # ------------------------------------------------------------------ 属性/键
    @property
    def enabled(self) -> bool:
        return bool(self.settings.CACHE_ENABLED and self.redis is not None)

    @property
    def index_key(self) -> str:
        return f"{self.settings.CACHE_KEY_PREFIX}{INDEX_SUFFIX}"

    def key_for_search(self, query: str, limit: int, library_version: str = "") -> str:
        """搜索缓存键：规范化查询 + limit + 数据版本（避免库更新后稳定缓存长期不失效）。"""
        basis = f"{normalize_query_key(query)}|{int(limit)}"
        if library_version:
            basis = f"{basis}|lib:{library_version}"
        digest = sha256_hex(basis)
        suffix = f":{int(limit)}"
        if library_version:
            suffix = f"{suffix}:{library_version}"
        return f"{self.settings.CACHE_KEY_PREFIX}search:{digest}{suffix}"

    def ttl_for(self, kind: str, overrides: dict[str, int] | None = None) -> int:
        overrides = overrides or {}
        if kind == TTL_AI:
            return int(overrides.get("cache_ttl_ai_seconds", self.settings.CACHE_TTL_AI))
        if kind == TTL_NEGATIVE:
            return int(overrides.get("cache_ttl_negative_seconds", self.settings.CACHE_TTL_NEGATIVE))
        return int(overrides.get("cache_ttl_stable_seconds", self.settings.CACHE_TTL_STABLE))

    # ------------------------------------------------------------------ 底层读写
    async def get_json(self, key: str) -> tuple[Any | None, int]:
        """返回 (value, 剩余 TTL 秒)；未命中/异常返回 (None, 0)。

        性能：GET + TTL + 命中计数用一次 pipeline 往返（原来 3 次 RTT）。
        计数修正：pipeline 里先 +hit，未命中时用一次 pipeline 回滚 -hit/+miss。
        """
        if not self.enabled:
            return None, 0
        hit_key = f"{self.settings.CACHE_KEY_PREFIX}{STAT_HITS}"
        miss_key = f"{self.settings.CACHE_KEY_PREFIX}{STAT_MISSES}"
        try:
            async with self.redis.pipeline(transaction=False) as pipe:
                pipe.get(key)
                pipe.ttl(key)
                pipe.incr(hit_key)
                raw, ttl, _hits = await pipe.execute()
        except Exception as exc:  # noqa: BLE001
            self.degraded = True
            self.last_error = str(exc)[:200]
            logger.warning("缓存读取失败（降级）：%s", exc)
            return None, 0
        if raw is None:
            await self._correct_miss(hit_key, miss_key)
            return None, 0
        try:
            value = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
        except Exception:  # noqa: BLE001
            value = None
        if value is None:
            await self._correct_miss(hit_key, miss_key)
            return None, 0
        self.metrics and self.metrics.inc("cache_hits_total")
        return value, max(0, int(ttl or 0))

    async def _correct_miss(self, hit_key: str, miss_key: str) -> None:
        """命中计数回滚（pipeline 已 +1 hit），并累计 miss；失败不影响主流程。"""
        self.metrics and self.metrics.inc("cache_misses_total")
        try:
            async with self.redis.pipeline(transaction=False) as pipe:
                pipe.decr(hit_key)
                pipe.incr(miss_key)
                await pipe.execute()
        except Exception:  # noqa: BLE001
            pass

    async def set_json(
        self,
        key: str,
        value: Any,
        *,
        ttl_seconds: int,
        meta: dict[str, Any] | None = None,
    ) -> bool:
        """写入完整响应副本；meta 用于后续按条件失效。"""
        if not self.enabled or ttl_seconds <= 0:
            return False
        try:
            payload = canonical_json(value)
            await self.redis.set(key, payload, ex=int(ttl_seconds))
            if meta is not None:
                record = dict(meta)
                record["created_at"] = utcnow().isoformat()
                await self.redis.hset(self.index_key, key, canonical_json(record))
            return True
        except Exception as exc:  # noqa: BLE001
            self.degraded = True
            self.last_error = str(exc)[:200]
            logger.warning("缓存写入失败（降级）：%s", exc)
            return False

    async def incr_hit(self) -> None:
        self.metrics and self.metrics.inc("cache_hits_total")
        if not self.enabled:
            return
        try:
            await self.redis.incr(f"{self.settings.CACHE_KEY_PREFIX}{STAT_HITS}")
        except Exception:  # noqa: BLE001
            pass

    async def incr_miss(self) -> None:
        self.metrics and self.metrics.inc("cache_misses_total")
        if not self.enabled:
            return
        try:
            await self.redis.incr(f"{self.settings.CACHE_KEY_PREFIX}{STAT_MISSES}")
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 失效
    async def delete(self, keys: list[str]) -> int:
        if not self.enabled or not keys:
            return 0
        try:
            async with self.redis.pipeline(transaction=False) as pipe:
                for key in keys:
                    pipe.delete(key)
                await pipe.execute()
            return len(keys)
        except Exception as exc:  # noqa: BLE001
            self.degraded = True
            logger.warning("缓存删除失败（降级）：%s", exc)
            return 0

    async def invalidate(
        self,
        *,
        query: str | None = None,
        brand: str | None = None,
        model: str | None = None,
        code: str | None = None,
    ) -> list[str]:
        """按规范化 query/brand/model/code 删除相关缓存键，返回被删键列表。"""
        return await self.invalidate_many([{"query": query, "brand": brand, "model": model, "code": code}])

    async def invalidate_many(self, specs: list[dict[str, Any]]) -> list[str]:
        """批量失效（新增）：一次 hgetall + 一次 pipeline，供批量审核/批量改库使用。"""
        if not self.enabled or not specs:
            return []
        normalized: list[tuple[str, str, str, str]] = []
        for spec in specs:
            query_key = normalize_query_key(spec.get("query")) if spec.get("query") else ""
            brand_key = str(spec.get("brand") or "").strip().casefold()
            model_key = str(spec.get("model") or "").strip().casefold()
            code_key = normalize_code(spec.get("code")) if spec.get("code") else ""
            if any([query_key, brand_key, model_key, code_key]):
                normalized.append((query_key, brand_key, model_key, code_key))
        if not normalized:
            return []
        try:
            index = await self.redis.hgetall(self.index_key) or {}
            targets: list[str] = []
            for key, raw_meta in index.items():
                try:
                    meta = json.loads(raw_meta)
                except Exception:  # noqa: BLE001
                    continue
                meta_query = str(meta.get("query") or "")
                meta_brand = str(meta.get("brand") or "").casefold()
                meta_model = str(meta.get("model") or "").casefold()
                meta_code = str(meta.get("code") or "")
                matched = False
                for query_key, brand_key, model_key, code_key in normalized:
                    if query_key and (meta_query == query_key or query_key in meta_query):
                        matched = True
                    if brand_key and meta_brand and meta_brand == brand_key:
                        matched = True
                    if model_key and meta_model and meta_model == model_key:
                        matched = True
                    if code_key and meta_code and normalize_code(meta_code) == code_key:
                        matched = True
                    if matched:
                        break
                if matched:
                    targets.append(key)
            if not targets:
                return []
            async with self.redis.pipeline(transaction=False) as pipe:
                for key in targets:
                    pipe.delete(key)
                pipe.hdel(self.index_key, *targets)
                await pipe.execute()
            logger.info("缓存失效 keys=%s", len(targets))
            return targets
        except Exception as exc:  # noqa: BLE001
            self.degraded = True
            logger.warning("缓存失效失败（降级）：%s", exc)
            return []

    async def clear(self) -> list[str]:
        """清空搜索缓存（管理端 cache/refresh all=true）。"""
        if not self.enabled:
            return []
        try:
            keys = [key async for key in self.redis.scan_iter(match=f"{self.settings.CACHE_KEY_PREFIX}search:*")]
            if keys:
                await self.redis.delete(*keys)
            await self.redis.delete(self.index_key)
            return keys
        except Exception as exc:  # noqa: BLE001
            self.degraded = True
            logger.warning("清空缓存失败（降级）：%s", exc)
            return []

    async def prune_index(self, *, chunk_size: int = 500) -> int:
        """新增：清理索引 hash 中已随 TTL 过期的条目，防止只增不减（B5）。

        由后台清理 worker 周期调用；Redis 故障时静默降级，不影响主流程。
        """
        if not self.enabled:
            return 0
        try:
            index = await self.redis.hgetall(self.index_key) or {}
            if not index:
                return 0
            keys = list(index.keys())
            dead: list[str] = []
            for start in range(0, len(keys), chunk_size):
                batch = keys[start : start + chunk_size]
                async with self.redis.pipeline(transaction=False) as pipe:
                    for key in batch:
                        pipe.exists(key)
                    exists = await pipe.execute()
                dead.extend(key for key, alive in zip(batch, exists) if not alive)
            if dead:
                async with self.redis.pipeline(transaction=False) as pipe:
                    pipe.hdel(self.index_key, *dead)
                    await pipe.execute()
                logger.info("缓存索引清理 dead=%s 剩余=%s", len(dead), len(keys) - len(dead))
            return len(dead)
        except Exception as exc:  # noqa: BLE001
            self.degraded = True
            logger.warning("缓存索引清理失败（降级）：%s", exc)
            return 0

    # ------------------------------------------------------------------ 查询/统计
    async def keys(self, pattern: str = "", limit: int = 200) -> list[dict[str, Any]]:
        """查看缓存键（默认为搜索缓存键；支持 pattern 自定义；最多 200 条）。"""
        if not self.enabled:
            return []
        if pattern:
            match = pattern if pattern.startswith(self.settings.CACHE_KEY_PREFIX) else f"{self.settings.CACHE_KEY_PREFIX}{pattern}"
            if "*" not in match:
                match = f"{match}*"
        else:
            match = f"{self.settings.CACHE_KEY_PREFIX}search:*"
        result: list[dict[str, Any]] = []
        try:
            async for key in self.redis.scan_iter(match=match, count=max(100, limit * 4)):
                if key.endswith(INDEX_SUFFIX) or "cache:stat:" in key:
                    continue
                try:
                    ttl = int(await self.redis.ttl(key) or 0)
                except Exception:  # noqa: BLE001
                    ttl = 0
                result.append({"key": key, "ttl": ttl})
                if len(result) >= limit:
                    break
        except Exception as exc:  # noqa: BLE001
            self.degraded = True
            logger.warning("列举缓存键失败（降级）：%s", exc)
        return result

    async def stats(self) -> dict[str, Any]:
        """缓存统计（hits/misses/hit_rate/keys/memory_used/ttl_policy）。"""
        hits = misses = keys = 0
        memory_used: Any = "n/a"
        if self.enabled:
            try:
                hits = int(await self.redis.get(f"{self.settings.CACHE_KEY_PREFIX}{STAT_HITS}") or 0)
                misses = int(await self.redis.get(f"{self.settings.CACHE_KEY_PREFIX}{STAT_MISSES}") or 0)
                keys = int(await self.redis.dbsize())
                try:
                    info = await self.redis.info("memory")
                    memory_used = info.get("used_memory_human", "n/a") if isinstance(info, dict) else "n/a"
                except Exception:  # noqa: BLE001
                    memory_used = "n/a"
            except Exception as exc:  # noqa: BLE001
                self.degraded = True
                logger.warning("缓存统计失败（降级）：%s", exc)
        total = hits + misses
        return {
            "hits": hits,
            "misses": misses,
            "hit_rate": round(hits / total, 4) if total else 0.0,
            "keys": keys,
            "memory_used": memory_used,
            "ttl_policy": {
                "stable": int(self.settings.CACHE_TTL_STABLE),
                "ai": int(self.settings.CACHE_TTL_AI),
                "negative": int(self.settings.CACHE_TTL_NEGATIVE),
            },
            "enabled": self.enabled,
            "degraded": self.degraded,
        }
