/**
 * 本地存储封装（优先 uni storage，非 uni 环境退化为内存 Map，便于 Node 单测复用）
 *
 * 说明：离线故障库本体走 SQLite（utils/sqlite.js）；这里只放 token、设备号、
 * 搜索历史、常用机型、同步状态、埋点队列等轻量数据。
 */

import { config } from '../config.js'
import { uuid, safeJsonParse } from './util.js'

const memory = new Map()

function hasUniStorage() {
  return typeof uni !== 'undefined' && uni && typeof uni.getStorageSync === 'function'
}

function rawGet(key) {
  if (hasUniStorage()) {
    try {
      const value = uni.getStorageSync(key)
      return value === '' || value === undefined ? null : value
    } catch (e) {
      return memory.has(key) ? memory.get(key) : null
    }
  }
  return memory.has(key) ? memory.get(key) : null
}

function rawSet(key, value) {
  if (hasUniStorage()) {
    try {
      uni.setStorageSync(key, value)
      return
    } catch (e) {
      memory.set(key, value)
      return
    }
  }
  memory.set(key, value)
}

function rawRemove(key) {
  if (hasUniStorage()) {
    try {
      uni.removeStorageSync(key)
    } catch (e) {
      // ignore
    }
  }
  memory.delete(key)
}

export const KEYS = {
  TOKEN: 'ywt_token',
  TOKEN_EXPIRES_AT: 'ywt_token_expires_at',
  USER: 'ywt_user',
  DEVICE_ID: 'ywt_device_id',
  HISTORY: 'ywt_search_history',
  COMMON_MODELS: 'ywt_common_models',
  SETTINGS: 'ywt_settings',
  TELEMETRY_QUEUE: 'ywt_telemetry_queue',
  TELEMETRY_FAILED: 'ywt_telemetry_failed_count',
  SYNC_STATE: 'ywt_sync_state',
  OFFLINE_VERSION: 'ywt_offline_version',
  LOCAL_CARD_COUNT: 'ywt_local_card_count',
  LAST_ERROR: 'ywt_last_sync_error',
}

export function storageGet(key, fallback = null) {
  const value = rawGet(key)
  if (value === null || value === undefined) return fallback
  return value
}

export function storageGetJson(key, fallback) {
  const raw = rawGet(key)
  if (raw === null || raw === undefined) return fallback
  if (typeof raw === 'object') return raw
  return safeJsonParse(raw, fallback)
}

export function storageSet(key, value) {
  rawSet(key, value)
}

export function storageSetJson(key, value) {
  rawSet(key, JSON.stringify(value))
}

export function storageRemove(key) {
  rawRemove(key)
}

/* ---------------- 设备标识 ---------------- */

export function getDeviceId() {
  let deviceId = storageGet(KEYS.DEVICE_ID)
  if (!deviceId) {
    const platform = getPlatform()
    const suffix = uuid().replace(/-/g, '').slice(0, 12)
    deviceId = `${platform === 'android' ? 'and' : platform}-${suffix}`
    storageSet(KEYS.DEVICE_ID, deviceId)
  }
  return deviceId
}

export function getPlatform() {
  // #ifdef APP-PLUS
  try {
    const system = typeof uni !== 'undefined' && uni.getSystemInfoSync ? uni.getSystemInfoSync() : null
    if (system && system.platform) return String(system.platform).toLowerCase()
  } catch (e) {
    // ignore
  }
  // #endif
  const ua = typeof navigator !== 'undefined' && navigator.userAgent ? navigator.userAgent : ''
  if (/android/i.test(ua)) return 'android'
  if (/iphone|ipad|ipod/i.test(ua)) return 'ios'
  return 'h5'
}

/* ---------------- 设备 Token ---------------- */

export function getStoredToken() {
  const token = storageGet(KEYS.TOKEN, '')
  if (!token) return null
  const expiresAt = Number(storageGet(KEYS.TOKEN_EXPIRES_AT, 0)) || 0
  return { token, expiresAt }
}

export function saveStoredToken(token, expiresInSeconds) {
  if (!token) return
  const ttl = Math.max(60, Number(expiresInSeconds) || 0)
  storageSet(KEYS.TOKEN, token)
  storageSet(KEYS.TOKEN_EXPIRES_AT, Date.now() + ttl * 1000)
}

export function clearStoredToken() {
  storageRemove(KEYS.TOKEN)
  storageRemove(KEYS.TOKEN_EXPIRES_AT)
  storageRemove(KEYS.USER)
}

export function getUserInfo() {
  return storageGetJson(KEYS.USER, null)
}

export function saveUserInfo(user) {
  if (user) storageSetJson(KEYS.USER, user)
}

/* ---------------- 设置 ---------------- */

const DEFAULT_SETTINGS = { autoUpdate: true, telemetryEnabled: true }

export function getSettings() {
  const saved = storageGetJson(KEYS.SETTINGS, {}) || {}
  return { ...DEFAULT_SETTINGS, ...saved }
}

export function saveSettings(patch) {
  const next = { ...getSettings(), ...(patch || {}) }
  storageSetJson(KEYS.SETTINGS, next)
  return next
}

/* ---------------- 搜索历史 ---------------- */

function sanitizeHistoryItem(item) {
  if (!item || !item.query) return null
  return {
    query: String(item.query).slice(0, config.queryMaxLength),
    source: String(item.source || ''),
    at: Number(item.at) || Date.now(),
  }
}

export function listHistory() {
  const list = storageGetJson(KEYS.HISTORY, [])
  if (!Array.isArray(list)) return []
  return list.map(sanitizeHistoryItem).filter(Boolean)
}

export function addHistoryEntry(query, source) {
  const text = String(query || '').trim()
  if (!text) return listHistory()
  const entry = { query: text, source: source || '', at: Date.now() }
  const rest = listHistory().filter((item) => item.query !== text)
  const next = [entry, ...rest].slice(0, config.historyLimit)
  storageSetJson(KEYS.HISTORY, next)
  return next
}

export function clearHistory() {
  storageRemove(KEYS.HISTORY)
}

/* ---------------- 常用机型/品牌计数（由查询历史聚合） ---------------- */

export function listCommonModels() {
  const raw = storageGetJson(KEYS.COMMON_MODELS, {})
  if (!raw || typeof raw !== 'object') return []
  return Object.keys(raw)
    .map((model) => ({ model, count: Number(raw[model]) || 0 }))
    .filter((item) => item.count > 0)
    .sort((a, b) => b.count - a.count)
    .slice(0, config.commonModelLimit)
}

const MODEL_PATTERN = /\b[A-Za-z]{1,6}[-_]?\d{2,5}[A-Za-z]{0,4}\b/g

export function recordCommonModelsFromQuery(query) {
  const text = String(query || '')
  const matches = text.match(MODEL_PATTERN) || []
  if (!matches.length) return listCommonModels()
  const raw = storageGetJson(KEYS.COMMON_MODELS, {}) || {}
  for (const match of matches.slice(0, 2)) {
    const model = match.replace(/[-_]/g, '').toUpperCase()
    raw[model] = (Number(raw[model]) || 0) + 1
  }
  storageSetJson(KEYS.COMMON_MODELS, raw)
  return listCommonModels()
}

/* ---------------- 同步状态镜像 ---------------- */

export function getSyncState() {
  return (
    storageGetJson(KEYS.SYNC_STATE, null) || {
      offlineVersion: '',
      cardCount: 0,
      lastSyncAt: 0,
      lastAutoCheckAt: 0,
      lastError: '',
    }
  )
}

export function updateSyncState(patch) {
  const next = { ...getSyncState(), ...(patch || {}) }
  storageSetJson(KEYS.SYNC_STATE, next)
  if (patch && Object.prototype.hasOwnProperty.call(patch, 'offlineVersion')) {
    storageSet(KEYS.OFFLINE_VERSION, next.offlineVersion || '')
  }
  if (patch && Object.prototype.hasOwnProperty.call(patch, 'cardCount')) {
    storageSet(KEYS.LOCAL_CARD_COUNT, Number(next.cardCount) || 0)
  }
  if (patch && Object.prototype.hasOwnProperty.call(patch, 'lastError')) {
    storageSet(KEYS.LAST_ERROR, next.lastError || '')
  }
  return next
}

export function getOfflineVersion() {
  return String(storageGet(KEYS.OFFLINE_VERSION, storageGetJson(KEYS.SYNC_STATE, {})?.offlineVersion || '') || '')
}

export function getLocalCardCount() {
  return Number(storageGet(KEYS.LOCAL_CARD_COUNT, 0)) || 0
}

/* ---------------- 埋点队列（telemetry.js 使用） ---------------- */

export function readTelemetryQueue() {
  const list = storageGetJson(KEYS.TELEMETRY_QUEUE, [])
  return Array.isArray(list) ? list : []
}

export function writeTelemetryQueue(list) {
  storageSetJson(KEYS.TELEMETRY_QUEUE, Array.isArray(list) ? list : [])
}
