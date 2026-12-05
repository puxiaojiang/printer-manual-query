-- =============================================================================
-- 印维通 v2 · PostgreSQL 初始化脚本（幂等）
-- 说明：只新增新业务表，不迁移/不改动旧 SQLite 库。PG 为“新数据主库”，
--      旧检索库仍由旧引擎提供（过渡期），二期用 scripts/etl_legacy_to_pg.py 导入。
-- 依赖镜像：pgvector/pgvector:pg16
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
-- 预留：AI 语义故障匹配。当前不强制使用；向量列允许为 NULL。
CREATE EXTENSION IF NOT EXISTS vector;

-- -----------------------------------------------------------------------------
-- 1. 正式故障库（AI 审核通过 / 人工录入 / ETL 导入）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fault_cards (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    brand           TEXT NOT NULL DEFAULT '',
    model           TEXT NOT NULL DEFAULT '',
    code            TEXT NOT NULL DEFAULT '',
    code_key        TEXT NOT NULL DEFAULT '',
    title           TEXT NOT NULL DEFAULT '',
    fault_summary   TEXT NOT NULL DEFAULT '',
    causes          JSONB NOT NULL DEFAULT '[]'::jsonb,
    steps           JSONB NOT NULL DEFAULT '[]'::jsonb,
    parts           JSONB NOT NULL DEFAULT '[]'::jsonb,
    safety_notes    JSONB NOT NULL DEFAULT '[]'::jsonb,
    source          TEXT NOT NULL DEFAULT 'manual',
    review_status   TEXT NOT NULL DEFAULT 'published',
    confidence      REAL,
    ai_record_id    BIGINT,
    legacy_manual_id INTEGER,
    legacy_page_no  INTEGER,
    search_text     TEXT NOT NULL DEFAULT '',
    search_tsv      TSVECTOR,
    -- 预留向量列：后续 AI 语义匹配；一期不写入
    embedding       VECTOR(1024),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by      TEXT NOT NULL DEFAULT '',
    updated_by      TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_fault_brand_model ON fault_cards (brand, model);
CREATE INDEX IF NOT EXISTS idx_fault_code_key ON fault_cards (code_key);
CREATE INDEX IF NOT EXISTS idx_fault_status ON fault_cards (review_status);
CREATE INDEX IF NOT EXISTS idx_fault_updated ON fault_cards (updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_fault_search_trgm ON fault_cards USING gin (search_text gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_fault_tsv ON fault_cards USING gin (search_tsv);
-- ETL 幂等键：旧库同页/同代码只导一次
CREATE UNIQUE INDEX IF NOT EXISTS uq_fault_legacy_ref
    ON fault_cards (brand, code_key, legacy_manual_id, legacy_page_no)
    WHERE legacy_manual_id IS NOT NULL;
-- ETL 幂等键：品牌通用代码（无手册页引用）
CREATE UNIQUE INDEX IF NOT EXISTS uq_fault_legacy_common
    ON fault_cards (brand, code_key)
    WHERE source = 'legacy_import' AND legacy_manual_id IS NULL;

CREATE OR REPLACE FUNCTION touch_updated_at() RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_fault_updated ON fault_cards;
CREATE TRIGGER trg_fault_updated BEFORE UPDATE ON fault_cards
    FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

-- -----------------------------------------------------------------------------
-- 2. AI 兜底原始记录（审核状态机）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ai_fallback_records (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID NOT NULL DEFAULT gen_random_uuid() UNIQUE,
    request_query   TEXT NOT NULL,
    normalized_query TEXT NOT NULL DEFAULT '',
    brand           TEXT NOT NULL DEFAULT '',
    model           TEXT NOT NULL DEFAULT '',
    code            TEXT NOT NULL DEFAULT '',
    model_name      TEXT NOT NULL DEFAULT '',
    provider        TEXT NOT NULL DEFAULT '',
    raw_response    JSONB,
    payload         JSONB NOT NULL DEFAULT '{}'::jsonb,
    validation_warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
    latency_ms      INTEGER NOT NULL DEFAULT 0,
    prompt_tokens   INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'pending',
    review_note     TEXT NOT NULL DEFAULT '',
    reviewed_by     TEXT NOT NULL DEFAULT '',
    reviewed_at     TIMESTAMPTZ,
    fault_card_id   BIGINT,
    source          TEXT NOT NULL DEFAULT 'ai',
    error           TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_ai_records_status ON ai_fallback_records (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_records_brand ON ai_fallback_records (brand, model, code);
CREATE INDEX IF NOT EXISTS idx_ai_records_query ON ai_fallback_records (normalized_query);

-- fault_cards.ai_record_id 外键（先建表再补，幂等）
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_fault_ai_record'
    ) THEN
        ALTER TABLE fault_cards
            ADD CONSTRAINT fk_fault_ai_record FOREIGN KEY (ai_record_id)
            REFERENCES ai_fallback_records(id) ON DELETE SET NULL;
    END IF;
END$$;

-- -----------------------------------------------------------------------------
-- 3. 搜索埋点日志（自动清理重点）
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS search_logs (
    id              BIGSERIAL PRIMARY KEY,
    request_id      TEXT NOT NULL DEFAULT '',
    device_id       TEXT NOT NULL DEFAULT '',
    username        TEXT NOT NULL DEFAULT '',
    query           TEXT NOT NULL DEFAULT '',
    normalized_query TEXT NOT NULL DEFAULT '',
    brand           TEXT NOT NULL DEFAULT '',
    model           TEXT NOT NULL DEFAULT '',
    code            TEXT NOT NULL DEFAULT '',
    source          TEXT NOT NULL DEFAULT '',
    source_detail   TEXT NOT NULL DEFAULT '',
    success         BOOLEAN NOT NULL DEFAULT TRUE,
    elapsed_ms      INTEGER NOT NULL DEFAULT 0,
    cached          BOOLEAN NOT NULL DEFAULT FALSE,
    throttled       BOOLEAN NOT NULL DEFAULT FALSE,
    throttle_reason TEXT NOT NULL DEFAULT '',
    ai_attempted    BOOLEAN NOT NULL DEFAULT FALSE,
    ai_ok           BOOLEAN NOT NULL DEFAULT FALSE,
    ai_error        TEXT NOT NULL DEFAULT '',
    app_version     TEXT NOT NULL DEFAULT '',
    offline_version TEXT NOT NULL DEFAULT '',
    platform        TEXT NOT NULL DEFAULT '',
    client_ip       TEXT NOT NULL DEFAULT '',
    user_agent      TEXT NOT NULL DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_logs_created_brin ON search_logs USING brin (created_at);
CREATE INDEX IF NOT EXISTS idx_logs_created ON search_logs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_source ON search_logs (source, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_success ON search_logs (success, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_logs_slow ON search_logs (elapsed_ms DESC) WHERE elapsed_ms > 500;
CREATE INDEX IF NOT EXISTS idx_logs_app ON search_logs (app_version, offline_version);
CREATE INDEX IF NOT EXISTS idx_logs_device ON search_logs (device_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 4. 离线库版本与分块
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS offline_library_versions (
    id           BIGSERIAL PRIMARY KEY,
    version      TEXT NOT NULL UNIQUE,
    base_version TEXT,
    status       TEXT NOT NULL DEFAULT 'draft',
    card_count   INTEGER NOT NULL DEFAULT 0,
    adds         INTEGER NOT NULL DEFAULT 0,
    updates      INTEGER NOT NULL DEFAULT 0,
    deletes      INTEGER NOT NULL DEFAULT 0,
    size_bytes   BIGINT NOT NULL DEFAULT 0,
    chunk_count  INTEGER NOT NULL DEFAULT 0,
    manifest     JSONB NOT NULL DEFAULT '{}'::jsonb,
    signature    TEXT NOT NULL DEFAULT '',
    storage_dir  TEXT NOT NULL DEFAULT '',
    notes        TEXT NOT NULL DEFAULT '',
    created_by   TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_offline_versions_status ON offline_library_versions (status, created_at DESC);

CREATE TABLE IF NOT EXISTS offline_package_chunks (
    id         BIGSERIAL PRIMARY KEY,
    version_id BIGINT NOT NULL REFERENCES offline_library_versions(id) ON DELETE CASCADE,
    seq        INTEGER NOT NULL,
    md5        TEXT NOT NULL,
    sha256     TEXT NOT NULL,
    size_bytes BIGINT NOT NULL,
    file_path  TEXT NOT NULL,
    UNIQUE (version_id, seq)
);

CREATE TABLE IF NOT EXISTS client_versions (
    device_id       TEXT PRIMARY KEY,
    username        TEXT NOT NULL DEFAULT '',
    app_version     TEXT NOT NULL DEFAULT '',
    offline_version TEXT NOT NULL DEFAULT '',
    platform        TEXT NOT NULL DEFAULT '',
    channel         TEXT NOT NULL DEFAULT '',
    first_seen      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen       TIMESTAMPTZ NOT NULL DEFAULT now(),
    report_count    INTEGER NOT NULL DEFAULT 1,
    last_ip         TEXT NOT NULL DEFAULT '',
    last_error      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_clients_seen ON client_versions (last_seen DESC);
CREATE INDEX IF NOT EXISTS idx_clients_offline ON client_versions (offline_version);
CREATE INDEX IF NOT EXISTS idx_clients_app ON client_versions (app_version);

-- -----------------------------------------------------------------------------
-- 5. 后台账号 / 系统设置 / 审计 / 导入 / 配件资料
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS admin_users (
    id            BIGSERIAL PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    iterations    INTEGER NOT NULL DEFAULT 200000,
    role          TEXT NOT NULL DEFAULT 'admin',
    status        TEXT NOT NULL DEFAULT 'active',
    token_version INTEGER NOT NULL DEFAULT 0,
    last_login_at TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS system_settings (
    key        TEXT PRIMARY KEY,
    value      JSONB NOT NULL,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_events (
    id         BIGSERIAL PRIMARY KEY,
    actor      TEXT NOT NULL DEFAULT '',
    action     TEXT NOT NULL,
    target     TEXT NOT NULL DEFAULT '',
    detail     JSONB NOT NULL DEFAULT '{}'::jsonb,
    client_ip  TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_events (created_at DESC);

CREATE TABLE IF NOT EXISTS import_jobs (
    id          BIGSERIAL PRIMARY KEY,
    job_type    TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    filename    TEXT NOT NULL DEFAULT '',
    total       INTEGER NOT NULL DEFAULT 0,
    processed   INTEGER NOT NULL DEFAULT 0,
    accepted    INTEGER NOT NULL DEFAULT 0,
    rejected    INTEGER NOT NULL DEFAULT 0,
    errors      JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS parts_assets (
    id          BIGSERIAL PRIMARY KEY,
    brand       TEXT NOT NULL DEFAULT '',
    model       TEXT NOT NULL DEFAULT '',
    part_no     TEXT NOT NULL DEFAULT '',
    name        TEXT NOT NULL DEFAULT '',
    file_path   TEXT NOT NULL DEFAULT '',
    file_md5    TEXT NOT NULL DEFAULT '',
    file_size   BIGINT NOT NULL DEFAULT 0,
    uploaded_by TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- -----------------------------------------------------------------------------
-- 6. 迁移版本记录
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO schema_migrations(version) VALUES ('001_v2_initial')
    ON CONFLICT (version) DO NOTHING;

-- -----------------------------------------------------------------------------
-- 7. 默认运行时设置（可被后台 PUT /settings 覆盖）
-- -----------------------------------------------------------------------------
INSERT INTO system_settings(key, value, updated_by) VALUES
    ('slow_query_threshold_ms', '1200'::jsonb, 'bootstrap'),
    ('log_retention_days', '30'::jsonb, 'bootstrap'),
    ('alert_ai_failure_rate', '0.2'::jsonb, 'bootstrap'),
    ('alert_slow_surge_factor', '2.0'::jsonb, 'bootstrap'),
    ('alert_ai_volume_surge_factor', '3.0'::jsonb, 'bootstrap')
ON CONFLICT (key) DO NOTHING;
