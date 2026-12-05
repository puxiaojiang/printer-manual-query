/**
 * 接口响应宽容适配：
 * - 以后端 docs/02 契约为主（后端已确认最终形状）；
 * - 对旧 mock / 不同命名做兼容，避免字段缺失导致页面白屏；
 * - 返回前端页面统一使用的结构。
 */
import {
  extractList,
  extractTotal,
  pickValue,
  safeJson,
  toNumber,
  truncate,
} from './format'

export const SOURCE_DEFS = [
  { source: 'local', label: '本地命中', color: '#2f7d32' },
  { source: 'cache', label: '缓存命中', color: '#f0c400' },
  { source: 'database', label: '数据库命中', color: '#17140e' },
  { source: 'ai_fallback', label: 'AI 兜底', color: '#b26a00' },
  { source: 'ai_failed', label: 'AI 失败', color: '#c62828' },
  { source: 'none', label: '无结果', color: '#9c9078' },
]

export function unwrapRecord(payload, candidates = ['record', 'item', 'data']) {
  if (!payload || typeof payload !== 'object') return payload
  for (const key of candidates) {
    const value = payload[key]
    if (value && typeof value === 'object') return value
  }
  return payload
}

export function normalizeSourceDistribution(raw) {
  const map = new Map()
  if (Array.isArray(raw)) {
    raw.forEach((item) => {
      if (Array.isArray(item)) {
        map.set(String(item[0]), toNumber(item[1]))
      } else if (item && typeof item === 'object') {
        const source = item.source || item.name || item.key || item.type
        const count = toNumber(item.count ?? item.value ?? item.total)
        if (source) map.set(String(source), count)
      }
    })
  } else if (raw && typeof raw === 'object') {
    Object.keys(raw).forEach((key) => {
      const value = raw[key]
      map.set(key, toNumber(typeof value === 'object' ? value.count ?? value.value : value))
    })
  }
  const known = new Set(SOURCE_DEFS.map((item) => item.source))
  const result = SOURCE_DEFS.map((def) => ({
    ...def,
    count: map.get(def.source) || 0,
  }))
  map.forEach((count, source) => {
    if (!known.has(source)) {
      result.push({ source, label: source, color: '#8a7b4f', count })
    }
  })
  return result
}

export function normalizeTopQueries(raw) {
  if (!Array.isArray(raw)) return []
  return raw
    .map((item) => {
      if (Array.isArray(item)) return { query: String(item[0] ?? ''), count: toNumber(item[1]) }
      if (typeof item === 'string') return { query: item, count: 0 }
      return {
        query: String(item.query ?? item.q ?? item.keyword ?? item.name ?? ''),
        count: toNumber(item.count ?? item.value ?? item.total),
        brand: item.brand || '',
      }
    })
    .filter((item) => item.query)
}

function normalizeVersionDist(raw) {
  const map = new Map()
  if (Array.isArray(raw)) {
    raw.forEach((item) => {
      if (Array.isArray(item)) map.set(String(item[0]), toNumber(item[1]))
      else if (item && typeof item === 'object') {
        const version = item.version ?? item.name ?? item.key ?? '未知'
        map.set(String(version), toNumber(item.count ?? item.value))
      } else if (typeof item === 'string') {
        map.set(item, 1)
      }
    })
  } else if (raw && typeof raw === 'object') {
    Object.keys(raw).forEach((key) => map.set(key, toNumber(raw[key])))
  }
  return Array.from(map.entries())
    .map(([version, count]) => ({ version, count }))
    .sort((a, b) => b.count - a.count)
}

export function normalizeAlerts(raw) {
  let list = raw
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    list = raw.alerts ?? raw.items ?? raw.active ?? []
  }
  if (!Array.isArray(list)) return []
  const levelMap = {
    error: 'error',
    critical: 'error',
    danger: 'error',
    bad: 'error',
    warning: 'warning',
    warn: 'warning',
    notice: 'warning',
    info: 'info',
    success: 'success',
    ok: 'success',
  }
  return list.map((item, index) => ({
    id: item.id || item.metric || `alert_${index}`,
    level: levelMap[String(item.level || item.severity || 'warning')] || 'warning',
    title: item.title || item.name || '系统告警',
    message: item.message || item.detail || item.description || '',
    metric: item.metric || '',
    value: item.value ?? null,
    threshold: item.threshold ?? null,
    created_at: item.created_at || item.time || '',
  }))
}

export function normalizeTrend(raw) {
  if (!Array.isArray(raw)) return []
  return raw.map((item) => ({
    date: item.date || item.label || item.day || '',
    requests: toNumber(item.requests ?? item.count ?? item.total_requests),
    ai_fallback: toNumber(item.ai_fallback ?? item.ai ?? item.ai_fallback_count),
    cache_hit_rate: toNumber(item.cache_hit_rate ?? item.hit_rate),
  }))
}

export function normalizeSlowQueries(raw) {
  if (!Array.isArray(raw)) return []
  return raw.map((item) => ({
    id: item.id ?? `${item.created_at}-${item.elapsed_ms}`,
    query: item.query || item.normalized_query || '',
    source: item.source || '',
    source_detail: item.source_detail || '',
    elapsed_ms: toNumber(item.elapsed_ms ?? item.elapsed ?? item.latency_ms),
    created_at: item.created_at || '',
    device_id: item.device_id || '',
  }))
}

export function normalizeOverview(raw) {
  const data = raw && typeof raw === 'object' ? raw : {}
  const kpisRaw = data.kpis || data.kpi || data.stats || {}
  const latencyRaw = data.latency || data.performance || data.response || {}
  const clientsRaw = data.clients || data.client_stats || data.client || {}
  const anomaliesRaw = data.anomalies || data.errors || data.anomaly || {}
  const alertsSource = data.alerts ?? data.current_alerts ?? []
  const rangeRaw = data.range

  const range =
    rangeRaw && typeof rangeRaw === 'object'
      ? {
          type: rangeRaw.type || rangeRaw.range || 'today',
          from: rangeRaw.from || data.from || '',
          to: rangeRaw.to || data.to || '',
        }
      : { type: String(rangeRaw || 'today'), from: data.from || '', to: data.to || '' }

  const kpis = {
    total_requests: toNumber(
      kpisRaw.total_requests ?? kpisRaw.total ?? kpisRaw.requests ?? data.total_requests,
    ),
    today_searches: toNumber(
      kpisRaw.today_searches ?? kpisRaw.today ?? kpisRaw.today_count ?? data.today_searches,
    ),
    cache_hit_rate: toNumber(
      kpisRaw.cache_hit_rate ?? kpisRaw.hit_rate ?? data.cache_hit_rate,
    ),
    ai_fallback_count: toNumber(
      kpisRaw.ai_fallback_count ?? kpisRaw.ai_fallback ?? data.ai_fallback_count,
    ),
    ai_failed_count: toNumber(kpisRaw.ai_failed_count ?? kpisRaw.ai_failed ?? anomaliesRaw.ai_failed),
    online_clients: toNumber(
      kpisRaw.online_clients ?? clientsRaw.online ?? data.online_clients,
    ),
    today_delta: kpisRaw.today_delta ?? kpisRaw.day_over_day ?? null,
    total_delta: kpisRaw.total_delta ?? kpisRaw.period_over_period ?? null,
    cache_hit_rate_delta: kpisRaw.cache_hit_rate_delta ?? null,
    ai_delta: kpisRaw.ai_delta ?? null,
  }

  const slowQueries = normalizeSlowQueries(
    latencyRaw.slow_queries || data.slow_queries || data.slow_query_list,
  )

  return {
    raw: data,
    generatedAt: data.generated_at || data.updated_at || data.server_time || '',
    range,
    kpis,
    sources: normalizeSourceDistribution(
      data.source_distribution || data.sources || data.source_stats || data.source,
    ),
    topQueries: normalizeTopQueries(
      data.top_queries || data.top20 || data.hot_queries || data.top || [],
    ),
    anomalies: {
      ai_failed: toNumber(anomaliesRaw.ai_failed ?? anomaliesRaw.ai_failures ?? anomaliesRaw.ai_fail),
      api_errors: toNumber(anomaliesRaw.api_errors ?? anomaliesRaw.errors ?? anomaliesRaw.http_errors),
      timeouts: toNumber(anomaliesRaw.timeouts ?? anomaliesRaw.timeout),
      throttled: toNumber(anomaliesRaw.throttled ?? anomaliesRaw.rate_limited),
    },
    latency: {
      avg_ms: toNumber(latencyRaw.avg_ms ?? latencyRaw.avg ?? latencyRaw.average_ms),
      p50_ms: toNumber(latencyRaw.p50_ms ?? latencyRaw.p50 ?? latencyRaw.median_ms),
      p95_ms: toNumber(latencyRaw.p95_ms ?? latencyRaw.p95),
      slow_threshold_ms: toNumber(
        latencyRaw.slow_threshold_ms ?? data.slow_threshold_ms ?? data.slow_query_threshold_ms,
        1200,
      ),
      slow_count: toNumber(
        latencyRaw.slow_count ?? latencyRaw.slow_total ?? data.slow_count,
        slowQueries.length,
      ),
      slow_queries: slowQueries,
    },
    clients: {
      online: toNumber(clientsRaw.online ?? clientsRaw.online_clients ?? kpis.online_clients),
      total: toNumber(clientsRaw.total ?? clientsRaw.total_clients ?? clientsRaw.devices),
      app_versions: normalizeVersionDist(clientsRaw.app_versions || clientsRaw.appVersions),
      offline_versions: normalizeVersionDist(
        clientsRaw.offline_versions || clientsRaw.offlineVersions,
      ),
    },
    trend: normalizeTrend(data.trend || data.trends || data.series),
    alerts: normalizeAlerts(alertsSource),
  }
}

export function normalizeAiStats(raw) {
  const data = unwrapRecord(raw) || {}
  const total = toNumber(data.total ?? data.approved + data.rejected)
  return {
    pending: toNumber(data.pending),
    approved: toNumber(data.approved),
    rejected: toNumber(data.rejected),
    today_count: toNumber(data.today_count ?? data.today),
    failure_rate:
      data.failure_rate !== undefined
        ? toNumber(data.failure_rate)
        : total
          ? toNumber(data.rejected) / total
          : 0,
  }
}

function parseJsonArray(value) {
  if (Array.isArray(value)) return value
  if (typeof value === 'string' && value.trim().startsWith('[')) {
    try {
      const parsed = JSON.parse(value)
      return Array.isArray(parsed) ? parsed : []
    } catch (err) {
      return []
    }
  }
  return []
}

export function normalizePayload(payload) {
  const data = payload && typeof payload === 'object' ? payload : {}
  return {
    title: data.title || '',
    fault_summary: data.fault_summary || data.summary || '',
    causes: parseJsonArray(data.causes),
    steps: parseJsonArray(data.steps),
    parts: parseJsonArray(data.parts).map((part) => {
      if (typeof part === 'string') return { name: part, part_no: '', note: '', qty: '' }
      return {
        name: part.name || part.part_name || '',
        part_no: part.part_no || part.partNo || '',
        note: part.note || part.remark || '',
        qty: part.qty || part.quantity || '',
      }
    }),
    safety_notes: parseJsonArray(data.safety_notes),
    confidence: data.confidence === null || data.confidence === undefined ? null : Number(data.confidence),
  }
}

function normalizeWarnings(raw) {
  if (!Array.isArray(raw)) return []
  return raw.map((item) => {
    if (typeof item === 'string') return { level: 'warning', message: item }
    return {
      level: item.level || item.severity || 'warning',
      message: item.message || item.msg || item.detail || safeJson(item),
      field: item.field || '',
    }
  })
}

export function normalizeAiRecord(raw) {
  const data = raw && typeof raw === 'object' ? raw : {}
  const payload = normalizePayload(data.payload || data.result || data.normalized)
  return {
    id: data.id ?? data.record_id ?? '',
    public_id: data.public_id || '',
    query: data.request_query || data.query || data.raw_query || '',
    normalized_query: data.normalized_query || '',
    brand: data.brand || '',
    model: data.model || '',
    code: data.code || '',
    model_name: data.model_name || data.model || data.ai_model || '',
    provider: data.provider || '',
    latency_ms: toNumber(data.latency_ms ?? data.elapsed_ms),
    prompt_tokens: toNumber(data.prompt_tokens),
    completion_tokens: toNumber(data.completion_tokens),
    status: data.status || 'pending',
    source: data.source || 'ai',
    error: data.error || '',
    review_note: data.review_note || '',
    reviewed_by: data.reviewed_by || '',
    reviewed_at: data.reviewed_at || null,
    fault_card_id: data.fault_card_id ?? null,
    validation_warnings: normalizeWarnings(data.validation_warnings || data.warnings),
    raw_response: data.raw_response ?? data.raw ?? null,
    created_at: data.created_at || '',
    payload,
    raw: data,
  }
}

export function normalizeAiDetail(raw) {
  const record = unwrapRecord(raw, ['record', 'item', 'data'])
  return normalizeAiRecord(record)
}

export function normalizeFaultCard(raw) {
  const data = raw && typeof raw === 'object' ? raw : {}
  return {
    id: data.id ?? '',
    public_id: data.public_id || data.fault_card_id || '',
    brand: data.brand || '',
    model: data.model || '',
    code: data.code || '',
    code_key: data.code_key || '',
    title: data.title || '',
    fault_summary: data.fault_summary || '',
    causes: parseJsonArray(data.causes),
    steps: parseJsonArray(data.steps),
    parts: parseJsonArray(data.parts).map((part) => {
      if (typeof part === 'string') return { name: part, part_no: '', note: '', qty: '' }
      return {
        name: part.name || '',
        part_no: part.part_no || part.partNo || '',
        note: part.note || '',
        qty: part.qty || '',
      }
    }),
    safety_notes: parseJsonArray(data.safety_notes),
    source: data.source || 'manual',
    review_status: data.review_status || data.status || 'draft',
    confidence:
      data.confidence === null || data.confidence === undefined ? null : Number(data.confidence),
    ai_record_id: data.ai_record_id ?? null,
    manual_id: data.manual_id ?? null,
    page_no: data.page_no ?? null,
    created_at: data.created_at || '',
    updated_at: data.updated_at || data.created_at || '',
    created_by: data.created_by || '',
    updated_by: data.updated_by || '',
    raw: data,
  }
}

export function normalizeFaultListPayload(raw) {
  if (Array.isArray(raw)) return raw.map(normalizeFaultCard)
  return extractList(raw).map(normalizeFaultCard)
}

export function normalizeOfflineVersion(raw) {
  const data = raw && typeof raw === 'object' ? raw : {}
  return {
    id: data.id ?? data.version_id ?? '',
    version: data.version || '',
    status: data.status || 'draft',
    base_version: data.base_version ?? '',
    card_count: toNumber(data.card_count ?? data.cards),
    adds: toNumber(data.adds),
    updates: toNumber(data.updates),
    deletes: Array.isArray(data.deletes)
      ? data.deletes.length
      : toNumber(data.deletes ?? data.delete_count),
    size_bytes: toNumber(data.size_bytes ?? data.size),
    chunk_count: toNumber(data.chunk_count ?? data.chunks_count),
    created_at: data.created_at || '',
    published_at: data.published_at || null,
    notes: data.notes || data.release_notes || '',
    created_by: data.created_by || '',
    signature: data.signature || '',
    raw: data,
  }
}

export function normalizeOfflineStats(raw) {
  const data = unwrapRecord(raw) || {}
  const appVersions = normalizeVersionDist(data.app_versions || data.appVersions)
  const offlineVersions = normalizeVersionDist(data.offline_versions || data.offlineVersions)
  const totalFromVersions = offlineVersions.reduce((sum, item) => sum + item.count, 0)
  return {
    online_clients: toNumber(data.online_clients ?? data.online),
    total_devices: toNumber(
      data.total_devices ?? data.total_clients ?? data.devices ?? totalFromVersions,
    ),
    window_minutes: toNumber(data.window_minutes, 10),
    app_versions: appVersions,
    offline_versions: offlineVersions,
    latest_version: data.latest_version || data.latest || '',
    draft_count: toNumber(data.draft_count),
  }
}

export function normalizeClient(raw) {
  const data = raw && typeof raw === 'object' ? raw : {}
  return {
    device_id: data.device_id || data.deviceId || data.id || '',
    username: data.username || data.user || '',
    app_version: data.app_version || data.appVersion || '',
    offline_version: data.offline_version || data.offlineVersion || '',
    platform: data.platform || '',
    channel: data.channel || '',
    first_seen: data.first_seen || null,
    last_seen: data.last_seen || data.updated_at || '',
    report_count: toNumber(data.report_count),
    last_ip: data.last_ip || data.ip || data.client_ip || '',
    last_error: data.last_error || data.error || '',
  }
}

export function normalizeSearchLog(raw) {
  const data = raw && typeof raw === 'object' ? raw : {}
  const successRaw = data.success
  return {
    id: data.id ?? data.log_id ?? '',
    request_id: data.request_id || '',
    device_id: data.device_id || '',
    username: data.username || '',
    query: data.query || data.normalized_query || '',
    normalized_query: data.normalized_query || '',
    brand: data.brand || '',
    model: data.model || '',
    code: data.code || '',
    source: data.source || '',
    source_detail: data.source_detail || '',
    success: successRaw === undefined ? true : successRaw === true || successRaw === 'true',
    elapsed_ms: toNumber(data.elapsed_ms ?? data.elapsed),
    cached: data.cached === true || data.cached === 'true',
    throttled: data.throttled === true || data.throttled === 'true',
    throttle_reason: data.throttle_reason || '',
    ai_attempted: data.ai_attempted === true,
    ai_ok: data.ai_ok === true,
    ai_error: data.ai_error || '',
    app_version: data.app_version || '',
    offline_version: data.offline_version || '',
    platform: data.platform || '',
    client_ip: data.client_ip || data.ip || '',
    created_at: data.created_at || '',
  }
}

export function normalizeSettings(raw) {
  const data = unwrapRecord(raw) || {}
  const source = data.settings && typeof data.settings === 'object' ? data.settings : data
  const num = (value, fallback) => {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : fallback
  }
  return {
    slow_query_threshold_ms: num(source.slow_query_threshold_ms, 1200),
    log_retention_days: num(source.log_retention_days, 30),
    alert_ai_failure_rate: num(source.alert_ai_failure_rate, 0.2),
    alert_slow_surge_factor: num(source.alert_slow_surge_factor, 2),
    alert_ai_volume_surge_factor: num(source.alert_ai_volume_surge_factor, 3),
    alert_window_minutes: num(source.alert_window_minutes, 30),
    cache_ttl_stable: num(
      source.cache_ttl_stable_seconds ?? source.cache_ttl_stable,
      604800,
    ),
    cache_ttl_ai: num(source.cache_ttl_ai_seconds ?? source.cache_ttl_ai, 1800),
    cache_ttl_negative: num(source.cache_ttl_negative_seconds ?? source.cache_ttl_negative, 300),
    updated_by: source.updated_by || '',
    updated_at: source.updated_at || '',
  }
}

export function normalizeCacheStats(raw) {
  const data = unwrapRecord(raw) || {}
  const source = data.stats && typeof data.stats === 'object' ? data.stats : data
  const ttl = source.ttl_policy || {}
  const hits = toNumber(source.hits)
  const misses = toNumber(source.misses)
  return {
    hits,
    misses,
    hit_rate:
      source.hit_rate !== undefined ? toNumber(source.hit_rate) : hits + misses ? hits / (hits + misses) : 0,
    keys: toNumber(source.keys ?? source.key_count ?? source.total),
    memory_used: toNumber(source.memory_used ?? source.memory),
    ttl_policy: {
      stable: toNumber(ttl.stable ?? ttl.stable_seconds ?? source.cache_ttl_stable_seconds, 604800),
      ai: toNumber(ttl.ai ?? ttl.ai_seconds ?? source.cache_ttl_ai_seconds, 1800),
      negative: toNumber(ttl.negative ?? ttl.negative_seconds ?? source.cache_ttl_negative_seconds, 300),
    },
    updated_at: source.updated_at || '',
  }
}

export function normalizeCacheKey(raw) {
  if (typeof raw === 'string') return { key: raw, ttl_seconds: null, type: '' }
  const data = raw && typeof raw === 'object' ? raw : {}
  return {
    key: data.key || data.cache_key || '',
    ttl_seconds: data.ttl ?? data.ttl_seconds ?? data.ttlSeconds ?? null,
    type: data.type || '',
    size_bytes: toNumber(data.size_bytes ?? data.size),
    created_at: data.created_at || '',
  }
}

export function normalizeHealth(raw) {
  const data = unwrapRecord(raw) || {}
  const deps = data.dependencies || data.deps || {}
  const order = ['postgres', 'redis', 'legacy', 'ai']
  const labels = { postgres: 'PostgreSQL', redis: 'Redis', legacy: '旧引擎', ai: 'AI 模型' }
  const list = order.map((key) => {
    const dep = deps[key] || {}
    const status = dep.status || (dep.ok === true ? 'ok' : dep.ok === false ? 'error' : 'unknown')
    const ok = dep.ok === true || status === 'ok'
    return {
      key,
      label: labels[key] || key,
      status: String(status),
      ok,
      degraded: dep.degraded === true || status === 'degraded',
      configured: dep.configured !== false,
      detail:
        dep.detail ||
        dep.message ||
        (dep.latency_ms !== undefined ? `${dep.latency_ms} ms` : '') ||
        (key === 'legacy' && status === 'not_configured' ? '未配置 LEGACY_ADMIN 账号' : ''),
    }
  })
  const anyError = list.some((item) => !item.ok && item.status !== 'not_configured' && item.status !== 'disabled')
  const anyDegraded = list.some(
    (item) => item.degraded || item.status === 'degraded' || item.status === 'not_configured',
  )
  return {
    status: data.status || (anyError ? 'error' : anyDegraded ? 'degraded' : 'ok'),
    ok: data.ok !== false,
    list,
    raw: data,
  }
}

export function normalizeManifest(raw) {
  const data = unwrapRecord(raw, ['manifest', 'data']) || {}
  const chunks = Array.isArray(data.chunks)
    ? data.chunks.map((chunk) => ({
        seq: toNumber(chunk.seq ?? chunk.index),
        md5: chunk.md5 || '',
        sha256: chunk.sha256 || '',
        size_bytes: toNumber(chunk.size_bytes ?? chunk.size),
      }))
    : []
  const deletesRaw = data.deletes || data.delete_ids || []
  return {
    version: data.version || '',
    base_version: data.base_version || '',
    created_at: data.created_at || '',
    card_count: toNumber(data.card_count),
    adds: toNumber(data.adds),
    updates: toNumber(data.updates),
    deletes: Array.isArray(deletesRaw) ? deletesRaw.length : toNumber(deletesRaw),
    delete_ids: Array.isArray(deletesRaw) ? deletesRaw : [],
    chunks,
    chunk_count: toNumber(data.chunk_count, chunks.length),
    signature: data.signature || '',
    storage_dir: data.storage_dir || '',
    raw: data,
  }
}

export function normalizePaged(raw, normalizer) {
  const items = extractList(raw, ['versions', 'clients', 'keys', 'logs'])
  const mapped = normalizer ? items.map(normalizer) : items
  return {
    items: mapped,
    total: extractTotal(raw, mapped.length),
    page: toNumber(raw && raw.page, 1),
    page_size: toNumber(raw && raw.page_size, mapped.length),
  }
}

export function normalizeExportName(prefix) {
  const now = new Date()
  const pad = (num) => String(num).padStart(2, '0')
  return `${prefix}_${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(
    now.getHours(),
  )}${pad(now.getMinutes())}.csv`
}

export function shortQuery(query, max = 24) {
  return truncate(query, max)
}

export { safeJson, pickValue }
