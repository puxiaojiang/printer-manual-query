/** 与平台无关的小工具函数（页面/同步模块共用） */

export function isPlainObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

export function safeJsonParse(text, fallback) {
  if (typeof text !== 'string' || !text) return fallback
  try {
    return JSON.parse(text)
  } catch (e) {
    return fallback
  }
}

export function clamp(value, min, max) {
  const num = Number(value)
  if (!Number.isFinite(num)) return min
  return Math.min(max, Math.max(min, num))
}

export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, Math.max(0, Number(ms) || 0)))
}

export function uuid() {
  const cryptoObj = typeof crypto !== 'undefined' ? crypto : null
  if (cryptoObj && typeof cryptoObj.randomUUID === 'function') {
    try {
      return cryptoObj.randomUUID()
    } catch (e) {
      // fall through
    }
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0
    const v = c === 'x' ? r : (r & 0x3) | 0x8
    return v.toString(16)
  })
}

export function randomHex(length = 16) {
  const chars = '0123456789abcdef'
  let out = ''
  for (let i = 0; i < length; i += 1) out += chars[(Math.random() * 16) | 0]
  return out
}

export function pad2(num) {
  return num < 10 ? `0${num}` : String(num)
}

/** 统一时间格式：YYYY-MM-DD HH:mm:ss */
export function formatDateTime(input) {
  const date = input instanceof Date ? input : new Date(input || Date.now())
  if (Number.isNaN(date.getTime())) return ''
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(
    date.getHours()
  )}:${pad2(date.getMinutes())}:${pad2(date.getSeconds())}`
}

/** 相对时间：刚刚 / N 分钟前 / N 小时前 / 日期 */
export function formatRelativeTime(input) {
  const time = typeof input === 'number' ? input : new Date(input || 0).getTime()
  if (!time) return ''
  const diff = Date.now() - time
  if (diff < 60 * 1000) return '刚刚'
  if (diff < 60 * 60 * 1000) return `${Math.floor(diff / 60000)} 分钟前`
  if (diff < 24 * 60 * 60 * 1000) return `${Math.floor(diff / 3600000)} 小时前`
  if (diff < 7 * 24 * 60 * 60 * 1000) return `${Math.floor(diff / 86400000)} 天前`
  return formatDateTime(time).slice(0, 10)
}

export function formatBytes(bytes) {
  const num = Number(bytes)
  if (!Number.isFinite(num) || num <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let value = num
  let index = 0
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024
    index += 1
  }
  return `${value >= 100 || index === 0 ? Math.round(value) : value.toFixed(1)} ${units[index]}`
}

export function truncate(text, max = 80) {
  const str = String(text == null ? '' : text)
  return str.length > max ? `${str.slice(0, max)}…` : str
}

/** 来源标识 → 中文标签（与 docs/01 第 7 节、docs/02 第 3 节一致） */
export const SOURCE_LABELS = {
  local: '本地库',
  cache: '缓存',
  database: '资料库',
  ai_fallback: 'AI 生成',
  ai_failed: '暂无资料',
  ai_reviewed: 'AI 已审核',
  legacy_page: '手册页',
  manual: '人工录入',
  none: '暂无资料',
}

export function sourceLabel(source) {
  return SOURCE_LABELS[source] || '资料库'
}

export function isAiPending(card) {
  if (!card) return false
  return card.review_status === 'pending' || card.source === 'ai_fallback'
}

/** 提取一句可读的错误信息（网络层异常兜底） */
export function errorMessage(error, fallback = '操作失败，请稍后再试') {
  if (!error) return fallback
  if (typeof error === 'string') return error
  return String(error.message || error.errMsg || error.error || fallback)
}

export function uniqueBy(list, getKey) {
  const seen = new Set()
  const out = []
  for (const item of list || []) {
    const key = getKey(item)
    if (key === undefined || key === null || seen.has(key)) continue
    seen.add(key)
    out.push(item)
  }
  return out
}
