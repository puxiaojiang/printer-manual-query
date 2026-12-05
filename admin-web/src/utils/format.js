/**
 * 通用格式化 / 数据提取工具
 * 后台接口字段按 docs/02 契约；对缺失字段做宽容处理。
 */

export const SOURCE_META = {
  local: { label: '本地命中', color: '#2f7d32', desc: 'APP 本地 SQLite 命中' },
  cache: { label: '缓存命中', color: '#f0c400', desc: 'Redis 缓存命中' },
  database: { label: '数据库命中', color: '#17140e', desc: 'PG 故障库 / 旧引擎命中' },
  ai_fallback: { label: 'AI 兜底', color: '#b26a00', desc: 'AI 生成、待人工审核' },
  ai_failed: { label: 'AI 失败', color: '#c62828', desc: 'AI 超时 / 报错 / 熔断' },
  none: { label: '无结果', color: '#9c9078', desc: '暂无相关资料' },
}

export const SOURCE_ORDER = ['local', 'cache', 'database', 'ai_fallback', 'ai_failed', 'none']

export const REVIEW_STATUS_META = {
  pending: { label: '待审核', badge: 'orange' },
  approved: { label: '已通过', badge: 'green' },
  rejected: { label: '已驳回', badge: 'red' },
  superseded: { label: '已被替代', badge: 'gray' },
  draft: { label: '草稿', badge: 'gray' },
  published: { label: '已发布', badge: 'green' },
  archived: { label: '已归档', badge: 'gray' },
}

export const FAULT_SOURCE_META = {
  manual: { label: '人工录入', badge: 'blue' },
  ai_reviewed: { label: 'AI 审核入库', badge: 'yellow' },
  ai_fallback: { label: 'AI 兜底', badge: 'orange' },
  legacy_import: { label: '旧库导入', badge: 'gray' },
  import: { label: '批量导入', badge: 'blue' },
  none: { label: '无', badge: 'gray' },
}

export const OFFLINE_STATUS_META = {
  draft: { label: '草稿', badge: 'gray' },
  published: { label: '已发布', badge: 'green' },
  archived: { label: '已归档', badge: 'gray' },
}

function toDate(value) {
  if (!value) return null
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value
  if (typeof value === 'number') {
    const ms = value > 1e12 ? value : value * 1000
    const d = new Date(ms)
    return Number.isNaN(d.getTime()) ? null : d
  }
  if (typeof value === 'string') {
    const text = value.trim()
    if (!text) return null
    // 兼容 "2026-12-02 13:10:00"（Safari 不识别空格分隔）
    const normalized = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/.test(text)
      ? text.replace(' ', 'T')
      : text
    const d = new Date(normalized)
    return Number.isNaN(d.getTime()) ? null : d
  }
  return null
}

export function formatDateTime(value, withSeconds = false) {
  const d = toDate(value)
  if (!d) return '—'
  const pad = (n) => String(n).padStart(2, '0')
  const base = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(
    d.getHours(),
  )}:${pad(d.getMinutes())}`
  return withSeconds ? `${base}:${pad(d.getSeconds())}` : base
}

export function formatDate(value) {
  const d = toDate(value)
  if (!d) return '—'
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

export function formatClock(value) {
  const d = toDate(value)
  if (!d) return '—'
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

export function relativeTime(value) {
  const d = toDate(value)
  if (!d) return '—'
  const diff = Date.now() - d.getTime()
  if (diff < 0) return formatDateTime(value)
  const minute = 60 * 1000
  const hour = 60 * minute
  const day = 24 * hour
  if (diff < minute) return '刚刚'
  if (diff < hour) return `${Math.floor(diff / minute)} 分钟前`
  if (diff < day) return `${Math.floor(diff / hour)} 小时前`
  if (diff < 30 * day) return `${Math.floor(diff / day)} 天前`
  return formatDate(value)
}

export function toISODateTime(value) {
  const d = toDate(value)
  return d ? d.toISOString() : ''
}

export function formatNumber(value, digits = 0) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '—'
  return new Intl.NumberFormat('zh-CN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(num)
}

export function formatCompact(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '—'
  if (Math.abs(num) >= 1e8) return `${(num / 1e8).toFixed(2)} 亿`
  if (Math.abs(num) >= 1e4) return `${(num / 1e4).toFixed(2)} 万`
  return formatNumber(num)
}

/** ratio: 0~1 的小数；大于 1 时按已是百分数处理 */
export function formatPercent(value, digits = 1) {
  if (value === null || value === undefined || value === '') return '—'
  const num = Number(value)
  if (!Number.isFinite(num)) return '—'
  const ratio = Math.abs(num) > 1 ? num / 100 : num
  return `${(ratio * 100).toFixed(digits)}%`
}

export function formatDelta(value) {
  if (value === null || value === undefined || value === '') return ''
  const num = Number(value)
  if (!Number.isFinite(num)) return ''
  const pct = Math.abs(num) > 1 ? num : num * 100
  const sign = pct > 0 ? '+' : ''
  return `${sign}${pct.toFixed(1)}%`
}

export function formatBytes(value, digits = 1) {
  const num = Number(value)
  if (!Number.isFinite(num) || num <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let idx = 0
  let val = num
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024
    idx += 1
  }
  return `${val.toFixed(idx === 0 ? 0 : digits)} ${units[idx]}`
}

export function formatDuration(ms) {
  const num = Number(ms)
  if (!Number.isFinite(num)) return '—'
  if (num < 1000) return `${Math.round(num)} ms`
  return `${(num / 1000).toFixed(2)} s`
}

export function truncate(text, max = 40) {
  const str = String(text ?? '')
  return str.length > max ? `${str.slice(0, max)}…` : str
}

export function safePercentValue(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return 0
  return Math.max(0, Math.min(100, num))
}

/** 从任意分页响应中提取列表 */
export function extractList(payload, extraKeys = []) {
  if (Array.isArray(payload)) return payload
  if (!payload || typeof payload !== 'object') return []
  const keys = ['items', 'list', 'data', 'records', 'results', 'rows', ...extraKeys]
  for (const key of keys) {
    const value = payload[key]
    if (Array.isArray(value)) return value
  }
  // { ok:true, data: { items: [] } }
  if (payload.data && typeof payload.data === 'object' && !Array.isArray(payload.data)) {
    for (const key of keys) {
      const value = payload.data[key]
      if (Array.isArray(value)) return value
    }
  }
  return []
}

export function extractTotal(payload, fallback = 0) {
  if (!payload || typeof payload !== 'object') return fallback
  const candidates = [payload.total, payload.count, payload.total_count]
  if (payload.data && typeof payload.data === 'object') {
    candidates.push(payload.data.total, payload.data.count)
  }
  for (const value of candidates) {
    const num = Number(value)
    if (Number.isFinite(num)) return num
  }
  const list = extractList(payload)
  return list.length || fallback
}

/** 依次尝试多个字段路径，返回第一个存在的值 */
export function pickValue(obj, paths, fallback = undefined) {
  if (!obj || typeof obj !== 'object') return fallback
  for (const path of paths) {
    const parts = String(path).split('.')
    let cur = obj
    let found = true
    for (const part of parts) {
      if (cur && typeof cur === 'object' && part in cur) {
        cur = cur[part]
      } else {
        found = false
        break
      }
    }
    if (found && cur !== undefined && cur !== null) return cur
  }
  return fallback
}

export function toNumber(value, fallback = 0) {
  const num = Number(value)
  return Number.isFinite(num) ? num : fallback
}

export function downloadBlob(blob, filename) {
  if (!blob) return
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

export function csvEscape(value) {
  const text = value === null || value === undefined ? '' : String(value)
  if (/[",\n\r]/.test(text)) {
    return `"${text.replace(/"/g, '""')}"`
  }
  return text
}

export function buildCsv(headers, rows) {
  const lines = [headers.map(csvEscape).join(',')]
  for (const row of rows) {
    lines.push((Array.isArray(row) ? row : Object.values(row)).map(csvEscape).join(','))
  }
  // UTF-8 BOM，避免 Excel 中文乱码
  return `\uFEFF${lines.join('\r\n')}`
}

export function safeJson(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  try {
    return JSON.stringify(value, null, 2)
  } catch (err) {
    return String(value)
  }
}

export function normalizeUser(raw, fallbackName = '') {
  if (!raw) return null
  if (typeof raw === 'string') {
    return { username: raw, display_name: raw, role: 'admin' }
  }
  const username = raw.username || raw.user || raw.name || fallbackName || 'admin'
  return {
    username,
    display_name: raw.display_name || raw.displayName || raw.nickname || username,
    role: raw.role || raw.user_role || 'admin',
  }
}

export function dateRangeToParams(range) {
  if (!Array.isArray(range) || range.length !== 2 || !range[0] || !range[1]) {
    return { date_from: '', date_to: '' }
  }
  const start = toDate(range[0])
  const end = toDate(range[1])
  if (!start || !end) return { date_from: '', date_to: '' }
  const startDay = new Date(start.getFullYear(), start.getMonth(), start.getDate(), 0, 0, 0)
  const endDay = new Date(end.getFullYear(), end.getMonth(), end.getDate(), 23, 59, 59)
  return {
    date_from: startDay.toISOString(),
    date_to: endDay.toISOString(),
  }
}
