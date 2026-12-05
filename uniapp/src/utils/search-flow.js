/**
 * 搜索决策（本地优先，纯函数，依赖注入，便于 Node 单测）
 *
 * 业务顺序（需求书 ①）：
 *   1. 输入 → 先查本地 SQLite；命中 → 直接返回（绝不发网络请求）
 *   2. 本地未命中 → 才调用 /api/v2/search（设备 Token）
 *   3. 网络失败/离线 → 明确提示，保留本地能力，不回退旧接口
 *
 * 依赖注入：
 *   localSearch(query)         → Promise<{cards: []}>            （utils/sqlite.js）
 *   remoteSearch(query, opts)  → Promise<v2 搜索响应>            （utils/api.js）
 *   trackSearch(event)         → void                            （utils/telemetry.js）
 */

import { parseSearchQuery } from './sqlite-core.js'
import { errorMessage as toMessage } from './util.js'

const MAX_QUERY_LENGTH = 150

function normalizeCardArray(value) {
  if (!Array.isArray(value)) return []
  return value
    .filter((card) => card && typeof card === 'object' && (card.id || card.fault_summary || card.title || card.steps))
    .map((card) => ({
      ...card,
      causes: Array.isArray(card.causes) ? card.causes : [],
      steps: Array.isArray(card.steps) ? card.steps : [],
      parts: Array.isArray(card.parts) ? card.parts : [],
      safety_notes: Array.isArray(card.safety_notes) ? card.safety_notes : [],
      review_status: card.review_status || 'approved',
    }))
}

/** 远端响应只取 fault_card（不展示手册列表/匹配条数/预览链接） */
export function normalizeRemoteResult(data) {
  if (!data || typeof data !== 'object') {
    return { ok: false, source: 'none', cards: [], error: '服务返回数据异常' }
  }
  if (data.ok === false) {
    return {
      ok: false,
      source: data.source || 'none',
      cards: [],
      error: String(data.error || '查询失败，请稍后再试'),
      retryAfter: Number(data.retry_after) || 0,
      throttled: Boolean(data.throttled),
    }
  }

  const source = String(data.source || 'database')
  const faultCard = data.fault_card && typeof data.fault_card === 'object' ? data.fault_card : null
  let cards = []
  if (faultCard) {
    // 占位（source=none / ai_failed / 三块内容全空）不当作结果卡片渲染
    const hasContent =
      Boolean(String(faultCard.fault_summary || '').trim()) ||
      (Array.isArray(faultCard.steps) && faultCard.steps.length > 0) ||
      (Array.isArray(faultCard.parts) && faultCard.parts.length > 0) ||
      (Array.isArray(faultCard.causes) && faultCard.causes.length > 0)
    if (hasContent) {
      cards = normalizeCardArray([{ ...faultCard, origin: 'remote' }])
    }
  }

  const aiFailed = source === 'ai_failed' || (data.ai && data.ai.attempted && data.ai.ok === false)
  const aiPending = cards.some((card) => card.review_status === 'pending' || card.source === 'ai_fallback')
  let message = ''
  if (!cards.length) {
    message = String(data.summary || '').trim() || '暂无相关资料'
  }

  return {
    ok: !aiFailed,
    source,
    cards,
    faultCard: faultCard || null,
    aiFailed,
    aiPending,
    error: aiFailed ? '暂无相关资料' : cards.length ? '' : '暂无相关资料',
    message,
    cached: Boolean(data.cached),
    offline: data.offline && typeof data.offline === 'object' ? data.offline : null,
    warnings: Array.isArray(data.warnings) ? data.warnings : [],
    requestId: data.request_id || '',
    raw: data,
  }
}

function isNetworkLike(error) {
  if (!error) return false
  return Boolean(error.isNetworkError || error.name === 'NetworkError' || error.code === 'network_error')
}

/**
 * 执行一次「本地优先」搜索。
 * @param {object} deps { localSearch, remoteSearch, trackSearch, limit }
 * @param {string} query
 * @param {object} [options] { limit, sourcePage }
 * @returns {Promise<object>} 统一结果对象（含 remoteCalls，便于测试断言）
 */
export async function performSearch(deps, query, options = {}) {
  const localSearch = deps && deps.localSearch
  const remoteSearch = deps && deps.remoteSearch
  const track = (deps && deps.trackSearch) || (() => undefined)
  const limit = Math.max(1, Math.min(50, Number(options.limit) || deps?.limit || 24))
  const startedAt = Date.now()
  const rawText = String(query == null ? '' : query).trim()

  if (!rawText) {
    return {
      ok: false,
      query: '',
      source: 'invalid',
      cards: [],
      localHit: false,
      remoteCalls: 0,
      error: '请输入品牌、机型或故障代码',
      elapsedMs: 0,
    }
  }
  if (rawText.length > MAX_QUERY_LENGTH) {
    return {
      ok: false,
      query: rawText.slice(0, MAX_QUERY_LENGTH),
      source: 'invalid',
      cards: [],
      localHit: false,
      remoteCalls: 0,
      error: `查询词最多 ${MAX_QUERY_LENGTH} 个字符`,
      elapsedMs: 0,
    }
  }

  const parsed = parseSearchQuery(rawText, { maxLength: MAX_QUERY_LENGTH })
  if (!parsed.valid) {
    return {
      ok: false,
      query: rawText,
      source: 'invalid',
      cards: [],
      localHit: false,
      remoteCalls: 0,
      error: parsed.error || '查询词无效',
      elapsedMs: 0,
    }
  }

  // 第一步：本地 SQLite（命中即返回，不发网络请求）
  let localCards = []
  let localError = ''
  if (typeof localSearch === 'function') {
    try {
      const localResult = (await localSearch(parsed.raw)) || {}
      localCards = normalizeCardArray(localResult.cards)
    } catch (error) {
      localError = toMessage(error, '本地库查询失败')
    }
  }
  if (localCards.length > 0) {
    const elapsedMs = Date.now() - startedAt
    try {
      track({ type: 'search', source: 'local', query: parsed.raw, elapsed_ms: elapsedMs, success: true })
    } catch (e) {
      // 埋点失败不影响搜索
    }
    return {
      ok: true,
      query: parsed.raw,
      source: 'local',
      sourceLabel: '本地库',
      localHit: true,
      cards: localCards,
      remoteCalls: 0,
      elapsedMs,
      localError,
      offline: null,
      aiPending: false,
      aiFailed: false,
      error: '',
    }
  }

  // 第二步：本地未命中，才调用远端
  if (typeof remoteSearch !== 'function') {
    return {
      ok: false,
      query: parsed.raw,
      source: 'none',
      cards: [],
      localHit: false,
      remoteCalls: 0,
      elapsedMs: Date.now() - startedAt,
      localError,
      error: '网络模块不可用，本地未收录该故障',
      networkError: true,
    }
  }

  let remoteData = null
  let remoteError = null
  let remoteCalls = 0
  try {
    remoteCalls += 1
    remoteData = await remoteSearch(parsed.raw, { limit })
  } catch (error) {
    remoteError = error
  }

  const elapsedMs = Date.now() - startedAt

  if (remoteError) {
    const offlineHere = isNetworkLike(remoteError)
    try {
      track({ type: 'search', source: 'none', query: parsed.raw, elapsed_ms: elapsedMs, success: false })
    } catch (e) {
      // ignore
    }
    return {
      ok: false,
      query: parsed.raw,
      source: 'none',
      sourceLabel: '暂无资料',
      localHit: false,
      cards: [],
      remoteCalls,
      elapsedMs,
      localError,
      networkError: offlineHere,
      error: offlineHere
        ? '本地库未收录该故障，当前网络不可用，无法联网查询。已保留本地库，可稍后重试。'
        : `查询没有完成：${toMessage(remoteError, '服务暂时不可用')}`,
      remoteError,
    }
  }

  const normalized = normalizeRemoteResult(remoteData)
  try {
    track({
      type: 'search',
      source: normalized.source,
      query: parsed.raw,
      elapsed_ms: elapsedMs,
      success: normalized.ok,
    })
  } catch (e) {
    // ignore
  }

  return {
    ok: normalized.ok,
    query: parsed.raw,
    source: normalized.source,
    localHit: false,
    cards: normalized.cards,
    remoteCalls,
    elapsedMs,
    localError,
    networkError: false,
    aiFailed: normalized.aiFailed,
    aiPending: normalized.aiPending,
    cached: normalized.cached,
    offline: normalized.offline,
    warnings: normalized.warnings,
    requestId: normalized.requestId,
    error: normalized.error,
    message: normalized.message,
    remoteData: normalized.raw,
  }
}

export default { performSearch, normalizeRemoteResult }
