"""全局配置：所有可配置项来自环境变量（对应 docs/08 环境变量与配置）。

设计要点：
- 使用 pydantic-settings，环境变量名与字段名一致（大小写不敏感）。
- 敏感项只从环境变量读取；代码内默认值仅用于本地跑通，生产必须覆盖。
- 新增项均在注释中标注「新增」。
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """服务配置（字段名即环境变量名）。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ------------------------------------------------------------------ 1. 运行环境
    TZ: str = "Asia/Shanghai"
    APP_ENV: str = "production"
    LOG_LEVEL: str = "INFO"
    APP_VERSION: str = "2.0.0"
    CONTRACT_VERSION: str = "2026-12-01"

    # ------------------------------------------------------------------ 2. 数据库 / 缓存
    DATABASE_URL: str = "postgresql+asyncpg://manual:change-me@postgres:5432/manual_v2"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800
    DB_ECHO: bool = False

    REDIS_URL: str = "redis://redis:6379/0"
    REDIS_PASSWORD: str = ""
    REDIS_MAX_CONNECTIONS: int = 50
    CACHE_KEY_PREFIX: str = "mh:v2:"
    CACHE_TTL_STABLE: int = 604800
    CACHE_TTL_AI: int = 1800
    CACHE_TTL_NEGATIVE: int = 300
    CACHE_ENABLED: bool = True
    CACHE_WARM_ON_START: bool = False
    CACHE_WARM_QUERIES: str = ""

    # ------------------------------------------------------------------ 3. 旧引擎（过渡期复用）
    LEGACY_SEARCH_ENABLED: bool = True
    LEGACY_BASE_URL: str = "http://127.0.0.1:8080"
    LEGACY_USERNAME: str = ""
    LEGACY_PASSWORD: str = ""
    LEGACY_ADMIN_USERNAME: str = ""
    LEGACY_ADMIN_PASSWORD: str = ""
    LEGACY_TIMEOUT_SECONDS: float = 8.0
    LEGACY_HEALTH_TIMEOUT_SECONDS: float = 3.0
    LEGACY_SEARCH_LIMIT: int = 24
    # 旧引擎快速失败/熔断（新增）：连续失败 N 次后在窗口内直接按“未命中”处理，
    # 防止旧站故障时每次搜索都硬等 timeout。不影响返回结构与搜索优先级。
    LEGACY_FAST_FAIL_ENABLED: bool = True
    LEGACY_CIRCUIT_FAILURE_THRESHOLD: int = 3
    LEGACY_CIRCUIT_RECOVERY_SECONDS: float = 30.0

    # ------------------------------------------------------------------ 4. 鉴权与限流
    AUTH_SECRET: str = "dev-insecure-auth-secret-change-me"
    APP_API_KEY: str = "dev-app-key-change-me"
    APP_TOKEN_TTL_SECONDS: int = 604800
    ADMIN_SESSION_TTL_SECONDS: int = 28800
    ADMIN_BOOTSTRAP_USERNAME: str = "admin"
    ADMIN_BOOTSTRAP_PASSWORD: str = ""
    ADMIN_COOKIE_SECURE: bool = False
    ADMIN_COOKIE_NAME: str = "mh_admin_session"  # 新增：Cookie 名集中配置
    # 管理登录失败限速（新增）：按 username+IP 计数，窗口内超过上限直接 429，
    # 避免 PBKDF2 被暴力尝试打满 CPU。
    ADMIN_LOGIN_MAX_FAILURES: int = 5
    ADMIN_LOGIN_FAILURE_WINDOW_SECONDS: int = 300

    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_SEARCH_PER_MINUTE: int = 30
    RATE_LIMIT_IP_PER_MINUTE: int = 60
    RATE_LIMIT_BURST: int = 10
    RATE_LIMIT_API_PER_MINUTE: int = 120
    RATE_LIMIT_FAIL_OPEN: bool = True
    AI_RATE_LIMIT_PER_MINUTE: int = 6
    AI_RATE_LIMIT_GLOBAL_DAILY: int = 300

    # ------------------------------------------------------------------ 5. AI 兜底
    AI_ENABLED: bool = True
    AI_PROVIDER: str = "openai-compatible"
    AI_PRIMARY_BASE_URL: str = ""
    AI_PRIMARY_API_KEY: str = ""
    AI_PRIMARY_MODEL: str = "deepseek-chat"
    AI_BACKUP_BASE_URL: str = ""
    AI_BACKUP_API_KEY: str = ""
    AI_BACKUP_MODEL: str = ""
    AI_TIMEOUT_SECONDS: float = 15.0
    # AI 总预算（新增）：主/备模型 + 各自重试的整体时限；超预算直接返回 ai_failed，
    # 避免最坏 90s 被 Nginx 60s 先断开。<=0 表示不启用总预算。
    AI_TOTAL_BUDGET_SECONDS: float = 12.0
    AI_MAX_RETRIES: int = 2
    AI_RETRY_BASE_DELAY_MS: int = 300
    AI_CIRCUIT_FAILURE_THRESHOLD: int = 5
    AI_CIRCUIT_RECOVERY_SECONDS: int = 60
    AI_DAILY_LIMIT: int = 300
    AI_MAX_TOKENS: int = 1200
    AI_TEMPERATURE: float = 0.2
    AI_PROMPT_VERSION: str = "v1"
    AI_STORE_RAW_RESPONSE: bool = True
    AI_FALLBACK_ON_ERROR: bool = True
    AI_DAILY_QUOTA_KEY: str = "mh:ai:daily"

    # ------------------------------------------------------------------ 6. 监控 / 日志清理 / 告警
    SLOW_QUERY_THRESHOLD_MS: int = 1200
    LOG_RETENTION_DAYS: int = 30
    LOG_CLEANUP_ENABLED: bool = True
    LOG_CLEANUP_INTERVAL_SECONDS: int = 21600
    LOG_CLEANUP_BATCH_SIZE: int = 5000
    LOG_CLEANUP_MAX_BATCHES: int = 200
    LOG_CLEANUP_INITIAL_DELAY_SECONDS: int = 60  # 新增：启动后首次清理延迟
    AI_RECORD_RETENTION_DAYS: int = 180
    CLIENT_REPORT_RETENTION_DAYS: int = 90
    ALERT_AI_FAILURE_RATE: float = 0.2
    ALERT_SLOW_SURGE_FACTOR: float = 2.0
    ALERT_AI_VOLUME_SURGE_FACTOR: float = 3.0
    ALERT_WINDOW_MINUTES: int = 30
    ONLINE_CLIENT_WINDOW_MINUTES: int = 10
    # 监控 overview 进程内短缓存（新增）：降低 28 条顺序 SQL 的重复压力；<=0 关闭。
    MONITOR_OVERVIEW_CACHE_SECONDS: float = 15.0

    # ------------------------------------------------------------------ 7. 离线库
    OFFLINE_SIGN_KEY: str = "dev-insecure-offline-sign-key-change-me"
    OFFLINE_STORAGE_DIR: str = "./data/offline"
    OFFLINE_CHUNK_SIZE_BYTES: int = 1048576
    OFFLINE_VERSION_PREFIX: str = ""
    OFFLINE_MAX_REBUILD_CARDS: int = 200000
    OFFLINE_FULL_ENABLED: bool = False  # 整库 SQLite 包端点开关（默认关闭）
    # 离线接口鉴权模式（新增）：public=保持旧行为；dual=Bearer Token 或 X-App-Key
    # 二选一（30 天过渡）；token=只认设备 Token。默认 dual，兼容新老客户端。
    OFFLINE_AUTH_MODE: str = "dual"
    APP_LATEST_VERSION: str = "2.0.0"
    APP_MIN_SUPPORTED_VERSION: str = "1.7.0"

    # ------------------------------------------------------------------ 8. 其它
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    GZIP_MIN_SIZE: int = 1024
    REQUEST_ID_HEADER: str = "X-Request-Id"
    ADMIN_IMPORT_DIR: str = "./data/imports"
    PARTS_STORAGE_DIR: str = "./data/parts"
    LEGACY_IMPORT_CMD: str = ""
    TELEMETRY_ENABLED: bool = True
    TELEMETRY_BATCH_MAX: int = 100

    # ------------------------------------------------------------------ 9. 运行 / 测试辅助（新增）
    AUTO_CREATE_TABLES: bool = True  # 启动时 create_all（生产用 deploy SQL 初始化亦可共存）
    WORKERS_ENABLED: bool = True  # 后台任务总开关（测试关闭）
    ADMIN_PBKDF2_ITERATIONS: int = 200000
    LOG_CONSOLE: bool = True

    # ------------------------------------------------------------------ 校验与派生属性
    @field_validator("LOG_LEVEL")
    @classmethod
    def _upper_log_level(cls, value: str) -> str:
        return str(value).upper()

    @field_validator("APP_ENV")
    @classmethod
    def _lower_app_env(cls, value: str) -> str:
        return str(value).lower()

    @property
    def is_test(self) -> bool:
        return self.APP_ENV == "test"

    @property
    def cors_origins(self) -> list[str]:
        return [item.strip() for item in self.CORS_ORIGINS.split(",") if item.strip()]

    @property
    def cache_warm_queries(self) -> list[str]:
        return [item.strip() for item in self.CACHE_WARM_QUERIES.split(",") if item.strip()]

    @property
    def legacy_search_configured(self) -> bool:
        return bool(self.LEGACY_BASE_URL and self.LEGACY_USERNAME and self.LEGACY_PASSWORD)

    @property
    def legacy_admin_configured(self) -> bool:
        return bool(
            self.LEGACY_BASE_URL
            and self.LEGACY_ADMIN_USERNAME
            and self.LEGACY_ADMIN_PASSWORD
        )

    @property
    def ai_primary_configured(self) -> bool:
        return bool(self.AI_PRIMARY_BASE_URL and self.AI_PRIMARY_API_KEY)

    @property
    def ai_backup_configured(self) -> bool:
        return bool(self.AI_BACKUP_BASE_URL and self.AI_BACKUP_API_KEY)

    @property
    def ai_any_configured(self) -> bool:
        return self.ai_primary_configured or self.ai_backup_configured

    @property
    def effective_ai_daily_limit(self) -> int:
        """全局 AI 日限额：优先 AI_RATE_LIMIT_GLOBAL_DAILY，其次 AI_DAILY_LIMIT。"""
        if self.AI_RATE_LIMIT_GLOBAL_DAILY and self.AI_RATE_LIMIT_GLOBAL_DAILY > 0:
            return self.AI_RATE_LIMIT_GLOBAL_DAILY
        return max(0, self.AI_DAILY_LIMIT)

    @property
    def tzinfo(self):
        """返回时区对象；Windows/精简镜像缺少 tzdata 时退化为东八区固定偏移。"""
        from datetime import timedelta, timezone
        from zoneinfo import ZoneInfo

        try:
            return ZoneInfo(self.TZ)
        except Exception:  # pragma: no cover - 极端环境兜底
            return timezone(timedelta(hours=8))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程级配置单例（uvicorn 导入时使用）。"""
    return Settings()


def reset_settings_cache() -> None:
    """测试辅助：清空配置缓存。"""
    get_settings.cache_clear()
