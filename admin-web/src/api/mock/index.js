import { ApiError } from '../errors'
import {
  CHUNK_SIZE,
  buildManifest,
  computeAiStats,
  computeAlerts,
  computeOfflineStats,
  computeOverview,
  createMockWorld,
  countLinesInFileText,
  filterLogs,
  makeFaultCardsCsv,
  makeLogsCsv,
  maskCacheKey,
  paginate,
  rangeBounds,
} from '../mockData'

/**
 * 内置演示 API：与 docs/02 第 6 节 /api/v1/admin 契约对齐。
 * 内存状态随会话变化（审核、发布、编辑、设置保存等），刷新后重置。
 */

const DEMO_USER = { username: 'admin', display_name: '演示管理员', role: 'admin' }
const DEMO_USERNAME = 'admin'
const DEMO_PASSWORD = 'admin123'

let world = null

function getWorld() {
  if (!world) {
    world = createMockWorld()
    // 刷新页面后保留演示登录态（与 pinia/sessionStorage 对齐）
    try {
      if (typeof sessionStorage !== 'undefined') {
        const raw = sessionStorage.getItem('mh_admin_user')
        if (raw) {
          const user = JSON.parse(raw)
          if (user && user.username) world.session = { user }
        }
      }
    } catch (err) {
      /* ignore */
    }
  }
  return world
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function delay() {
  return sleep(90 + Math.floor(Math.random() * 180))
}

function mockError(status, code, message) {
  return new ApiError(message, { status, code, mock: true })
}

function nowIso() {
  return new Date().toISOString()
}

function toBool(value) {
  return value === true || value === 'true' || value === 1 || value === '1'
}

function toNumber(value, fallback = 0) {
  const num = Number(value)
  return Number.isFinite(num) ? num : fallback
}

function pageParams(params) {
  return {
    page: Math.max(1, toNumber(params.page, 1)),
    page_size: Math.max(1, Math.min(200, toNumber(params.page_size, 20))),
  }
}

function findAiRecord(id) {
  const w = getWorld()
  const record = w.aiRecords.find((item) => String(item.id) === String(id))
  if (!record) throw mockError(404, 'not_found', 'AI 兜底记录不存在')
  return record
}

function findFaultCard(id) {
  const w = getWorld()
  const card = w.faultCards.find((item) => String(item.id) === String(id))
  if (!card) throw mockError(404, 'not_found', '故障卡不存在')
  return card
}

function findOfflineVersion(id) {
  const w = getWorld()
  const version = w.offlineVersions.find((item) => String(item.id) === String(id))
  if (!version) throw mockError(404, 'not_found', '离线库版本不存在')
  return version
}

function nextFaultCardId() {
  const w = getWorld()
  return Math.max(2000, ...w.faultCards.map((card) => Number(card.id) || 0)) + 1
}

function normalizeCodeKey(code) {
  return String(code || '')
    .replace(/[\s-]/g, '')
    .toUpperCase()
}

function invalidateCacheFor(record) {
  const w = getWorld()
  const query = String(record.request_query || '')
  const before = w.cacheKeys.length
  const removed = []
  w.cacheKeys = w.cacheKeys.filter((item) => {
    const key = String(item.key || '')
    const matched =
      (record.model && key.includes(record.model)) ||
      (record.brand && key.includes(record.brand)) ||
      (query && key.includes(query.slice(0, 8)))
    if (matched) removed.push(maskCacheKey(key))
    return !matched
  })
  const fallback = [
    `mh:v2:search:q:${query.slice(0, 8)}***`,
    `mh:v2:fault:${record.brand || 'unknown'}:${(record.model || 'model').slice(0, 3)}***`,
  ]
  const keys = removed.length ? removed.slice(0, 5) : fallback
  return {
    invalidated: before - w.cacheKeys.length,
    keys,
  }
}

function approveRecord(record, reviewNote = '') {
  const w = getWorld()
  if (record.status !== 'pending') {
    throw mockError(409, 'conflict', '该记录已审核，不能重复通过')
  }
  const payload = record.payload || {}
  const now = nowIso()
  const card = {
    id: nextFaultCardId(),
    public_id: `fc_${Math.random().toString(16).slice(2, 14)}`,
    brand: record.brand || '',
    model: record.model || '',
    code: record.code || '',
    code_key: normalizeCodeKey(record.code),
    title: payload.title || `${record.brand || ''} ${record.model || ''} 故障处理`.trim(),
    fault_summary: payload.fault_summary || '',
    causes: Array.isArray(payload.causes) ? payload.causes : [],
    steps: Array.isArray(payload.steps) ? payload.steps : [],
    parts: Array.isArray(payload.parts) ? payload.parts : [],
    safety_notes: Array.isArray(payload.safety_notes) ? payload.safety_notes : [],
    source: 'ai_reviewed',
    review_status: 'published',
    confidence: payload.confidence ?? null,
    manual_id: null,
    page_no: null,
    ai_record_id: record.id,
    created_at: now,
    updated_at: now,
    created_by: 'admin',
    updated_by: 'admin',
    legacy_manual_id: null,
    legacy_page_no: null,
  }
  w.faultCards.unshift(card)
  record.status = 'approved'
  record.review_note = reviewNote || '审核通过，写入正式库'
  record.reviewed_by = 'admin'
  record.reviewed_at = now
  record.fault_card_id = card.id
  const cache = invalidateCacheFor(record)
  return {
    ok: true,
    fault_card_id: card.id,
    fault_card_public_id: card.public_id,
    invalidated_cache_keys: cache.keys,
    invalidated_count: cache.invalidated,
    message: '审核通过：已写入正式库并失效相关缓存，将在下次离线库发布时进入增量包',
  }
}

/* ------------------------------------------------------------------ */
/* 各模块处理                                                           */
/* ------------------------------------------------------------------ */

function handleAuth(method, path, params, body) {
  const w = getWorld()
  if (method === 'POST' && path === '/auth/login') {
    const username = String((body && body.username) || '').trim()
    const password = String((body && body.password) || '')
    if (!username || !password) {
      throw mockError(400, 'bad_request', '请输入用户名和密码')
    }
    if (username !== DEMO_USERNAME || password !== DEMO_PASSWORD) {
      throw mockError(
        401,
        'auth_failed',
        '用户名或密码错误（演示模式账号：admin / admin123）',
      )
    }
    w.session = { user: { ...DEMO_USER } }
    return { ok: true, user: { ...DEMO_USER } }
  }
  if (method === 'POST' && path === '/auth/logout') {
    w.session = null
    return { ok: true }
  }
  if (method === 'GET' && path === '/auth/me') {
    if (!w.session) throw mockError(401, 'auth_required', '未登录或会话已失效')
    return { ok: true, user: { ...w.session.user } }
  }
  if (method === 'GET' && path === '/health') {
    return {
      ok: true,
      status: 'ok',
      service: 'manual-query-admin-api (demo)',
      version: '2.0.0-demo',
      uptime_s: Math.floor((Date.now() - w.createdAt) / 1000),
      dependencies: {
        postgres: { status: 'ok', detail: '演示数据（未连接数据库）' },
        redis: { status: 'ok', detail: '演示数据（未连接 Redis）' },
        legacy: { status: 'ok', detail: '演示数据（旧引擎未连接）' },
        ai: { status: 'ok', circuit: 'closed', detail: '演示数据（未调用模型）' },
      },
    }
  }
  return null
}

function aiRecordSummary(record) {
  return {
    id: record.id,
    public_id: record.public_id,
    query: record.request_query,
    request_query: record.request_query,
    normalized_query: record.normalized_query,
    brand: record.brand,
    model: record.model,
    code: record.code,
    model_name: record.model_name,
    provider: record.provider,
    latency_ms: record.latency_ms,
    prompt_tokens: record.prompt_tokens,
    completion_tokens: record.completion_tokens,
    status: record.status,
    source: record.source,
    validation_warnings: record.validation_warnings,
    review_note: record.review_note,
    reviewed_by: record.reviewed_by,
    reviewed_at: record.reviewed_at,
    fault_card_id: record.fault_card_id,
    created_at: record.created_at,
    payload: record.payload,
  }
}

function handleAiRecords(method, path, params, body) {
  const w = getWorld()
  if (method === 'GET' && path === '/ai-records/stats') {
    return { ok: true, ...computeAiStats(w) }
  }
  if (method === 'POST' && path === '/ai-records/batch-approve') {
    const ids = Array.isArray(body && body.ids) ? body.ids : []
    if (!ids.length) throw mockError(400, 'bad_request', '请选择要审核通过的记录')
    if (ids.length > 100) throw mockError(400, 'bad_request', '单次批量审核最多 100 条')
    const approved = []
    const failed = []
    ids.forEach((id) => {
      try {
        const record = findAiRecord(id)
        const result = approveRecord(record, (body && body.review_note) || '批量审核通过')
        approved.push(result.fault_card_id)
      } catch (err) {
        failed.push({ id, error: err.message })
      }
    })
    return {
      ok: true,
      approved_count: approved.length,
      approved,
      failed,
      message: `批量审核完成：通过 ${approved.length} 条${failed.length ? `，失败 ${failed.length} 条` : ''}`,
    }
  }
  if (method === 'GET' && path === '/ai-records') {
    const status = String(params.status || '')
    const keyword = String(params.q || '').trim().toLowerCase()
    const brand = String(params.brand || '').trim()
    const { page, page_size } = pageParams(params)
    let records = w.aiRecords.slice()
    if (status && status !== 'all') records = records.filter((record) => record.status === status)
    if (brand) records = records.filter((record) => String(record.brand).includes(brand))
    if (keyword) {
      records = records.filter((record) =>
        `${record.request_query} ${record.brand} ${record.model} ${record.code}`
          .toLowerCase()
          .includes(keyword),
      )
    }
    if (params.date_from) {
      const from = Date.parse(params.date_from)
      if (!Number.isNaN(from)) records = records.filter((record) => Date.parse(record.created_at) >= from)
    }
    if (params.date_to) {
      const to = Date.parse(params.date_to)
      if (!Number.isNaN(to)) records = records.filter((record) => Date.parse(record.created_at) <= to)
    }
    const start = (page - 1) * page_size
    return {
      ok: true,
      items: records.slice(start, start + page_size).map(aiRecordSummary),
      total: records.length,
      page,
      page_size,
    }
  }
  const detailMatch = path.match(/^\/ai-records\/([\w-]+)$/)
  if (detailMatch && method === 'GET') {
    const record = findAiRecord(detailMatch[1])
    return { ok: true, record }
  }
  if (detailMatch && method === 'PUT') {
    const record = findAiRecord(detailMatch[1])
    if (record.status !== 'pending') {
      throw mockError(409, 'conflict', '仅待审核记录可编辑')
    }
    const payload = { ...record.payload }
    const editable = ['title', 'fault_summary', 'causes', 'steps', 'parts', 'safety_notes', 'confidence']
    editable.forEach((key) => {
      if (body && Object.prototype.hasOwnProperty.call(body, key)) {
        payload[key] = body[key]
      }
    })
    if (typeof payload.confidence === 'string' && payload.confidence !== '') {
      payload.confidence = Number(payload.confidence)
    }
    record.payload = payload
    return { ok: true, record, message: 'AI 归一化内容已保存（尚未入库）' }
  }
  const approveMatch = path.match(/^\/ai-records\/([\w-]+)\/approve$/)
  if (approveMatch && method === 'POST') {
    const record = findAiRecord(approveMatch[1])
    return approveRecord(record, (body && body.review_note) || '')
  }
  const rejectMatch = path.match(/^\/ai-records\/([\w-]+)\/reject$/)
  if (rejectMatch && method === 'POST') {
    const record = findAiRecord(rejectMatch[1])
    const reason = String((body && body.reason) || '').trim()
    if (!reason) throw mockError(400, 'bad_request', '请填写驳回原因')
    if (record.status !== 'pending') throw mockError(409, 'conflict', '该记录已审核，不能重复驳回')
    record.status = 'rejected'
    record.review_note = reason
    record.reviewed_by = 'admin'
    record.reviewed_at = nowIso()
    return { ok: true, record, message: '已驳回，记录保留备查，不再作为缓存返回' }
  }
  return null
}

function handleFaultCards(method, path, params, body) {
  const w = getWorld()
  if (method === 'GET' && path === '/fault-cards/export.csv') {
    const cards = filterFaultCards(params)
    return new Blob([makeFaultCardsCsv(cards)], { type: 'text/csv;charset=utf-8' })
  }
  if (method === 'POST' && path === '/fault-cards/import') {
    return importFaultCards(body)
  }
  if (method === 'GET' && path === '/fault-cards') {
    const cards = filterFaultCards(params)
    const { page, page_size } = pageParams(params)
    const start = (page - 1) * page_size
    return {
      ok: true,
      items: cards.slice(start, start + page_size),
      total: cards.length,
      page,
      page_size,
    }
  }
  if (method === 'POST' && path === '/fault-cards') {
    const now = nowIso()
    const payload = body || {}
    if (!String(payload.fault_summary || '').trim() && !String(payload.title || '').trim()) {
      throw mockError(422, 'validation_error', '请至少填写故障说明或标题')
    }
    const status = payload.review_status || payload.status || 'draft'
    const card = {
      id: nextFaultCardId(),
      public_id: `fc_${Math.random().toString(16).slice(2, 14)}`,
      brand: payload.brand || '',
      model: payload.model || '',
      code: payload.code || '',
      code_key: normalizeCodeKey(payload.code),
      title: payload.title || '',
      fault_summary: payload.fault_summary || '',
      causes: Array.isArray(payload.causes) ? payload.causes : [],
      steps: Array.isArray(payload.steps) ? payload.steps : [],
      parts: Array.isArray(payload.parts) ? payload.parts : [],
      safety_notes: Array.isArray(payload.safety_notes) ? payload.safety_notes : [],
      source: payload.source || 'manual',
      review_status: status === 'published' ? 'published' : 'draft',
      confidence: payload.confidence ?? null,
      manual_id: payload.manual_id ?? null,
      page_no: payload.page_no ?? null,
      ai_record_id: null,
      created_at: now,
      updated_at: now,
      created_by: 'admin',
      updated_by: 'admin',
      legacy_manual_id: null,
      legacy_page_no: null,
    }
    w.faultCards.unshift(card)
    return { ok: true, fault_card: card, message: '故障卡已创建' }
  }
  const idMatch = path.match(/^\/fault-cards\/([\w-]+)$/)
  if (idMatch && method === 'PUT') {
    const card = findFaultCard(idMatch[1])
    const payload = body || {}
    const fields = [
      'brand',
      'model',
      'code',
      'title',
      'fault_summary',
      'causes',
      'steps',
      'parts',
      'safety_notes',
      'confidence',
      'review_status',
      'source',
    ]
    fields.forEach((key) => {
      if (Object.prototype.hasOwnProperty.call(payload, key)) card[key] = payload[key]
    })
    if (Object.prototype.hasOwnProperty.call(payload, 'code')) {
      card.code_key = normalizeCodeKey(card.code)
    }
    if (card.review_status === 'published' || card.review_status === 'draft' || card.review_status === 'archived') {
      // 保持契约字段名
    } else {
      card.review_status = card.review_status || 'draft'
    }
    card.updated_at = nowIso()
    card.updated_by = 'admin'
    const cache = invalidateCacheFor({ request_query: card.title, brand: card.brand, model: card.model })
    return {
      ok: true,
      fault_card: card,
      invalidated_cache_keys: cache.keys,
      message: '故障卡已保存，相关缓存已失效',
    }
  }
  if (idMatch && method === 'DELETE') {
    const card = findFaultCard(idMatch[1])
    card.review_status = 'archived'
    card.updated_at = nowIso()
    card.updated_by = 'admin'
    return { ok: true, message: '故障卡已归档（软删除）' }
  }
  const publishMatch = path.match(/^\/fault-cards\/([\w-]+)\/publish$/)
  if (publishMatch && method === 'POST') {
    const card = findFaultCard(publishMatch[1])
    if (card.review_status === 'archived') {
      throw mockError(409, 'conflict', '已归档的故障卡不能直接发布，请先恢复')
    }
    card.review_status = 'published'
    card.updated_at = nowIso()
    card.updated_by = 'admin'
    return { ok: true, fault_card: card, message: '已发布到正式库，相关缓存已失效' }
  }
  return null
}

function filterFaultCards(params = {}) {
  const w = getWorld()
  let cards = w.faultCards.slice()
  const keyword = String(params.q || '').trim().toLowerCase()
  const brand = String(params.brand || '').trim()
  const model = String(params.model || '').trim()
  const code = String(params.code || '').trim()
  const status = String(params.status || '')
  if (keyword) {
    cards = cards.filter((card) =>
      `${card.title} ${card.brand} ${card.model} ${card.code} ${card.fault_summary}`
        .toLowerCase()
        .includes(keyword),
    )
  }
  if (brand) cards = cards.filter((card) => String(card.brand).includes(brand))
  if (model) cards = cards.filter((card) => String(card.model).toLowerCase().includes(model.toLowerCase()))
  if (code) cards = cards.filter((card) => String(card.code).toLowerCase().includes(code.toLowerCase()))
  if (status && status !== 'all') cards = cards.filter((card) => card.review_status === status)
  return cards.sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))
}

async function importFaultCards(body) {
  let file = null
  if (body && typeof body.get === 'function') {
    file = body.get('file') || body.get('files')
  }
  let accepted = 0
  let total = 0
  const errors = []
  if (file && typeof file.text === 'function') {
    try {
      const text = await file.text()
      const lines = countLinesInFileText(text)
      total = Math.max(0, lines - 1)
      accepted = Math.max(0, total - Math.min(3, Math.floor(total / 6)))
      if (total === 0) {
        errors.push({ line: 0, error: '文件为空或只有表头，未导入任何数据' })
      } else {
        const rejectedCount = total - accepted
        for (let i = 0; i < rejectedCount; i += 1) {
          errors.push({
            line: Math.min(total, 8 + i * 11),
            error: i % 2 === 0 ? '缺少 fault_summary 字段，已跳过' : 'code_key 归一化失败，已跳过',
          })
        }
      }
    } catch (err) {
      errors.push({ line: 0, error: '无法读取上传文件' })
    }
  } else {
    throw mockError(400, 'bad_request', '请选择要导入的 CSV / JSONL 文件')
  }
  return {
    ok: true,
    job_id: `job_${Date.now().toString(36)}`,
    accepted,
    rejected: total - accepted,
    total,
    errors,
    message: `导入任务已创建：接受 ${accepted} 条，拒绝 ${total - accepted} 条`,
  }
}

function handleOffline(method, path, params, body) {
  const w = getWorld()
  if (method === 'GET' && path === '/offline/versions') {
    return w.offlineVersions
      .slice()
      .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
      .map((version) => ({ ...version }))
  }
  if (method === 'POST' && path === '/offline/versions/build') {
    const now = new Date()
    const datePart = `${now.getFullYear()}${String(now.getMonth() + 1).padStart(2, '0')}${String(
      now.getDate(),
    ).padStart(2, '0')}`
    const sameDay = w.offlineVersions.filter((version) => version.version.startsWith(datePart))
    const versionText = `${datePart}.${sameDay.length + 1}`
    const latestPublished = w.offlineVersions
      .filter((version) => version.status === 'published')
      .sort((a, b) => Date.parse(b.published_at || b.created_at) - Date.parse(a.published_at || a.created_at))[0]
    const publishedCards = w.faultCards.filter((card) => card.review_status === 'published').length
    const baseVersion = (body && body.base_version) || (latestPublished ? latestPublished.version : null)
    const adds = Math.max(1, publishedCards - (latestPublished ? latestPublished.card_count : 0))
    const updates = Math.max(0, Math.round(adds * 0.3))
    const deletes = 0
    const cardCount = latestPublished ? latestPublished.card_count + adds : publishedCards
    const sizeBytes = cardCount * 18500
    const newVersion = {
      id: Math.max(5000, ...w.offlineVersions.map((version) => Number(version.id) || 0)) + 1,
      version: versionText,
      status: 'draft',
      base_version: baseVersion,
      card_count: cardCount,
      adds,
      updates,
      deletes,
      size_bytes: sizeBytes,
      chunk_count: Math.max(1, Math.ceil(sizeBytes / CHUNK_SIZE)),
      created_at: nowIso(),
      published_at: null,
      notes: (body && body.notes) || '由离线库版本管理页触发的构建任务（演示数据）',
    }
    w.offlineVersions.unshift(newVersion)
    return { ok: true, version: newVersion, message: `草稿版本 ${versionText} 已构建` }
  }
  const publishMatch = path.match(/^\/offline\/versions\/([\w-]+)\/publish$/)
  if (publishMatch && method === 'POST') {
    const version = findOfflineVersion(publishMatch[1])
    if (version.status === 'archived') throw mockError(409, 'conflict', '已归档版本不能再发布')
    w.offlineVersions.forEach((item) => {
      if (item.status === 'published' && item.id !== version.id) item.status = 'archived'
    })
    version.status = 'published'
    version.published_at = nowIso()
    return { ok: true, version, message: `版本 ${version.version} 已发布为最新版本` }
  }
  const archiveMatch = path.match(/^\/offline\/versions\/([\w-]+)\/archive$/)
  if (archiveMatch && method === 'POST') {
    const version = findOfflineVersion(archiveMatch[1])
    version.status = 'archived'
    return { ok: true, version, message: `版本 ${version.version} 已归档` }
  }
  const manifestMatch = path.match(/^\/offline\/versions\/([\w-]+)\/manifest$/)
  if (manifestMatch && method === 'GET') {
    const version = findOfflineVersion(manifestMatch[1])
    return { ok: true, manifest: buildManifest(w, version) }
  }
  if (method === 'GET' && path === '/offline/clients') {
    let clients = w.clients.slice()
    if (params.offline_version) {
      clients = clients.filter((client) => client.offline_version === params.offline_version)
    }
    if (params.app_version) {
      clients = clients.filter((client) => client.app_version === params.app_version)
    }
    if (toBool(params.online_only)) {
      const threshold = Date.now() - 10 * 60 * 1000
      clients = clients.filter((client) => Date.parse(client.last_seen) >= threshold)
    }
    clients.sort((a, b) => Date.parse(b.last_seen) - Date.parse(a.last_seen))
    return { ok: true, items: clients, total: clients.length }
  }
  if (method === 'GET' && path === '/offline/stats') {
    return { ok: true, ...computeOfflineStats(w) }
  }
  return null
}

function handleMonitor(method, path, params) {
  const w = getWorld()
  if (method === 'GET' && path === '/monitor/overview') {
    return computeOverview(w, params)
  }
  if (method === 'GET' && path === '/monitor/slow-queries') {
    const threshold = toNumber(params.threshold_ms, w.settings.slow_query_threshold_ms)
    const limit = Math.max(1, Math.min(200, toNumber(params.limit, 50)))
    const items = filterLogs(w, { range: params.range || 'week', ...params })
      .filter((log) => log.elapsed_ms > threshold)
      .sort((a, b) => b.elapsed_ms - a.elapsed_ms)
      .slice(0, limit)
      .map((log) => ({
        id: log.id,
        query: log.query,
        source: log.source,
        source_detail: log.source_detail,
        elapsed_ms: log.elapsed_ms,
        created_at: log.created_at,
        device_id: log.device_id,
      }))
    return { ok: true, items, total: items.length, threshold_ms: threshold }
  }
  if (method === 'GET' && path === '/monitor/alerts') {
    return { ok: true, alerts: computeAlerts(w) }
  }
  if (method === 'GET' && path === '/monitor/export.csv') {
    const logs = filterLogs(w, params)
    return new Blob([makeLogsCsv(logs)], { type: 'text/csv;charset=utf-8' })
  }
  if (method === 'GET' && path === '/monitor/logs') {
    const logs = filterLogs(w, params)
    const { page, page_size } = pageParams(params)
    const start = (page - 1) * page_size
    return {
      ok: true,
      items: logs.slice(start, start + page_size),
      total: logs.length,
      page,
      page_size,
    }
  }
  return null
}

function handleSettings(method, path, params, body) {
  const w = getWorld()
  if (path !== '/settings') return null
  if (method === 'GET') {
    return { ok: true, ...w.settings }
  }
  if (method === 'PUT') {
    const editable = [
      'slow_query_threshold_ms',
      'log_retention_days',
      'alert_ai_failure_rate',
      'alert_slow_surge_factor',
      'alert_ai_volume_surge_factor',
      'alert_window_minutes',
    ]
    const payload = body || {}
    editable.forEach((key) => {
      if (payload[key] !== undefined && payload[key] !== null && payload[key] !== '') {
        const num = Number(payload[key])
        if (Number.isFinite(num)) w.settings[key] = num
      }
    })
    if (w.settings.slow_query_threshold_ms < 100 || w.settings.slow_query_threshold_ms > 60000) {
      throw mockError(422, 'validation_error', '慢查询阈值需在 100–60000 ms 之间')
    }
    if (w.settings.log_retention_days < 1 || w.settings.log_retention_days > 3650) {
      throw mockError(422, 'validation_error', '日志保留天数需在 1–3650 天之间')
    }
    w.settings.updated_at = nowIso()
    w.settings.updated_by = 'admin'
    return { ok: true, settings: { ...w.settings }, message: '设置已保存并立即生效（演示数据）' }
  }
  return null
}

function handleCache(method, path, params, body) {
  const w = getWorld()
  if (method === 'GET' && path === '/cache/stats') {
    const hits = w.cache.hits
    const misses = w.cache.misses
    return {
      ok: true,
      hits,
      misses,
      hit_rate: hits + misses ? Number((hits / (hits + misses)).toFixed(4)) : 0,
      keys: w.cacheKeys.length,
      memory_used: w.cacheKeys.reduce((sum, key) => sum + (key.size_bytes || 0), 0),
      ttl_policy: {
        stable: w.settings.cache_ttl_stable,
        ai: w.settings.cache_ttl_ai,
        negative: w.settings.cache_ttl_negative,
      },
      updated_at: nowIso(),
    }
  }
  if (method === 'POST' && path === '/cache/refresh') {
    const payload = body || {}
    const all = toBool(payload.all)
    const query = String(payload.query || '').trim()
    const brand = String(payload.brand || '').trim()
    const model = String(payload.model || '').trim()
    if (!all && !query && !brand && !model) {
      throw mockError(400, 'bad_request', '请填写查询词/品牌/机型，或选择全量刷新')
    }
    const before = w.cacheKeys.length
    const removed = []
    if (all) {
      removed.push(...w.cacheKeys.map((item) => maskCacheKey(item.key)))
      w.cacheKeys = []
    } else {
      w.cacheKeys = w.cacheKeys.filter((item) => {
        const key = String(item.key || '')
        const matched =
          (query && key.includes(query.slice(0, 8))) ||
          (brand && key.includes(brand)) ||
          (model && key.includes(model))
        if (matched) removed.push(maskCacheKey(key))
        return !matched
      })
    }
    return {
      ok: true,
      invalidated: before - w.cacheKeys.length,
      keys: removed.slice(0, 50),
      message: `缓存刷新完成，失效 ${before - w.cacheKeys.length} 个键（演示数据）`,
    }
  }
  if (method === 'GET' && path === '/cache/keys') {
    const pattern = String(params.pattern || '').trim()
    let keys = w.cacheKeys
    if (pattern) {
      const cleaned = pattern.replace(/\*/g, '')
      keys = keys.filter((item) => String(item.key).includes(cleaned))
    }
    return {
      ok: true,
      items: keys.slice(0, 200).map((item) => ({
        ...item,
        key: maskCacheKey(item.key),
        masked: true,
      })),
      total: keys.length,
      pattern,
      masked: true,
    }
  }
  return null
}

function handleLegacy(method, path) {
  if (!path.startsWith('/legacy/')) return null
  const w = getWorld()
  if (!w.legacyConfigured) {
    throw mockError(
      503,
      'dependency_unavailable',
      '旧后台代理未配置：请在后端环境变量设置 LEGACY_ADMIN_USERNAME / LEGACY_ADMIN_PASSWORD（演示数据）',
    )
  }
  return { ok: true }
}

/* ------------------------------------------------------------------ */
/* 入口                                                                 */
/* ------------------------------------------------------------------ */

export async function mockRequest({ method, path, params = {}, body, responseType }) {
  await delay()
  const w = getWorld()
  const upper = String(method || 'GET').toUpperCase()
  const cleanPath = String(path || '').split('?')[0].replace(/\/+$/, '') || '/'

  // 演示会话被显式退出后，受保护接口返回 401
  const protectedPath = !/^\/(auth\/login|auth\/me|health)$/.test(cleanPath)
  if (protectedPath && !w.session) {
    throw mockError(401, 'auth_required', '演示模式未登录：请先使用 admin / admin123 登录')
  }

  let result = null
  result = handleAuth(upper, cleanPath, params, body)
  if (result !== null) return result
  result = handleAiRecords(upper, cleanPath, params, body)
  if (result !== null) return result
  result = handleFaultCards(upper, cleanPath, params, body)
  if (result !== null) return result
  result = handleOffline(upper, cleanPath, params, body)
  if (result !== null) return result
  result = handleMonitor(upper, cleanPath, params)
  if (result !== null) return result
  result = handleSettings(upper, cleanPath, params, body)
  if (result !== null) return result
  result = handleCache(upper, cleanPath, params, body)
  if (result !== null) return result
  result = handleLegacy(upper, cleanPath)
  if (result !== null) return result

  // 未实现接口的兜底提示（便于发现遗漏）
  if (responseType === 'blob') {
    return new Blob([`\uFEFF演示模式未实现该导出接口：${upper} ${cleanPath}`], {
      type: 'text/csv;charset=utf-8',
    })
  }
  throw mockError(404, 'mock_not_implemented', `演示数据未实现接口：${upper} ${cleanPath}`)
}

export function resetMockWorld() {
  world = null
}

export { rangeBounds, CHUNK_SIZE }
