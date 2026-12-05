"""FastAPI 应用工厂（分层组装、中间件、异常处理、启动/关闭、后台任务）。

启动顺序（lifespan）：
1) 日志 → 2) 数据库引擎/会话（create_all 幂等）→ 3) Redis（失败 fail-open）
4) 种子管理员（ADMIN_BOOTSTRAP_*）→ 5) 构造各 service → 6) 旧引擎登录（best effort）
7) 日志清理 worker（可关）→ yield → 关闭顺序相反。
"""

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import select

from app.api import health as health_api
from app.api.v1 import router as v1_router
from app.api.v2 import router as v2_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import get_logger, setup_logging
from app.core.metrics import Metrics
from app.core.rate_limit import RateLimiter
from app.core.security import hash_password
from app.db.models import AdminUser, SchemaMigration
from app.db.redis import close_redis, create_redis
from app.db.session import dispose_engine, init_db, make_engine, make_sessionmaker
from app.middleware.request_id import AccessLogMiddleware, RequestContextMiddleware
from app.services.ai.client import AIClient
from app.services.ai.service import AIService
from app.services.cache_service import CacheService
from app.services.fault_service import FaultService
from app.services.health_service import HealthService
from app.services.imports_service import ImportService
from app.services.legacy_client import LegacyClient
from app.services.monitor_service import MonitorService
from app.services.offline_service import OfflineService
from app.services.parts_service import PartsService
from app.services.review_service import ReviewService
from app.services.search_service import SearchContext, SearchService
from app.services.settings_service import SettingsService
from app.services.telemetry_service import TelemetryService
from app.workers.scheduler import CleanupScheduler

logger = get_logger("main")


async def seed_bootstrap(sessionmaker, settings: Settings) -> None:
    """首次启动种子管理员 + schema_migrations 版本记录（已存在则跳过）。"""
    async with sessionmaker() as db:
        try:
            migration = await db.get(SchemaMigration, "001")
            if migration is None:
                db.add(SchemaMigration(version="001"))
            username = settings.ADMIN_BOOTSTRAP_USERNAME
            existing = (
                await db.execute(select(AdminUser).where(AdminUser.username == username))
            ).scalar_one_or_none()
            if existing is None:
                if not settings.ADMIN_BOOTSTRAP_PASSWORD:
                    logger.warning(
                        "未设置 ADMIN_BOOTSTRAP_PASSWORD，跳过初始管理员创建（可手工插入 admin_users）"
                    )
                else:
                    password_hash, salt, iterations = hash_password(
                        settings.ADMIN_BOOTSTRAP_PASSWORD,
                        iterations=settings.ADMIN_PBKDF2_ITERATIONS,
                    )
                    db.add(
                        AdminUser(
                            username=username,
                            display_name="系统管理员",
                            password_hash=password_hash,
                            salt=salt,
                            iterations=iterations,
                            role="admin",
                            status="active",
                        )
                    )
                    logger.info("已创建初始管理员账号：%s", username)
            await db.commit()
        except Exception:
            await db.rollback()
            raise


async def _warm_cache(app: FastAPI) -> None:
    """启动预热（CACHE_WARM_ON_START=true 时后台执行，不阻塞启动）。"""
    settings: Settings = app.state.settings
    sessionmaker = app.state.sessionmaker
    try:
        for query in settings.cache_warm_queries[:50]:
            if not query:
                continue
            async with sessionmaker() as db:
                ctx = SearchContext(
                    query=query,
                    limit=settings.LEGACY_SEARCH_LIMIT,
                    request_id="warmup",
                    device_id="warmup",
                    username="warmup",
                    platform="warmup",
                )
                await app.state.search.search(db, ctx)
        logger.info("缓存预热完成：%s 个查询", len(settings.cache_warm_queries))
    except Exception:  # noqa: BLE001
        logger.exception("缓存预热失败（不影响服务）")


def _validate_production_settings(settings: Settings) -> None:
    """新增：生产环境启动自检，拒绝默认/占位密钥（不碰数据库）。"""
    if settings.APP_ENV != "production":
        return
    problems: list[str] = []

    def insecure(value: str, *, min_len: int) -> bool:
        text = (value or "").strip().lower()
        return (
            len(text) < min_len
            or "dev-insecure" in text
            or "change_me" in text
            or "change-me" in text
            or text in {"", "dev-app-key", "dev-offline-sign-key"}
        )

    if insecure(settings.AUTH_SECRET, min_len=32):
        problems.append("AUTH_SECRET 仍是默认/占位值（至少 32 字符）")
    if insecure(settings.APP_API_KEY, min_len=16):
        problems.append("APP_API_KEY 仍是默认/占位值")
    if insecure(settings.OFFLINE_SIGN_KEY, min_len=16):
        problems.append("OFFLINE_SIGN_KEY 仍是默认/占位值")
    if problems:
        raise RuntimeError("生产配置不安全，拒绝启动：" + "；".join(problems))
    if not settings.ADMIN_COOKIE_SECURE:
        logger.warning("生产环境 ADMIN_COOKIE_SECURE=false：建议在 HTTPS 下改为 true")


def create_app(
    settings: Settings | None = None,
    *,
    redis_client: Any | None = None,
    legacy_transport: httpx.AsyncBaseTransport | None = None,
    admin_legacy_transport: httpx.AsyncBaseTransport | None = None,
    ai_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """应用工厂（测试可注入 fake Redis / httpx MockTransport）。"""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        setup_logging(settings.LOG_LEVEL)
        # 新增：生产配置自检放在启动阶段（模块导入时不触发，测试可注入 test 配置）。
        _validate_production_settings(settings)
        started_at = time.time()
        app.state.started_at = started_at
        stage = "init"
        owns_engine = False
        owns_redis = False
        scheduler: CleanupScheduler | None = None
        legacy: LegacyClient | None = None
        legacy_admin: LegacyClient | None = None
        ai_client: AIClient | None = None
        try:
            stage = "database"
            if app.state.engine is None:
                app.state.engine = make_engine(settings)
                owns_engine = True
            app.state.sessionmaker = make_sessionmaker(app.state.engine)
            if settings.AUTO_CREATE_TABLES:
                await init_db(app.state.engine)

            stage = "redis"
            if app.state.redis is None:
                app.state.redis = create_redis(settings)
                owns_redis = app.state.redis is not None

            stage = "bootstrap"
            await seed_bootstrap(app.state.sessionmaker, settings)

            stage = "services"
            metrics = Metrics()
            app.state.metrics = metrics
            cache = CacheService(settings, app.state.redis, metrics)
            app.state.cache = cache
            rate_limiter = RateLimiter(settings, app.state.redis, metrics)
            app.state.rate_limiter = rate_limiter
            settings_service = SettingsService(settings)
            app.state.settings_service = settings_service

            legacy = LegacyClient(
                settings,
                username=settings.LEGACY_USERNAME,
                password=settings.LEGACY_PASSWORD,
                name="legacy",
                transport=app.state.legacy_transport,
                timeout_seconds=settings.LEGACY_TIMEOUT_SECONDS,
            )
            app.state.legacy = legacy
            legacy_admin = LegacyClient(
                settings,
                username=settings.LEGACY_ADMIN_USERNAME,
                password=settings.LEGACY_ADMIN_PASSWORD,
                name="legacy_admin",
                transport=app.state.admin_legacy_transport or app.state.legacy_transport,
                timeout_seconds=settings.LEGACY_TIMEOUT_SECONDS,
            )
            app.state.legacy_admin = legacy_admin

            ai_client = AIClient(settings, transport=app.state.ai_transport)
            app.state.ai_client = ai_client
            ai_service = AIService(settings, ai_client, cache, metrics)
            app.state.ai = ai_service
            app.state.ai_service = ai_service

            offline = OfflineService(settings)
            app.state.offline = offline
            search_service = SearchService(
                settings,
                cache=cache,
                legacy=legacy,
                ai=ai_service,
                rate_limiter=rate_limiter,
                settings_service=settings_service,
                offline_service=offline,
                metrics=metrics,
            )
            app.state.search = search_service
            app.state.review = ReviewService(settings, cache)
            app.state.fault = FaultService(settings, cache)
            app.state.monitor = MonitorService(settings, settings_service, metrics)
            app.state.telemetry = TelemetryService(settings)
            app.state.imports = ImportService(settings, app.state.sessionmaker)
            app.state.parts = PartsService(settings)
            app.state.health = HealthService(
                settings,
                engine=app.state.engine,
                redis_client=app.state.redis,
                cache=cache,
                legacy=legacy,
                legacy_admin=legacy_admin,
                ai=ai_service,
                metrics=metrics,
            )

            stage = "legacy_login"
            if settings.LEGACY_SEARCH_ENABLED and settings.legacy_search_configured:
                try:
                    await asyncio.wait_for(legacy.try_login_silent(), timeout=6.0)
                except asyncio.TimeoutError:
                    logger.warning("旧引擎启动登录超时（服务继续启动）")

            stage = "workers"
            if settings.LOG_CLEANUP_ENABLED and settings.WORKERS_ENABLED:
                scheduler = CleanupScheduler(settings, app.state.sessionmaker, app.state.cache)
                await scheduler.start()
            app.state.cleanup_scheduler = scheduler

            if settings.CACHE_WARM_ON_START and settings.cache_warm_queries:
                app.state.warmup_task = asyncio.create_task(_warm_cache(app), name="cache-warmup")

            logger.info(
                "服务启动完成 env=%s version=%s cache_enabled=%s legacy_enabled=%s ai_enabled=%s",
                settings.APP_ENV,
                settings.APP_VERSION,
                cache.enabled,
                settings.LEGACY_SEARCH_ENABLED and settings.legacy_search_configured,
                settings.AI_ENABLED and settings.ai_any_configured,
            )
            stage = "serving"
            yield
        finally:
            stage = "shutdown"
            warm_task = getattr(app.state, "warmup_task", None)
            if warm_task is not None and not warm_task.done():
                warm_task.cancel()
            if scheduler is not None:
                await scheduler.stop()
            if legacy is not None:
                await legacy.close()
            if legacy_admin is not None:
                await legacy_admin.close()
            if ai_client is not None:
                await ai_client.close()
            if owns_redis:
                await close_redis(app.state.redis)
            if owns_engine:
                await dispose_engine(app.state.engine)
            logger.info("服务已关闭 stage=%s", stage)

    app = FastAPI(
        title="Manual Query V2 Backend",
        description="旧检索引擎编排层（BFF）：缓存 / PG 故障库 / 旧引擎 / AI 兜底 / 离线库 / 监控",
        version=settings.APP_VERSION,
        lifespan=lifespan,
        # 新增：生产关闭 /docs，减少暴露面
        docs_url="/docs" if settings.APP_ENV != "production" else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.engine = None
    app.state.sessionmaker = None
    app.state.redis = redis_client
    app.state.legacy_transport = legacy_transport
    app.state.admin_legacy_transport = admin_legacy_transport
    app.state.ai_transport = ai_transport
    app.state.started_at = time.time()
    app.state.metrics = Metrics()

    # ---------------- 中间件（后添加的在外层：AccessLog → RequestContext → CORS → GZip）
    app.add_middleware(GZipMiddleware, minimum_size=settings.GZIP_MIN_SIZE)
    # 新增：CORS 安全修正——未配置来源时不加 CORS；配置了 "*" 时禁用 credentials
    # （浏览器规范下 "*" + credentials 实际不生效，而且会放大跨站风险）。
    origins = settings.cors_origins
    if origins:
        allow_all = "*" in origins
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"] if allow_all else origins,
            allow_credentials=not allow_all,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-Request-Id", "X-API-Version", "Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
        )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(AccessLogMiddleware)

    # ---------------- 异常处理
    register_exception_handlers(app)

    # ---------------- 路由
    app.include_router(health_api.router)
    app.include_router(v2_router)
    app.include_router(v1_router)

    @app.get("/", tags=["meta"])
    async def index() -> dict:
        return {
            "ok": True,
            "service": "manual-query-v2-backend",
            "version": settings.APP_VERSION,
            "contract_version": settings.CONTRACT_VERSION,
            "docs": "/docs",
        }

    return app


app = create_app()
