/**
 * 本地埋点队列 + 批量上报（/api/v2/telemetry，≤100 条/批）
 *
 * - 本地命中（source=local）不阻塞 UI，先入队，定时/满阈值再批量上报；
 * - 上报失败保留在本地队列，下次启动或下次 flush 继续；
 * - app_version / offline_version 同时放进事件体与请求头（api.js 统一加头）。
 */

import { config } from '../config.js'
import { sendTelemetry } from './api.js'
import {
  readTelemetryQueue,
  writeTelemetryQueue,
  getSettings,
  getOfflineVersion,
  getDeviceId,
  getPlatform,
} from './storage.js'

let flushPromise = null
let timer = null
let pendingSinceFlush = 0
let lastError = ''

function normalizeEvent(raw) {
  const event = raw && typeof raw === 'object' ? raw : {}
  return {
    type: String(event.type || 'search').slice(0, 32),
    source: String(event.source || '').slice(0, 32),
    query: String(event.query || '').slice(0, config.queryMaxLength),
    elapsed_ms: Math.max(0, Math.round(Number(event.elapsed_ms) || 0)),
    success: event.success !== false,
    created_at: String(event.created_at || new Date().toISOString()),
    app_version: config.version,
    offline_version: String(event.offline_version || getOfflineVersion() || ''),
    platform: String(event.platform || getPlatform()),
    device_id: String(event.device_id || getDeviceId()),
  }
}

/** 入队一条埋点（超过上限丢弃最旧的，避免无限占用存储） */
export function enqueueTelemetry(rawEvent) {
  if (!getSettings().telemetryEnabled) return false
  const event = normalizeEvent(rawEvent)
  const queue = readTelemetryQueue()
  queue.push(event)
  while (queue.length > config.telemetryQueueLimit) queue.shift()
  writeTelemetryQueue(queue)
  pendingSinceFlush += 1
  if (pendingSinceFlush >= config.telemetryFlushThreshold) {
    // 不阻塞调用方
    flushTelemetry().catch(() => undefined)
  }
  return true
}

/** 搜索埋点快捷方法（兼容 elapsedMs / elapsed_ms 两种入参） */
export function trackSearch(event = {}) {
  const elapsed = event.elapsedMs != null ? event.elapsedMs : event.elapsed_ms
  return enqueueTelemetry({
    type: 'search',
    source: event.source,
    query: event.query,
    elapsed_ms: elapsed,
    success: event.success,
    offline_version: event.offline_version || event.offlineVersion,
  })
}

/** 队列长度 */
export function getPendingTelemetryCount() {
  return readTelemetryQueue().length
}

export function getTelemetryLastError() {
  return lastError
}

/**
 * 批量上报：按 ≤100 条分批，失败即停止并保留剩余队列（下次继续）。
 * @param {object} [options] { force }
 */
export async function flushTelemetry(options = {}) {
  if (flushPromise) return flushPromise
  flushPromise = (async () => {
    if (!getSettings().telemetryEnabled && !options.force) {
      return { ok: true, sent: 0, remaining: getPendingTelemetryCount(), skipped: true }
    }
    let sent = 0
    while (true) {
      const queue = readTelemetryQueue()
      if (!queue.length) break
      const batch = queue.slice(0, Math.min(config.telemetryBatchSize, 100))
      try {
        const response = await sendTelemetry(batch)
        const accepted = Number(response && response.accepted)
        const removed = Number.isFinite(accepted) && accepted >= 0 ? Math.min(accepted, batch.length) : batch.length
        const rest = readTelemetryQueue().slice(removed)
        writeTelemetryQueue(rest)
        sent += removed
        lastError = ''
        if (removed < batch.length) break
      } catch (error) {
        lastError = String(error && error.message ? error.message : error)
        break
      }
    }
    pendingSinceFlush = 0
    return { ok: lastError === '', sent, remaining: getPendingTelemetryCount(), error: lastError || undefined }
  })().finally(() => {
    flushPromise = null
  })
  return flushPromise
}

/** 启动定时上报（App.vue onLaunch 调用；App onHide 时主动 flush） */
export function startTelemetryAutoFlush() {
  stopTelemetryAutoFlush()
  if (typeof setInterval !== 'function') return
  timer = setInterval(() => {
    flushTelemetry().catch(() => undefined)
  }, config.telemetryFlushIntervalMs)
}

export function stopTelemetryAutoFlush() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

export default {
  trackSearch,
  enqueueTelemetry,
  flushTelemetry,
  getPendingTelemetryCount,
  startTelemetryAutoFlush,
  stopTelemetryAutoFlush,
}
