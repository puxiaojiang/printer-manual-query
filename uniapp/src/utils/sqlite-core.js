/**
 * 本地 SQLite 核心（与平台无关）
 *
 * 这里集中放：
 *  - docs/03 第 8 节的离线 SQLite schema / PRAGMA / 索引 / FTS5 DDL（App 与 Node 测试共用同一份 SQL）
 *  - 参数归一化：代码归一化（E-030 = E030 = E 030）、检索词切分、FTS5 MATCH 词构造、LIKE 转义
 *  - 本地检索：code_key 精确 → brand/model 匹配 → FTS5 → LIKE 模糊兜底，统一打分
 *  - 增量应用计划：JSONL 行归一化、去重、全量/增量、版本单调校验
 *  - 行 ↔ fault_card 对象转换
 *  - 基于 runner 抽象的执行函数（App 端 runner 用 plus.sqlite，测试 runner 用 node:sqlite）
 *
 * runner 约定（sqlite.js / tests/helpers 实现）：
 *   runner.exec(sql)            → 执行单条无参数 SQL（DDL/PRAGMA/BEGIN/COMMIT）
 *   runner.execute(sql, params) → 执行带 ? 占位符的写 SQL
 *   runner.queryAll(sql, params) → 返回对象数组
 *   runner.queryOne(sql, params) → 返回单个对象或 null
 */

export const LOCAL_SCHEMA_VERSION = '1'

/* ============================== DDL ============================== */

/** 打开数据库后必须执行的 PRAGMA（docs/03 §8） */
export const PRAGMA_STATEMENTS = [
  'PRAGMA journal_mode = WAL',
  'PRAGMA synchronous = NORMAL',
  'PRAGMA busy_timeout = 5000',
]

export const CREATE_TABLE_STATEMENTS = [
  `CREATE TABLE IF NOT EXISTS fault_cards (
      id              TEXT PRIMARY KEY,
      brand           TEXT NOT NULL DEFAULT '',
      model           TEXT NOT NULL DEFAULT '',
      code            TEXT NOT NULL DEFAULT '',
      code_key        TEXT NOT NULL DEFAULT '',
      title           TEXT NOT NULL DEFAULT '',
      fault_summary   TEXT NOT NULL DEFAULT '',
      causes          TEXT NOT NULL DEFAULT '[]',
      steps           TEXT NOT NULL DEFAULT '[]',
      parts           TEXT NOT NULL DEFAULT '[]',
      safety_notes    TEXT NOT NULL DEFAULT '[]',
      source          TEXT NOT NULL DEFAULT '',
      confidence      REAL,
      manual_id       INTEGER,
      page_no         INTEGER,
      search_text     TEXT NOT NULL DEFAULT '',
      updated_at      TEXT NOT NULL DEFAULT ''
  )`,
  `CREATE TABLE IF NOT EXISTS meta (
      key   TEXT PRIMARY KEY,
      value TEXT
  )`,
  `CREATE TABLE IF NOT EXISTS sync_log (
      id         INTEGER PRIMARY KEY AUTOINCREMENT,
      version    TEXT,
      status     TEXT,
      detail     TEXT,
      created_at TEXT
  )`,
]

export const CREATE_INDEX_STATEMENTS = [
  'CREATE INDEX IF NOT EXISTS idx_local_brand_model ON fault_cards (brand, model)',
  'CREATE INDEX IF NOT EXISTS idx_local_code_key ON fault_cards (code_key)',
  'CREATE INDEX IF NOT EXISTS idx_local_updated ON fault_cards (updated_at)',
]

/** FTS5 虚表（docs/03 §8；不可用时由调用方降级 LIKE） */
export const CREATE_FTS_STATEMENTS = [
  `CREATE VIRTUAL TABLE IF NOT EXISTS fault_cards_fts USING fts5(
      card_id UNINDEXED,
      brand,
      model,
      code,
      title,
      fault_summary,
      steps,
      tokenize='unicode61'
  )`,
]

export const DROP_FTS_STATEMENT = 'DROP TABLE IF EXISTS fault_cards_fts'

/** fault_cards 列顺序（stage 表 / INSERT 共用） */
export const CARD_COLUMNS = [
  'id',
  'brand',
  'model',
  'code',
  'code_key',
  'title',
  'fault_summary',
  'causes',
  'steps',
  'parts',
  'safety_notes',
  'source',
  'confidence',
  'manual_id',
  'page_no',
  'search_text',
  'updated_at',
]

export const STAGE_TABLE = 'fault_cards_stage'

const STAGE_COLUMN_DEFS = `(
      id              TEXT PRIMARY KEY,
      brand           TEXT NOT NULL DEFAULT '',
      model           TEXT NOT NULL DEFAULT '',
      code            TEXT NOT NULL DEFAULT '',
      code_key        TEXT NOT NULL DEFAULT '',
      title           TEXT NOT NULL DEFAULT '',
      fault_summary   TEXT NOT NULL DEFAULT '',
      causes          TEXT NOT NULL DEFAULT '[]',
      steps           TEXT NOT NULL DEFAULT '[]',
      parts           TEXT NOT NULL DEFAULT '[]',
      safety_notes    TEXT NOT NULL DEFAULT '[]',
      source          TEXT NOT NULL DEFAULT '',
      confidence      REAL,
      manual_id       INTEGER,
      page_no         INTEGER,
      search_text     TEXT NOT NULL DEFAULT '',
      updated_at      TEXT NOT NULL DEFAULT ''
)`

export const CREATE_STAGE_STATEMENT = `CREATE TEMP TABLE IF NOT EXISTS ${STAGE_TABLE} ${STAGE_COLUMN_DEFS}`
export const CLEAR_STAGE_STATEMENT = `DELETE FROM ${STAGE_TABLE}`

/* ============================== SQL 常量 ============================== */

const IN_TOKEN = '__IN__'

export const SQL = {
  /** code_key 精确匹配（参数：code_key..., limit） */
  SELECT_BY_CODE_KEYS: `SELECT * FROM fault_cards WHERE code_key IN (${IN_TOKEN}) ORDER BY updated_at DESC LIMIT ?`,
  /** 品牌/机型匹配（参数：brandLike, modelLike, brand, model, brandExact, modelExact, limit） */
  SELECT_BY_BRAND_MODEL: `SELECT * FROM fault_cards
    WHERE brand LIKE ? ESCAPE '\\' OR model LIKE ? ESCAPE '\\' OR brand = ? COLLATE NOCASE OR model = ? COLLATE NOCASE
    ORDER BY (CASE WHEN brand = ? COLLATE NOCASE OR model = ? COLLATE NOCASE THEN 0 ELSE 1 END), updated_at DESC
    LIMIT ?`,
  /** FTS5 检索（参数：match, limit） */
  SELECT_FTS: `SELECT * FROM fault_cards WHERE id IN (
      SELECT card_id FROM fault_cards_fts WHERE fault_cards_fts MATCH ? ORDER BY rank LIMIT ?
    ) ORDER BY updated_at DESC`,
  /** LIKE 模糊兜底（参数：pattern, limit） */
  SELECT_LIKE: `SELECT * FROM fault_cards WHERE search_text LIKE ? ESCAPE '\\' ORDER BY updated_at DESC LIMIT ?`,
  SELECT_COUNT: 'SELECT COUNT(*) AS count, MAX(updated_at) AS updated_at FROM fault_cards',
  SELECT_ALL_LIMIT: 'SELECT * FROM fault_cards ORDER BY updated_at DESC LIMIT ?',
  SELECT_META_ALL: 'SELECT key, value FROM meta',
  SELECT_META_ONE: 'SELECT value FROM meta WHERE key = ?',
  UPSERT_META: 'INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value',
  INSERT_SYNC_LOG: 'INSERT INTO sync_log (version, status, detail, created_at) VALUES (?, ?, ?, ?)',
  SELECT_SYNC_LOG: 'SELECT * FROM sync_log ORDER BY id DESC LIMIT ?',
  INSERT_STAGE: `INSERT INTO ${STAGE_TABLE} (${CARD_COLUMNS.join(', ')}) VALUES (${CARD_COLUMNS.map(
    () => '?'
  ).join(', ')})`,
  /** 先写临时表再一次性切换（SQLite 要求 SELECT 带 WHERE 才能接 ON CONFLICT） */
  UPSERT_FROM_STAGE: `INSERT INTO fault_cards (${CARD_COLUMNS.join(', ')})
    SELECT ${CARD_COLUMNS.join(', ')} FROM ${STAGE_TABLE} WHERE 1
    ON CONFLICT(id) DO UPDATE SET
      brand = excluded.brand,
      model = excluded.model,
      code = excluded.code,
      code_key = excluded.code_key,
      title = excluded.title,
      fault_summary = excluded.fault_summary,
      causes = excluded.causes,
      steps = excluded.steps,
      parts = excluded.parts,
      safety_notes = excluded.safety_notes,
      source = excluded.source,
      confidence = excluded.confidence,
      manual_id = excluded.manual_id,
      page_no = excluded.page_no,
      search_text = excluded.search_text,
      updated_at = excluded.updated_at`,
  FTS_DELETE_BY_STAGE: `DELETE FROM fault_cards_fts WHERE card_id IN (SELECT id FROM ${STAGE_TABLE})`,
  FTS_INSERT_FROM_STAGE: `INSERT INTO fault_cards_fts (card_id, brand, model, code, title, fault_summary, steps)
    SELECT id, brand, model, code, title, fault_summary, steps FROM ${STAGE_TABLE}`,
  FTS_DELETE_BY_IDS: `DELETE FROM fault_cards_fts WHERE card_id IN (${IN_TOKEN})`,
  FTS_DELETE_NOT_IN_STAGE: `DELETE FROM fault_cards_fts WHERE card_id NOT IN (SELECT id FROM ${STAGE_TABLE})`,
  DELETE_BY_IDS: `DELETE FROM fault_cards WHERE id IN (${IN_TOKEN})`,
  DELETE_NOT_IN_STAGE: `DELETE FROM fault_cards WHERE id NOT IN (SELECT id FROM ${STAGE_TABLE})`,
  DELETE_ALL_CARDS: 'DELETE FROM fault_cards',
  DELETE_ALL_FTS: 'DELETE FROM fault_cards_fts',
  DELETE_META: 'DELETE FROM meta',
  DELETE_SYNC_LOG: 'DELETE FROM sync_log',
}

export function sqlPlaceholders(count) {
  const n = Math.max(0, Number(count) || 0)
  return new Array(n).fill('?').join(', ')
}

export function sqlWithIn(sql, count) {
  return String(sql).replace(IN_TOKEN, sqlPlaceholders(count))
}

/* ============================== 归一化 ============================== */

export function normalizeUnicode(value) {
  const text = String(value == null ? '' : value)
  try {
    return text.normalize('NFKC')
  } catch (e) {
    return text
  }
}

/** 故障代码归一化：E-030 / E 030 / e030 / E_030 → E030（docs/03 §2） */
export function normalizeCode(value) {
  const text = normalizeUnicode(value).toUpperCase()
  return text.replace(/[^0-9A-Z]/g, '')
}

/** 展示用代码：保留原分隔符，仅去空白/转大写 */
export function normalizeDisplayCode(value) {
  return normalizeUnicode(value).replace(/\s+/g, ' ').trim().toUpperCase()
}

/** 检索文本归一化：NFKC + 折叠空白 + 小写（中文不受影响） */
export function normalizeSearchText(value) {
  return normalizeUnicode(value).replace(/\s+/g, ' ').trim().toLowerCase()
}

export function splitQueryTokens(value) {
  return normalizeUnicode(value)
    .split(/[\s,，、;；|/]+/)
    .map((token) => token.trim())
    .filter(Boolean)
}

/** FTS5 MATCH 查询构造：每个词加引号 + 前缀 *，避免语法字符注入 */
export function buildFtsQuery(tokens) {
  const parts = []
  for (const token of tokens || []) {
    const clean = normalizeUnicode(token).replace(/"/g, '""').trim()
    if (!clean) continue
    if (!/[0-9A-Za-z\u3400-\u9fff\uf900-\ufaff]/.test(clean)) continue
    parts.push(`"${clean}"*`)
    if (parts.length >= 6) break
  }
  return parts.join(' OR ')
}

/** LIKE 转义（配合 ESCAPE '\'） */
export function escapeLike(value) {
  return String(value == null ? '' : value).replace(/[\\%_]/g, (char) => `\\${char}`)
}

export function likeContains(value) {
  return `%${escapeLike(normalizeSearchText(value)).toLowerCase()}%`
}

/**
 * 解析搜索词（参数归一化入口）
 * @returns {{
 *   valid: boolean, error?: string, raw: string, normalized: string,
 *   tokens: string[], codeKeys: string[], likeTokens: string[], phraseLike: string,
 *   ftsQuery: string
 * }}
 */
export function parseSearchQuery(raw, options = {}) {
  const maxLength = Math.max(1, Number(options.maxLength) || 150)
  const cleaned = normalizeUnicode(raw)
    // 控制字符替换为空格（docs/02 §3 校验规则）
    .replace(/[\u0000-\u001f\u007f]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()

  if (!cleaned) {
    return {
      valid: false,
      error: '请输入品牌、机型或故障代码',
      raw: '',
      normalized: '',
      tokens: [],
      codeKeys: [],
      likeTokens: [],
      phraseLike: '',
      ftsQuery: '',
    }
  }

  const limited = cleaned.slice(0, maxLength)
  const tokens = splitQueryTokens(limited)
  const codeKeys = []
  const pushCodeKey = (key) => {
    if (key && key.length >= 2 && key.length <= 20 && /[0-9]/.test(key) && !codeKeys.includes(key)) {
      codeKeys.push(key)
    }
  }

  // 整串是代码/型号写法时（如 "E-030"、"E 030"、"SC542"），整串也作为代码候选
  if (/^[A-Za-z0-9][A-Za-z0-9\s\-_.\/]{1,23}$/.test(limited)) {
    pushCodeKey(normalizeCode(limited))
  }
  for (const token of tokens) pushCodeKey(normalizeCode(token))

  const likeTokens = []
  for (const token of tokens) {
    const normalized = normalizeSearchText(token)
    if (normalized && !likeTokens.includes(normalized)) likeTokens.push(normalized)
    if (likeTokens.length >= 6) break
  }

  return {
    valid: true,
    raw: limited,
    normalized: normalizeSearchText(limited),
    tokens: tokens.slice(0, 8),
    codeKeys: codeKeys.slice(0, 6),
    likeTokens,
    phraseLike: likeContains(limited),
    ftsQuery: buildFtsQuery(tokens),
  }
}

/* ============================== 行 ↔ fault_card ============================== */

function toStringArray(value) {
  if (!Array.isArray(value)) return []
  return value
    .map((item) => (item == null ? '' : typeof item === 'object' ? JSON.stringify(item) : String(item)))
    .filter((item) => item !== '')
}

function normalizePart(item) {
  if (!item) return null
  if (typeof item === 'string') return { name: item, part_no: '', note: '' }
  return {
    name: String(item.name || item.part_name || '').trim(),
    part_no: String(item.part_no || item.partNo || item.no || '').trim(),
    note: String(item.note || item.remarks || '').trim(),
  }
}

/** 由 fault_card 生成 search_text（brand+model+code+title+summary+steps/parts 拼接，小写） */
export function buildSearchText(card) {
  if (!card || typeof card !== 'object') return ''
  const steps = Array.isArray(card.steps) ? card.steps : []
  const causes = Array.isArray(card.causes) ? card.causes : []
  const parts = Array.isArray(card.parts) ? card.parts.map(normalizePart).filter(Boolean) : []
  const partsText = parts
    .map((part) => [part.name, part.part_no, part.note].filter(Boolean).join(' '))
    .join(' ')
  return normalizeSearchText(
    [
      card.brand,
      card.model,
      card.code,
      card.code_key,
      card.title,
      card.fault_summary,
      steps.join(' '),
      causes.join(' '),
      partsText,
    ]
      .filter(Boolean)
      .join(' ')
  )
}

function toNullableNumber(value) {
  if (value === null || value === undefined || value === '') return null
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

function toNullableInteger(value) {
  const num = toNullableNumber(value)
  return num === null ? null : Math.trunc(num)
}

/** fault_card（服务端/离线 JSONL） → 本地 SQLite 行 */
export function cardToLocalRow(card) {
  const source = card && typeof card === 'object' ? card : {}
  const id = String(source.id || source.public_id || source.card_id || '').trim()
  const code = String(source.code || '').trim()
  const codeKey = normalizeCode(source.code_key || code)
  const steps = toStringArray(source.steps)
  const causes = toStringArray(source.causes)
  const parts = (Array.isArray(source.parts) ? source.parts : [])
    .map(normalizePart)
    .filter((part) => part && (part.name || part.part_no || part.note))
  const safetyNotes = toStringArray(source.safety_notes)
  const updatedAt =
    typeof source.updated_at === 'string' && source.updated_at
      ? source.updated_at
      : new Date().toISOString()
  const row = {
    id,
    brand: String(source.brand || '').trim(),
    model: String(source.model || '').trim(),
    code,
    code_key: codeKey,
    title: String(source.title || '').trim(),
    fault_summary: String(source.fault_summary || '').trim(),
    causes: JSON.stringify(causes),
    steps: JSON.stringify(steps),
    parts: JSON.stringify(parts),
    safety_notes: JSON.stringify(safetyNotes),
    source: String(source.source || '').trim(),
    confidence: toNullableNumber(source.confidence),
    manual_id: toNullableInteger(source.manual_id),
    page_no: toNullableInteger(source.page_no),
    search_text: '',
    updated_at: updatedAt,
  }
  row.search_text = buildSearchText({
    ...source,
    ...row,
    causes,
    steps,
    parts,
    safety_notes: safetyNotes,
  })
  return row
}

function parseJsonArray(value) {
  if (Array.isArray(value)) return value
  if (typeof value !== 'string' || !value) return []
  try {
    const parsed = JSON.parse(value)
    return Array.isArray(parsed) ? parsed : []
  } catch (e) {
    return []
  }
}

/** 本地 SQLite 行 → fault_card（页面渲染结构，与 docs/02 第 3 节字段一致） */
export function localRowToCard(row) {
  if (!row || typeof row !== 'object') return null
  const parts = parseJsonArray(row.parts)
    .map(normalizePart)
    .filter((part) => part && (part.name || part.part_no || part.note))
  return {
    id: String(row.id || ''),
    brand: String(row.brand || ''),
    model: String(row.model || ''),
    code: String(row.code || ''),
    code_key: String(row.code_key || ''),
    title: String(row.title || ''),
    fault_summary: String(row.fault_summary || ''),
    causes: parseJsonArray(row.causes).map(String),
    steps: parseJsonArray(row.steps).map(String),
    parts,
    safety_notes: parseJsonArray(row.safety_notes).map(String),
    source: String(row.source || ''),
    confidence: row.confidence === null || row.confidence === undefined ? null : Number(row.confidence),
    manual_id: row.manual_id === null || row.manual_id === undefined ? null : Number(row.manual_id),
    page_no: row.page_no === null || row.page_no === undefined ? null : Number(row.page_no),
    review_status: 'approved',
    updated_at: String(row.updated_at || ''),
    search_text: String(row.search_text || ''),
    origin: 'local',
  }
}

/* ============================== 版本单调校验 ============================== */

/** 版本比较：20261202.1 < 20261203.1；任何非数字片段按 0 处理 */
export function compareVersions(left, right) {
  const toParts = (value) => {
    const matches = String(value == null ? '' : value).match(/\d+/g)
    return matches ? matches.map((item) => Number(item)) : []
  }
  const a = toParts(left)
  const b = toParts(right)
  const length = Math.max(a.length, b.length)
  for (let i = 0; i < length; i += 1) {
    const x = a[i] || 0
    const y = b[i] || 0
    if (x !== y) return x > y ? 1 : -1
  }
  return 0
}

/**
 * 版本单调校验（禁止降级）。
 * - target > current：升级
 * - target == current：仅服务端标记 required 时允许（视为修复重装）
 * - target < current：一律拒绝（即使 required 也不降级，避免服务端回滚造成客户端数据回退）
 */
export function shouldApplyVersion(currentVersion, targetVersion, options = {}) {
  const target = String(targetVersion || '').trim()
  const current = String(currentVersion || '').trim()
  if (!target) return { ok: false, action: 'invalid', reason: '离线包缺少版本号' }
  if (!current) return { ok: true, action: 'initial', reason: '' }
  const cmp = compareVersions(target, current)
  if (cmp > 0) return { ok: true, action: 'upgrade', reason: '' }
  if (cmp === 0) {
    return options.required
      ? { ok: true, action: 'repair', reason: '服务端标记 required，允许同版本重装' }
      : { ok: false, action: 'same', reason: '已是最新版本' }
  }
  return { ok: false, action: 'downgrade', reason: `服务端版本 ${target} 低于本地 ${current}，已拒绝降级` }
}

/* ============================== 增量应用计划 ============================== */

/**
 * 构建增量/全量应用计划（同步模块在「下载 → MD5 → decompress → JSONL 解析」之后调用）
 * @param {object} input
 * @param {string} input.version 目标版本
 * @param {string} [input.baseVersion] 增量基线（null/空 = 全量）
 * @param {Array<object>} input.cards JSONL 解析出的 fault_card 列表
 * @param {Array<string>} [input.deletes] 要删除的本地 id
 * @param {boolean} [input.full] 是否全量（全量时按 stage 内容整体替换）
 */
export function buildApplyPlan(input = {}) {
  const version = String(input.version || '').trim()
  if (!version) throw new Error('离线包缺少版本号，已中止应用')
  const full = Boolean(input.full)
  const rowsById = new Map()
  let invalidRows = 0
  for (const card of input.cards || []) {
    if (!card || typeof card !== 'object') {
      invalidRows += 1
      continue
    }
    const row = cardToLocalRow(card)
    if (!row.id) {
      invalidRows += 1
      continue
    }
    rowsById.set(row.id, row)
  }
  if (invalidRows > 0 && rowsById.size === 0) {
    throw new Error('离线包内容无法解析出任何有效故障卡，已中止应用')
  }
  const rows = Array.from(rowsById.values())
  const deleteIds = []
  if (!full) {
    for (const id of input.deletes || []) {
      const key = String(id == null ? '' : id).trim()
      if (key && !rowsById.has(key) && !deleteIds.includes(key)) deleteIds.push(key)
    }
  }
  return {
    version,
    baseVersion: String(input.baseVersion || '').trim(),
    full,
    rows,
    cards: rows.map(localRowToCard),
    deleteIds,
    invalidRows,
    counts: {
      upserts: rows.length,
      deletes: deleteIds.length,
      invalid: invalidRows,
    },
  }
}

/* ============================== 本地检索打分 ============================== */

export function scoreLocalCard(card, plan) {
  if (!card || !plan || !plan.valid) return 0
  const searchText = String(card.search_text || buildSearchText(card)).toLowerCase()
  const brand = normalizeSearchText(card.brand)
  const model = normalizeSearchText(card.model)
  const codeKey = normalizeCode(card.code_key || card.code)
  let score = 0

  if (plan.codeKeys.length && codeKey && plan.codeKeys.includes(codeKey)) score += 100
  if (brand && plan.normalized.includes(brand)) score += 45
  if (model && plan.normalized.includes(model)) score += 45

  for (const token of plan.tokens || []) {
    const normalized = normalizeSearchText(token)
    if (!normalized) continue
    if (brand && (brand === normalized || brand.includes(normalized) || normalized.includes(brand))) {
      score += 30
      continue
    }
    if (model && (model === normalized || model.includes(normalized) || normalized.includes(model))) {
      score += 30
      continue
    }
    if (searchText.includes(normalized)) score += 8
  }

  if (plan.normalized.length >= 2 && searchText.includes(plan.normalized)) score += 20
  return score
}

function sortRanked(left, right) {
  if (right.score !== left.score) return right.score - left.score
  return String(right.card.updated_at || '').localeCompare(String(left.card.updated_at || ''))
}

/** 纯内存版本地检索（H5 适配器 / Node 测试使用） */
export function memoryLocalSearch(cards, rawQuery, options = {}) {
  const limit = Math.max(1, Math.min(50, Number(options.limit) || 20))
  const plan = parseSearchQuery(rawQuery, options)
  if (!plan.valid) return { cards: [], plan, strategies: [], ftsAvailable: false }
  const ranked = []
  for (const card of cards || []) {
    const score = scoreLocalCard(card, plan)
    if (score > 0) ranked.push({ card, score })
  }
  ranked.sort(sortRanked)
  return {
    cards: ranked.slice(0, limit).map((item) => item.card),
    scores: ranked.slice(0, limit).map((item) => item.score),
    plan,
    strategies: ['memory'],
    ftsAvailable: false,
  }
}

/* ============================== runner 执行层 ============================== */

export async function getMetaWithRunner(runner, key) {
  const row = await runner.queryOne(SQL.SELECT_META_ONE, [String(key)])
  return row ? row.value : null
}

export async function getAllMetaWithRunner(runner) {
  const rows = (await runner.queryAll(SQL.SELECT_META_ALL)) || []
  const meta = {}
  for (const row of rows) meta[row.key] = row.value
  return meta
}

export async function setMetaWithRunner(runner, entries) {
  const pairs = entries && typeof entries === 'object' ? entries : {}
  for (const [key, value] of Object.entries(pairs)) {
    await runner.execute(SQL.UPSERT_META, [String(key), value === null || value === undefined ? '' : String(value)])
  }
}

export async function addSyncLogWithRunner(runner, entry = {}) {
  await runner.execute(SQL.INSERT_SYNC_LOG, [
    String(entry.version || ''),
    String(entry.status || ''),
    String(entry.detail || '').slice(0, 2000),
    String(entry.created_at || new Date().toISOString()),
  ])
}

export async function getRecentSyncLogWithRunner(runner, limit = 10) {
  return (await runner.queryAll(SQL.SELECT_SYNC_LOG, [Math.max(1, Number(limit) || 10)])) || []
}

async function addFtsUnavailableLog(runner, detail) {
  try {
    await addSyncLogWithRunner(runner, { version: '', status: 'fts_unavailable', detail })
  } catch (e) {
    // 记录失败不影响主流程
  }
}

/**
 * 初始化数据库：PRAGMA → 表/索引 → FTS5（不可用则降级）→ meta
 * @returns {Promise<{ftsAvailable:boolean,walEnabled:boolean,warnings:string[],meta:object}>}
 */
export async function initDatabaseWithRunner(runner, options = {}) {
  const warnings = []
  let walEnabled = false

  for (const pragma of PRAGMA_STATEMENTS) {
    try {
      await runner.exec(pragma)
      if (/journal_mode/i.test(pragma)) {
        try {
          const row = await runner.queryOne('PRAGMA journal_mode')
          walEnabled = String((row && (row.journal_mode || row['journal_mode'])) || '').toLowerCase() === 'wal'
        } catch (e) {
          warnings.push(`读取 journal_mode 失败: ${e.message}`)
        }
      }
    } catch (error) {
      warnings.push(`PRAGMA 执行失败（继续）: ${pragma} - ${error.message}`)
    }
  }

  for (const statement of [...CREATE_TABLE_STATEMENTS, ...CREATE_INDEX_STATEMENTS]) {
    await runner.exec(statement)
  }

  let ftsAvailable = true
  for (const statement of CREATE_FTS_STATEMENTS) {
    try {
      await runner.exec(statement)
    } catch (error) {
      ftsAvailable = false
      warnings.push(`FTS5 不可用，已降级 LIKE: ${error.message}`)
      break
    }
  }
  if (!ftsAvailable) await addFtsUnavailableLog(runner, warnings[warnings.length - 1] || 'FTS5 create failed')

  const previousSchema = await getMetaWithRunner(runner, 'schema_version').catch(() => null)
  await setMetaWithRunner(runner, {
    schema_version: LOCAL_SCHEMA_VERSION,
    fts_available: ftsAvailable ? '1' : '0',
    wal_enabled: walEnabled ? '1' : '0',
    initialized_at: (await getMetaWithRunner(runner, 'initialized_at').catch(() => null)) || new Date().toISOString(),
  })
  if (previousSchema && String(previousSchema) !== LOCAL_SCHEMA_VERSION) {
    warnings.push(`本地库 schema 版本 ${previousSchema} → ${LOCAL_SCHEMA_VERSION}，建议全量重建离线库`)
  }

  const meta = await getAllMetaWithRunner(runner)
  return { ftsAvailable, walEnabled, warnings, meta }
}

/**
 * 本地检索：FTS5 优先 + brand/model/code_key 匹配 + LIKE 模糊兜底
 * @returns {Promise<{cards:Array<object>,plan:object,strategies:string[],ftsAvailable:boolean,errors:string[]}>}
 */
export async function searchLocalWithRunner(runner, rawQuery, options = {}) {
  const limit = Math.max(1, Math.min(50, Number(options.limit) || 20))
  const plan = parseSearchQuery(rawQuery, options)
  const errors = []
  if (!plan.valid) return { cards: [], plan, strategies: [], ftsAvailable: options.ftsAvailable !== false, errors }

  let ftsAvailable = options.ftsAvailable !== false
  if (ftsAvailable) {
    const flag = await getMetaWithRunner(runner, 'fts_available').catch(() => null)
    if (flag === '0') ftsAvailable = false
  }

  const found = new Map()
  const strategies = []
  const addRows = (rows) => {
    for (const row of rows || []) {
      if (row && row.id && !found.has(row.id)) found.set(row.id, row)
    }
  }

  // 1) code_key 精确
  if (plan.codeKeys.length) {
    try {
      const rows = await runner.queryAll(
        sqlWithIn(SQL.SELECT_BY_CODE_KEYS, plan.codeKeys.length),
        [...plan.codeKeys, limit * 2]
      )
      if (rows && rows.length) {
        strategies.push('code_key')
        addRows(rows)
      }
    } catch (error) {
      errors.push(`code_key 查询失败: ${error.message}`)
    }
  }

  // 2) brand / model 匹配
  for (const token of plan.tokens.slice(0, 4)) {
    try {
      const contains = likeContains(token)
      const rows = await runner.queryAll(SQL.SELECT_BY_BRAND_MODEL, [
        contains,
        contains,
        token,
        token,
        token,
        token,
        limit,
      ])
      if (rows && rows.length) {
        if (!strategies.includes('brand_model')) strategies.push('brand_model')
        addRows(rows)
      }
    } catch (error) {
      errors.push(`brand/model 查询失败: ${error.message}`)
      break
    }
  }

  // 3) FTS5（优先）
  if (ftsAvailable && plan.ftsQuery) {
    try {
      const rows = await runner.queryAll(SQL.SELECT_FTS, [plan.ftsQuery, Math.max(limit * 3, 20)])
      if (rows && rows.length) {
        strategies.push('fts5')
        addRows(rows)
      }
    } catch (error) {
      ftsAvailable = false
      errors.push(`FTS5 查询失败，降级 LIKE: ${error.message}`)
      await addFtsUnavailableLog(runner, error.message)
    }
  }

  // 4) LIKE 模糊兜底（结果不足时补召回）
  if (found.size < limit) {
    const patterns = []
    for (const token of plan.likeTokens) {
      const pattern = `%${escapeLike(token)}%`
      if (!patterns.includes(pattern)) patterns.push(pattern)
    }
    if (plan.likeTokens.length > 0 && plan.phraseLike && !patterns.includes(plan.phraseLike)) {
      patterns.push(plan.phraseLike)
    }
    for (const pattern of patterns.slice(0, 6)) {
      try {
        const rows = await runner.queryAll(SQL.SELECT_LIKE, [pattern, limit])
        if (rows && rows.length) {
          if (!strategies.includes('like')) strategies.push('like')
          addRows(rows)
        }
      } catch (error) {
        errors.push(`LIKE 查询失败: ${error.message}`)
        break
      }
    }
  }

  const ranked = []
  for (const row of found.values()) {
    const card = localRowToCard(row)
    const score = scoreLocalCard(card, plan)
    if (score > 0) ranked.push({ card, score })
  }
  ranked.sort(sortRanked)

  return {
    cards: ranked.slice(0, limit).map((item) => item.card),
    scores: ranked.slice(0, limit).map((item) => item.score),
    plan,
    strategies,
    ftsAvailable,
    errors,
  }
}

/** 本地库统计（设置页/首页离线状态条） */
export async function getLocalStatsWithRunner(runner) {
  const row = (await runner.queryOne(SQL.SELECT_COUNT)) || {}
  const meta = await getAllMetaWithRunner(runner)
  return {
    cardCount: Number(row.count) || 0,
    latestUpdatedAt: row.updated_at || '',
    version: meta.offline_version || '',
    lastSyncAt: meta.last_sync_at || '',
    schemaVersion: meta.schema_version || '',
    ftsAvailable: meta.fts_available !== '0',
    walEnabled: meta.wal_enabled === '1',
  }
}

/**
 * 事务应用增量/全量计划：先写 stage 临时表 → BEGIN → upsert/delete/FTS 同步 → meta 版本 → COMMIT
 * 失败 ROLLBACK，旧数据与旧版本保持不变。
 *
 * @param {object} runner
 * @param {object} plan buildApplyPlan() 的返回值
 * @param {object} [options] { ftsAvailable, meta, hooks: { beforeCommit } }
 */
export async function applyOfflinePlanWithRunner(runner, plan, options = {}) {
  if (!plan || !plan.version) throw new Error('增量计划缺少版本号，已中止应用')
  const ftsAvailable = options.ftsAvailable !== false
  const hooks = options.hooks || {}
  const rows = Array.isArray(plan.rows) ? plan.rows : []
  const deleteIds = Array.isArray(plan.deleteIds) ? plan.deleteIds : []

  await runner.exec(CREATE_STAGE_STATEMENT)
  try {
    await runner.exec(CLEAR_STAGE_STATEMENT)
    for (const row of rows) {
      await runner.execute(
        SQL.INSERT_STAGE,
        CARD_COLUMNS.map((column) => (row[column] === undefined ? null : row[column]))
      )
    }
    const staged = (await runner.queryOne(`SELECT COUNT(*) AS count FROM ${STAGE_TABLE}`)) || {}
    if (Number(staged.count) !== rows.length) {
      throw new Error(`临时表行数不一致（期望 ${rows.length}，实际 ${staged.count}）`)
    }

    await runner.exec('BEGIN IMMEDIATE')
    try {
      if (rows.length) {
        await runner.exec(SQL.UPSERT_FROM_STAGE)
        if (ftsAvailable) {
          await runner.exec(SQL.FTS_DELETE_BY_STAGE)
          await runner.exec(SQL.FTS_INSERT_FROM_STAGE)
        }
      }
      if (plan.full) {
        if (ftsAvailable) await runner.exec(SQL.FTS_DELETE_NOT_IN_STAGE)
        await runner.exec(SQL.DELETE_NOT_IN_STAGE)
      } else if (deleteIds.length) {
        if (ftsAvailable) {
          await runner.execute(sqlWithIn(SQL.FTS_DELETE_BY_IDS, deleteIds.length), deleteIds)
        }
        await runner.execute(sqlWithIn(SQL.DELETE_BY_IDS, deleteIds.length), deleteIds)
      }

      const countRow = (await runner.queryOne(SQL.SELECT_COUNT)) || {}
      const cardCount = Number(countRow.count) || 0
      const now = new Date().toISOString()
      const metaPairs = {
        offline_version: plan.version,
        card_count: String(cardCount),
        last_sync_at: now,
        schema_version: LOCAL_SCHEMA_VERSION,
        ...(options.meta || {}),
      }
      await setMetaWithRunner(runner, metaPairs)

      if (typeof hooks.beforeCommit === 'function') {
        await hooks.beforeCommit({ runner, plan, cardCount })
      }
      await runner.exec('COMMIT')
      return {
        ok: true,
        version: plan.version,
        cardCount,
        upserts: rows.length,
        deletes: plan.full ? 'full' : deleteIds.length,
        full: Boolean(plan.full),
      }
    } catch (error) {
      try {
        await runner.exec('ROLLBACK')
      } catch (rollbackError) {
        // 忽略回滚失败，向外抛原始错误
      }
      throw new Error(`应用离线包失败（已回滚，保留旧版本）: ${error.message}`)
    }
  } finally {
    try {
      await runner.exec(CLEAR_STAGE_STATEMENT)
    } catch (error) {
      // 清理 stage 失败不影响主流程
    }
  }
}

/** 清空本地故障库（保留 schema；设置页「清理缓存」/数据库损坏重建后使用） */
export async function resetLocalDataWithRunner(runner, options = {}) {
  const ftsAvailable = options.ftsAvailable !== false
  await runner.exec('BEGIN IMMEDIATE')
  try {
    if (ftsAvailable) await runner.exec(SQL.DELETE_ALL_FTS)
    await runner.exec(SQL.DELETE_ALL_CARDS)
    await runner.exec(SQL.DELETE_SYNC_LOG)
    await runner.exec(SQL.DELETE_META)
    await runner.exec('COMMIT')
  } catch (error) {
    try {
      await runner.exec('ROLLBACK')
    } catch (rollbackError) {
      // ignore
    }
    throw error
  }
}

export default {
  LOCAL_SCHEMA_VERSION,
  PRAGMA_STATEMENTS,
  SQL,
  CARD_COLUMNS,
  normalizeCode,
  normalizeSearchText,
  parseSearchQuery,
  buildSearchText,
  cardToLocalRow,
  localRowToCard,
  compareVersions,
  shouldApplyVersion,
  buildApplyPlan,
  scoreLocalCard,
  memoryLocalSearch,
  initDatabaseWithRunner,
  searchLocalWithRunner,
  getLocalStatsWithRunner,
  applyOfflinePlanWithRunner,
  resetLocalDataWithRunner,
}
