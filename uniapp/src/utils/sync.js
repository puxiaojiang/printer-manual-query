/**
 * 离线库同步（/api/v2/offline/*）
 *
 * 完整链路（docs/01 §2.4、docs/02 §5）：
 *   检查 latest → 拉 manifest → HMAC-SHA256 签名校验 → base_version 决定增量/全量
 *   → 分块下载（失败重试 / 已校验分块断点复用）→ 每块 MD5 校验
 *   → gzip 解压 → JSONL 解析 → 本地事务应用（add/update/delete）→ meta.version
 *   → 上报 /api/v2/offline/report
 *
 * 异常策略：断网 / 下载中断 / MD5 或签名或 JSON 解析失败 → 不破坏旧库（事务回滚），
 * 记录 sync_log 与错误信息，下次自动/手动重试。
 */

import { gunzipSync, strFromU8 } from 'fflate'
import { config } from '../config.js'
import {
  fetchOfflineLatest,
  fetchOfflineManifest,
  downloadChunk,
  reportOfflineVersion,
  isNetworkError,
} from './api.js'
import { initLocalDatabase, getLocalStats, applyLocalPlan, logSyncEntry } from './sqlite.js'
import { buildApplyPlan, shouldApplyVersion, compareVersions } from './sqlite-core.js'
import { verifyManifestSignature, verifyChunkMd5 } from './offline-verify.js'
import { getSettings, getSyncState, updateSyncState } from './storage.js'
import { getChunkCache } from './chunk-cache.js'
import { errorMessage } from './util.js'

/* ---------------- 进度事件 ---------------- */

const progressListeners = new Set()

/**
 * 订阅同步进度。事件形如：
 * {phase:'checking'|'manifest'|'download'|'verify'|'apply'|'done'|'error', status, percent, message, ...}
 */
export function onSyncProgress(listener) {
  if (typeof listener !== 'function') return () => undefined
  progressListeners.add(listener)
  return () => progressListeners.delete(listener)
}

function emitProgress(event) {
  const payload = { ...event, at: Date.now() }
  for (const listener of Array.from(progressListeners)) {
    try {
      listener(payload)
    } catch (e) {
      // 单个监听器异常不影响同步
    }
  }
  try {
    if (typeof uni !== 'undefined' && typeof uni.$emit === 'function') {
      uni.$emit('ywt:sync-progress', payload)
    }
  } catch (e) {
    // ignore
  }
}

function createSyncError(message, code, extra) {
  const error = new Error(message)
  error.name = 'SyncError'
  error.code = code || 'sync_error'
  if (extra && typeof extra === 'object') Object.assign(error, extra)
  return error
}

/* ---------------- 版本检查 ---------------- */

/**
 * 检查离线库是否有更新（不下载）。
 * @param {object} [options] { init?: boolean }
 * @returns {Promise<object>}
 */
export async function checkForUpdates(options = {}) {
  await initLocalDatabase()
  const stats = await getLocalStats()
  const currentVersion = stats.version || ''
  const response = await fetchOfflineLatest(currentVersion)
  const latest = response && response.latest && typeof response.latest === 'object' ? response.latest : null
  const latestVersion = latest ? String(latest.version || '') : ''
  const minSupportedVersion = String(
    (response && response.min_supported_version) || (latest && latest.min_supported_version) || ''
  )
  const updateAvailable = Boolean(
    (response && response.update_available) ||
      (latestVersion && compareVersions(latestVersion, currentVersion) > 0)
  )
  const required = Boolean(
    (response && response.update_required) ||
      (latest && (latest.required || latest.update_required)) ||
      (minSupportedVersion && currentVersion && compareVersions(minSupportedVersion, currentVersion) > 0)
  )
  const updateType =
    (response && response.update_type) || (latest && latest.base_version ? 'delta' : 'full')
  return {
    ok: true,
    currentVersion,
    latest,
    latestVersion,
    updateAvailable,
    updateType,
    required,
    minSupportedVersion,
    cardCount: stats.cardCount,
    raw: response,
  }
}

/* ---------------- 下载 / 校验 / 解析 ---------------- */

function chunkPercent(index, total, from, to) {
  if (!total) return to
  return Math.round(from + ((index + 1) / total) * (to - from))
}

async function downloadAllChunks(version, chunks) {
  const sorted = chunks
    .map((chunk) => ({ ...chunk, seq: Number(chunk.seq) }))
    .sort((a, b) => a.seq - b.seq)
  const cache = getChunkCache()
  const buffers = []
  let downloadedBytes = 0
  const declaredTotal = sorted.reduce((sum, chunk) => sum + (Number(chunk.size) || 0), 0)

  for (let index = 0; index < sorted.length; index += 1) {
    const chunk = sorted[index]
    const expectedMd5 = String(chunk.md5 || '').toLowerCase()
    let bytes = null
    let fromCache = false

    // 断点续传：上次已下载并校验过的分块直接复用（仍会再校验一次 MD5）
    try {
      const cached = await cache.get(version, chunk.seq)
      if (cached && cached.length) {
        if (!expectedMd5 || verifyChunkMd5(cached, expectedMd5)) {
          bytes = cached
          fromCache = true
        }
      }
    } catch (e) {
      bytes = null
    }

    if (!bytes) {
      bytes = await downloadChunk(version, chunk.seq, {
        expectedMd5,
        onRetry: (info) => {
          emitProgress({
            phase: 'download',
            status: 'retry',
            version,
            seq: chunk.seq,
            attempt: info.attempt,
            chunkIndex: index + 1,
            totalChunks: sorted.length,
            message: `第 ${chunk.seq} 块下载失败，正在重试（${info.attempt}）…`,
            percent: chunkPercent(index, sorted.length, 5, 75),
          })
        },
      })
      try {
        await cache.put(version, chunk.seq, bytes)
      } catch (e) {
        // 缓存失败不影响本次应用
      }
    }

    downloadedBytes += bytes.length
    buffers.push(bytes)
    emitProgress({
      phase: 'download',
      status: fromCache ? 'cached' : 'chunk',
      version,
      seq: chunk.seq,
      chunkIndex: index + 1,
      totalChunks: sorted.length,
      downloadedBytes,
      totalBytes: declaredTotal || downloadedBytes,
      fromCache,
      percent: chunkPercent(index, sorted.length, 5, 75),
      message: `下载分块 ${index + 1}/${sorted.length}`,
    })
  }

  return buffers
}

function parseJsonlChunk(bytes, chunkIndex) {
  let decompressed
  try {
    decompressed = gunzipSync(bytes)
  } catch (error) {
    throw createSyncError(`第 ${chunkIndex + 1} 个分块 gzip 解压失败（文件损坏）`, 'decompress_failed', {
      cause: error,
    })
  }
  let text
  try {
    text = strFromU8(decompressed)
  } catch (error) {
    throw createSyncError(`第 ${chunkIndex + 1} 个分块 UTF-8 解码失败`, 'decode_failed', { cause: error })
  }
  const cards = []
  const lines = text.split('\n')
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index].trim()
    if (!line) continue
    let card
    try {
      card = JSON.parse(line)
    } catch (error) {
      throw createSyncError(
        `第 ${chunkIndex + 1} 个分块 JSONL 第 ${index + 1} 行解析失败`,
        'parse_failed',
        { cause: error }
      )
    }
    if (!card || typeof card !== 'object' || !card.id) {
      throw createSyncError(`第 ${chunkIndex + 1} 个分块 JSONL 第 ${index + 1} 行缺少 id`, 'parse_failed')
    }
    if (card.deleted === true) {
      // 兜底：个别行可能带删除标记
      cards.push({ id: card.id, __deleted: true })
    } else {
      cards.push(card)
    }
  }
  return cards
}

function splitDeletedRows(cards) {
  const kept = []
  const deleted = []
  for (const card of cards) {
    if (card && card.__deleted) deleted.push(card.id)
    else kept.push(card)
  }
  return { kept, deleted }
}

async function verifyChunkCount(manifest, chunks) {
  const declared = Number(manifest.chunk_count)
  if (Number.isFinite(declared) && declared > 0 && declared !== chunks.length) {
    throw createSyncError(`manifest 分块数量不一致（声明 ${declared}，实际 ${chunks.length}）`, 'chunk_count_mismatch')
  }
  const total = chunks.reduce((sum, chunk) => sum + (Number(chunk.size) || 0), 0)
  const declaredSize = Number(manifest.size || manifest.total_size || 0)
  if (declaredSize > 0 && total > 0 && Math.abs(declaredSize - total) > 1024) {
    // 大小仅作参考（不同实现可能为压缩前/后），差异太大时记录警告而非中止
    return { warning: `manifest 总大小与分块大小合计不一致（${declaredSize} vs ${total}），已按分块校验应用` }
  }
  return {}
}

/* ---------------- 应用 + 上报 ---------------- */

async function recordSyncFailure(version, status, detail) {
  try {
    await logSyncEntry({
      version: String(version || ''),
      status: String(status || ''),
      detail: String(detail || '').slice(0, 2000),
      created_at: new Date().toISOString(),
    })
  } catch (e) {
    // ignore
  }
  updateSyncState({ lastError: String(detail || '') })
}

async function reportSafely() {
  try {
    await reportOfflineVersion()
    return true
  } catch (e) {
    return false
  }
}

/* ---------------- 主流程 ---------------- */

let syncingPromise = null

export function isSyncing() {
  return Boolean(syncingPromise)
}

/**
 * 执行一次离线库同步（有更新才下载）。
 * @param {object} [options] { manual, repair }
 * @returns {Promise<object>}
 */
export async function performSync(options = {}) {
  if (syncingPromise) return syncingPromise
  syncingPromise = runSync(options).finally(() => {
    syncingPromise = null
  })
  return syncingPromise
}

async function runSync(options = {}) {
  const startedAt = Date.now()
  let currentVersion = ''
  try {
    emitProgress({ phase: 'checking', status: 'start', percent: 1, message: '检查离线库版本…' })

    await initLocalDatabase()
    const stats = await getLocalStats()
    currentVersion = stats.version || ''
    const update = await checkForUpdates()
    emitProgress({
      phase: 'checking',
      status: 'done',
      percent: 4,
      updateAvailable: update.updateAvailable,
      currentVersion,
      latestVersion: update.latestVersion,
      message: update.updateAvailable ? `发现新版本 ${update.latestVersion}` : '已是最新版本',
    })

    if (!update.updateAvailable && !(options.repair && update.latestVersion)) {
      return {
        ok: true,
        updated: false,
        currentVersion,
        latestVersion: update.latestVersion,
        message: update.latestVersion ? '已是最新版本' : '服务端暂未发布离线库',
        cardCount: stats.cardCount,
        elapsedMs: Date.now() - startedAt,
      }
    }

    const latest = update.latest || {}
    const targetVersion = String(latest.version || '')
    if (!targetVersion) throw createSyncError('服务端未返回离线库版本号', 'invalid_latest')

    // 版本单调校验（禁止降级）
    const versionDecision = shouldApplyVersion(currentVersion, targetVersion, { required: update.required })
    if (!versionDecision.ok) {
      if (versionDecision.action === 'downgrade') {
        throw createSyncError(versionDecision.reason, 'version_downgrade')
      }
      return {
        ok: true,
        updated: false,
        currentVersion,
        latestVersion: targetVersion,
        message: versionDecision.reason,
        elapsedMs: Date.now() - startedAt,
      }
    }

    emitProgress({ phase: 'manifest', status: 'start', percent: 5, message: '拉取 manifest…' })
    const manifestResponse = await fetchOfflineManifest(targetVersion)
    const manifest = manifestResponse && manifestResponse.manifest ? manifestResponse.manifest : null
    if (!manifest) throw createSyncError('服务端未返回 manifest', 'manifest_missing')
    if (String(manifest.version) !== targetVersion) {
      throw createSyncError('manifest 版本与 latest 版本不一致', 'manifest_version_mismatch')
    }

    emitProgress({ phase: 'manifest', status: 'verify', percent: 6, message: '校验 manifest HMAC 签名…' })
    if (!verifyManifestSignature(manifest, config.offlineVerifyKey)) {
      throw createSyncError(
        'manifest 签名校验失败：离线包可能被篡改、损坏或内置校验密钥版本不匹配，已中止（本地库未改动）',
        'signature_failed'
      )
    }
    emitProgress({ phase: 'manifest', status: 'done', percent: 8, message: 'manifest 签名校验通过' })

    const chunks = (Array.isArray(manifest.chunks) ? manifest.chunks : []).filter(
      (chunk) => chunk && chunk.seq !== undefined && chunk.seq !== null
    )
    if (!chunks.length) throw createSyncError('manifest 未包含分块列表', 'chunks_missing')
    const chunkCheck = await verifyChunkCount(manifest, chunks)
    const warnings = chunkCheck.warning ? [chunkCheck.warning] : []

    const baseVersion = String(manifest.base_version || '')
    const latestUpdateType = update.updateType === 'delta' ? 'delta' : 'full'
    const full = !baseVersion || latestUpdateType === 'full' || !currentVersion
    if (!full && baseVersion !== currentVersion) {
      throw createSyncError(
        `增量包基线版本 ${baseVersion} 与本地 ${currentVersion} 不一致，无法增量应用；请等待服务端发布全量包`,
        'base_mismatch'
      )
    }

    // 分块下载（分块级断点续传 + 重试 + MD5）
    const buffers = await downloadAllChunks(targetVersion, chunks)

    emitProgress({ phase: 'verify', status: 'start', percent: 78, message: '解压并解析离线包…' })
    const allCards = []
    for (let index = 0; index < buffers.length; index += 1) {
      const cards = parseJsonlChunk(buffers[index], index)
      for (const card of cards) allCards.push(card)
      emitProgress({
        phase: 'verify',
        status: 'chunk',
        percent: chunkPercent(index, buffers.length, 78, 84),
        message: `解析分块 ${index + 1}/${buffers.length}`,
      })
    }
    const { kept, deleted } = splitDeletedRows(allCards)
    const deletes = Array.from(
      new Set([...(Array.isArray(manifest.deletes) ? manifest.deletes.map(String) : []), ...deleted])
    )

    const plan = buildApplyPlan({
      version: targetVersion,
      baseVersion,
      cards: kept,
      deletes,
      full,
    })
    if (!plan.rows.length && !plan.full && !plan.deleteIds.length) {
      throw createSyncError('离线包内容为空，已中止应用', 'empty_package')
    }

    const finalDecision = shouldApplyVersion(currentVersion, plan.version, { required: update.required })
    if (!finalDecision.ok) {
      throw createSyncError(finalDecision.reason || '版本校验未通过', 'version_rejected')
    }

    emitProgress({
      phase: 'apply',
      status: 'start',
      percent: 85,
      message: `应用 ${plan.counts.upserts} 张故障卡（${full ? '全量' : '增量'}）…`,
    })
    const applied = await applyLocalPlan(plan)
    emitProgress({ phase: 'apply', status: 'done', percent: 99, message: '本地库已切换到新版本' })

    try {
      await getChunkCache().clear(targetVersion)
    } catch (e) {
      // ignore
    }

    updateSyncState({
      offlineVersion: applied.version,
      cardCount: applied.cardCount,
      lastSyncAt: Date.now(),
      lastError: '',
    })

    const reported = await reportSafely()
    emitProgress({ phase: 'done', status: 'done', percent: 100, message: '离线库更新完成' })

    return {
      ok: true,
      updated: true,
      currentVersion,
      latestVersion: targetVersion,
      version: applied.version,
      cardCount: applied.cardCount,
      upserts: applied.upserts,
      deletes: applied.deletes,
      full,
      reported,
      warnings,
      elapsedMs: Date.now() - startedAt,
    }
  } catch (error) {
    const message = errorMessage(error, '离线库更新失败')
    const code = error.code || (isNetworkError(error) ? 'network_error' : 'sync_failed')
    await recordSyncFailure(currentVersion, code, message)
    emitProgress({ phase: 'error', status: 'error', percent: 0, message, code })
    if (error && typeof error === 'object' && !error.code) error.code = code
    throw error
  }
}

/* ---------------- 启动自动更新 / 版本上报 ---------------- */

/** 启动时上报当前 App + 离线库版本（失败静默） */
export async function reportCurrentVersion() {
  try {
    return await reportOfflineVersion()
  } catch (e) {
    return null
  }
}

/**
 * 启动自动检查：自动更新开关打开且距上次检查超过 24h 才执行（每日一次）。
 * 失败不抛出（后台静默记录，可在设置页手动重试）。
 */
export async function autoSyncOnLaunch() {
  try {
    const settings = getSettings()
    if (!settings.autoUpdate) return { skipped: true, reason: 'auto_update_disabled' }
    const state = getSyncState()
    const now = Date.now()
    const lastCheck = Number(state.lastAutoCheckAt) || 0
    if (lastCheck && now - lastCheck < config.autoUpdateIntervalMs) {
      return { skipped: true, reason: 'not_due', lastAutoCheckAt: lastCheck }
    }
    updateSyncState({ lastAutoCheckAt: now })
    return await performSync({ manual: false })
  } catch (error) {
    return { ok: false, skipped: true, reason: 'auto_sync_failed', error: errorMessage(error) }
  }
}

/** 手动强制重新应用服务端当前版本（修复本地库用；仍需通过版本校验） */
export async function repairOfflineLibrary() {
  return performSync({ manual: true, repair: true })
}

/** 供设置页展示：当前同步状态摘要 */
export function getSyncSummary() {
  const state = getSyncState()
  return {
    offlineVersion: state.offlineVersion || '',
    cardCount: Number(state.cardCount) || 0,
    lastSyncAt: Number(state.lastSyncAt) || 0,
    lastAutoCheckAt: Number(state.lastAutoCheckAt) || 0,
    lastError: state.lastError || '',
    syncing: isSyncing(),
  }
}

export default {
  onSyncProgress,
  checkForUpdates,
  performSync,
  autoSyncOnLaunch,
  reportCurrentVersion,
  repairOfflineLibrary,
  getSyncSummary,
  isSyncing,
}
