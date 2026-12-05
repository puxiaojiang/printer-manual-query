/**
 * 本地故障库入口（平台适配层）
 *
 * - APP-PLUS：使用 plus.sqlite（正式发布路径）。打开库后设置 WAL/NORMAL/busy_timeout，
 *   建表 + 普通索引 + FTS5（不可用自动降级 LIKE），损坏自动重建。
 * - H5 / 其它：条件编译替换为 IndexedDB + 内存适配器（仅预览/回归，不承载正式数据）。
 *
 * 真正的 SQL 与检索/增量逻辑全部在 utils/sqlite-core.js，本文件只负责平台 I/O。
 */

import { config } from '../config.js'
import {
  initDatabaseWithRunner,
  searchLocalWithRunner,
  getLocalStatsWithRunner,
  applyOfflinePlanWithRunner,
  resetLocalDataWithRunner,
  getRecentSyncLogWithRunner,
  addSyncLogWithRunner,
  memoryLocalSearch,
  cardToLocalRow,
  localRowToCard,
} from './sqlite-core.js'
import {
  updateSyncState,
  getSyncState,
  getOfflineVersion,
  getLocalCardCount,
  storageGetJson,
  storageSetJson,
  KEYS,
} from './storage.js'

const CORRUPTION_PATTERN = /not a database|malformed|encrypted|file is not a database|disk i\/o error|database corruption/i

function toError(error, fallback = '本地数据库操作失败') {
  if (error instanceof Error) return error
  const message = error && (error.message || error.errMsg || error.error)
  return new Error(message ? String(message) : fallback)
}

function isCorruptionError(error) {
  const message = String((error && (error.message || error.errMsg)) || error || '')
  return CORRUPTION_PATTERN.test(message)
}

/* ======================================================================
 * APP-PLUS：plus.sqlite 适配
 * ==================================================================== */

function plusSqliteAvailable() {
  try {
    return typeof plus !== 'undefined' && Boolean(plus.sqlite)
  } catch (e) {
    return false
  }
}

function waitForPlusReady(timeoutMs = 5000) {
  if (plusSqliteAvailable()) return Promise.resolve()
  return new Promise((resolve) => {
    let settled = false
    const finish = () => {
      if (settled) return
      settled = true
      resolve()
    }
    try {
      if (typeof document !== 'undefined' && document.addEventListener) {
        document.addEventListener('plusready', finish, { once: true })
      }
    } catch (e) {
      // ignore
    }
    setTimeout(finish, timeoutMs)
  })
}

/** 把 ? 占位符安全内联为 SQL 字面量（plus.sqlite 不支持参数绑定） */
export function interpolateParams(sql, params) {
  if (!params || !params.length) return String(sql)
  if (!/\?/.test(sql)) return String(sql)
  let index = 0
  return String(sql).replace(/\?/g, () => {
    const value = params[index]
    index += 1
    if (value === null || value === undefined) return 'NULL'
    if (typeof value === 'number') return Number.isFinite(value) ? String(value) : 'NULL'
    if (typeof value === 'boolean') return value ? '1' : '0'
    return `'${String(value).replace(/'/g, "''")}'`
  })
}

function createPlusRunner() {
  let opened = false

  const call = (method, options) =>
    new Promise((resolve, reject) => {
      try {
        plus.sqlite[method]({
          name: config.dbName,
          ...options,
          success: (data) => resolve(data),
          fail: (error) => reject(toError(error, `plus.sqlite.${method} 失败`)),
        })
      } catch (error) {
        reject(toError(error, `plus.sqlite.${method} 调用异常`))
      }
    })

  const runner = {
    kind: 'plus',
    get opened() {
      return opened
    },
    async open() {
      if (opened) return
      try {
        const isOpen =
          typeof plus.sqlite.isOpenDatabase === 'function' &&
          plus.sqlite.isOpenDatabase({ name: config.dbName, path: config.dbPath })
        if (!isOpen) {
          await call('openDatabase', { path: config.dbPath })
        }
        opened = true
      } catch (error) {
        opened = false
        throw toError(error, '打开本地数据库失败')
      }
    },
    async close() {
      if (!opened) return
      try {
        await call('closeDatabase')
      } catch (e) {
        // ignore
      }
      opened = false
    },
    async exec(sql) {
      await runner.open()
      await call('executeSql', { sql: String(sql) })
    },
    async execute(sql, params = []) {
      await runner.open()
      await call('executeSql', { sql: interpolateParams(sql, params) })
    },
    async queryAll(sql, params = []) {
      await runner.open()
      const rows = await call('selectSql', { sql: interpolateParams(sql, params) })
      return Array.isArray(rows) ? rows : []
    },
    async queryOne(sql, params = []) {
      const rows = await runner.queryAll(sql, params)
      return rows.length ? rows[0] : null
    },
  }
  return runner
}

function removePlusDatabaseFiles() {
  return new Promise((resolve) => {
    const paths = [config.dbPath, `${config.dbPath}-wal`, `${config.dbPath}-shm`]
    let pending = paths.length
    let done = false
    const finish = () => {
      pending -= 1
      if (pending <= 0 && !done) {
        done = true
        resolve()
      }
    }
    for (const path of paths) {
      try {
        plus.io.resolveLocalFileSystemURL(
          path,
          (entry) => {
            try {
              entry.remove(finish, finish)
            } catch (e) {
              finish()
            }
          },
          finish
        )
      } catch (e) {
        finish()
      }
      setTimeout(finish, 900)
    }
  })
}

function createPlusAdapter() {
  let runner = null
  let initPromise = null
  let state = { ready: false, ftsAvailable: true, walEnabled: false, warnings: [], error: '' }

  const enqueue = (() => {
    let queue = Promise.resolve()
    return (task) => {
      const run = queue.then(task, task)
      queue = run.then(
        () => undefined,
        () => undefined
      )
      return run
    }
  })()

  async function openAndInit() {
    await waitForPlusReady()
    if (!plusSqliteAvailable()) throw new Error('当前环境不支持 plus.sqlite（H5 预览请使用 Web 适配器）')
    runner = runner || createPlusRunner()
    try {
      await runner.open()
      const result = await initDatabaseWithRunner(runner)
      state = {
        ready: true,
        ftsAvailable: result.ftsAvailable,
        walEnabled: result.walEnabled,
        warnings: result.warnings,
        error: '',
      }
      const stats = await getLocalStatsWithRunner(runner)
      updateSyncState({ offlineVersion: stats.version || getOfflineVersion(), cardCount: stats.cardCount })
      return state
    } catch (error) {
      if (!isCorruptionError(error)) throw error
      // 数据库损坏：关闭 → 删除文件 → 重建（docs/00 风险清单：损坏自动重建）
      state.warnings.push(`检测到本地数据库损坏，已自动重建：${error.message}`)
      await runner.close()
      await removePlusDatabaseFiles()
      runner = createPlusRunner()
      await runner.open()
      const result = await initDatabaseWithRunner(runner)
      state = {
        ready: true,
        ftsAvailable: result.ftsAvailable,
        walEnabled: result.walEnabled,
        warnings: [...state.warnings, ...result.warnings],
        error: '',
      }
      try {
        await runner.execute(
          'INSERT INTO sync_log (version, status, detail, created_at) VALUES (?, ?, ?, ?)',
          ['', 'db_rebuilt', String(error.message || 'database corrupted'), new Date().toISOString()]
        )
      } catch (logError) {
        // ignore
      }
      updateSyncState({ offlineVersion: '', cardCount: 0, lastError: '本地数据库损坏，已自动重建' })
      return state
    }
  }

  return {
    kind: 'plus',
    get state() {
      return state
    },
    init() {
      if (!initPromise) {
        initPromise = enqueue(openAndInit).catch((error) => {
          initPromise = null
          state = { ...state, ready: false, error: toError(error).message }
          throw toError(error)
        })
      }
      return initPromise
    },
    async search(query, options = {}) {
      await this.init()
      return enqueue(() =>
        searchLocalWithRunner(runner, query, {
          limit: options.limit || config.localLimit,
          ftsAvailable: state.ftsAvailable,
        })
      )
    },
    async stats() {
      await this.init()
      return enqueue(() => getLocalStatsWithRunner(runner))
    },
    async apply(plan, options = {}) {
      await this.init()
      return enqueue(async () => {
        const result = await applyOfflinePlanWithRunner(runner, plan, {
          ftsAvailable: state.ftsAvailable,
          meta: { fts_available: state.ftsAvailable ? '1' : '0' },
          hooks: options.hooks,
        })
        updateSyncState({
          offlineVersion: result.version,
          cardCount: result.cardCount,
          lastSyncAt: Date.now(),
          lastError: '',
        })
        return result
      })
    },
    async reset() {
      await this.init()
      return enqueue(async () => {
        await resetLocalDataWithRunner(runner, { ftsAvailable: state.ftsAvailable })
        updateSyncState({ offlineVersion: '', cardCount: 0, lastSyncAt: 0, lastError: '' })
        return { ok: true }
      })
    },
    async syncLogs(limit = 10) {
      await this.init()
      return enqueue(() => getRecentSyncLogWithRunner(runner, limit))
    },
    async syncLog(entry) {
      await this.init()
      return enqueue(() => addSyncLogWithRunner(runner, entry))
    },
    async rebuild() {
      const previous = runner
      if (previous) await previous.close().catch(() => undefined)
      runner = null
      initPromise = null
      await removePlusDatabaseFiles()
      return this.init()
    },
  }
}

/* ======================================================================
 * H5 / 非 App 环境：IndexedDB + 内存适配器（预览用）
 * ==================================================================== */

const IDB_NAME = 'ywt_offline_preview'
const IDB_STORE = 'cards'
const IDB_VERSION = 1

function openIndexedDb() {
  return new Promise((resolve) => {
    try {
      if (typeof indexedDB === 'undefined') {
        resolve(null)
        return
      }
      const request = indexedDB.open(IDB_NAME, IDB_VERSION)
      request.onupgradeneeded = () => {
        const db = request.result
        if (!db.objectStoreNames.contains(IDB_STORE)) {
          db.createObjectStore(IDB_STORE, { keyPath: 'id' })
        }
      }
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => resolve(null)
    } catch (e) {
      resolve(null)
    }
  })
}

async function idbLoadCards() {
  const db = await openIndexedDb()
  if (!db) return []
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(IDB_STORE, 'readonly')
      const request = tx.objectStore(IDB_STORE).getAll()
      request.onsuccess = () => resolve(Array.isArray(request.result) ? request.result : [])
      request.onerror = () => resolve([])
    } catch (e) {
      resolve([])
    }
  })
}

async function idbSaveCards(cards) {
  const db = await openIndexedDb()
  if (!db) return false
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(IDB_STORE, 'readwrite')
      const store = tx.objectStore(IDB_STORE)
      store.clear()
      for (const card of cards) store.put(card)
      tx.oncomplete = () => resolve(true)
      tx.onerror = () => resolve(false)
      tx.onabort = () => resolve(false)
    } catch (e) {
      resolve(false)
    }
  })
}

const WEB_META_KEY = 'ywt_web_local_meta'

function createWebAdapter() {
  let cards = []
  let initPromise = null
  let state = {
    ready: false,
    ftsAvailable: false,
    walEnabled: false,
    warnings: ['H5 预览环境：本地库为 IndexedDB 适配器，仅用于页面预览/回归，不是发布路径'],
    error: '',
  }

  const persistMeta = () => {
    const meta = {
      offline_version: storageGetJson(WEB_META_KEY, {})?.offline_version || '',
      last_sync_at: storageGetJson(WEB_META_KEY, {})?.last_sync_at || '',
      card_count: cards.length,
    }
    storageSetJson(WEB_META_KEY, meta)
    updateSyncState({ offlineVersion: meta.offline_version, cardCount: meta.card_count, lastSyncAt: meta.last_sync_at || 0 })
  }

  const readMeta = () => storageGetJson(WEB_META_KEY, {}) || {}

  async function load() {
    cards = (await idbLoadCards()).map((card) => {
      if (card && card.search_text) return card
      return { ...card, search_text: '' }
    })
    state = { ...state, ready: true }
    const meta = readMeta()
    updateSyncState({
      offlineVersion: meta.offline_version || getOfflineVersion(),
      cardCount: cards.length,
      lastSyncAt: meta.last_sync_at || getSyncState().lastSyncAt || 0,
    })
    return state
  }

  return {
    kind: 'web',
    get state() {
      return state
    },
    init() {
      if (!initPromise) initPromise = load()
      return initPromise
    },
    async search(query, options = {}) {
      await this.init()
      const result = memoryLocalSearch(cards, query, { limit: options.limit || config.localLimit })
      return { ...result, ftsAvailable: false }
    },
    async stats() {
      await this.init()
      const meta = readMeta()
      return {
        cardCount: cards.length,
        latestUpdatedAt: '',
        version: meta.offline_version || '',
        lastSyncAt: meta.last_sync_at || '',
        schemaVersion: 'web-preview',
        ftsAvailable: false,
        walEnabled: false,
      }
    },
    async apply(plan) {
      await this.init()
      const map = new Map(cards.map((card) => [card.id, card]))
      if (plan.full) {
        cards = plan.cards.slice()
      } else {
        for (const card of plan.cards) map.set(card.id, card)
        for (const id of plan.deleteIds || []) map.delete(id)
        cards = Array.from(map.values())
      }
      storageSetJson(WEB_META_KEY, {
        offline_version: plan.version,
        last_sync_at: new Date().toISOString(),
        card_count: cards.length,
      })
      await persistMeta()
      updateSyncState({ offlineVersion: plan.version, cardCount: cards.length, lastSyncAt: Date.now(), lastError: '' })
      return {
        ok: true,
        version: plan.version,
        cardCount: cards.length,
        upserts: plan.cards.length,
        deletes: plan.full ? 'full' : (plan.deleteIds || []).length,
        full: Boolean(plan.full),
      }
    },
    async reset() {
      await this.init()
      cards = []
      storageSetJson(WEB_META_KEY, { offline_version: '', last_sync_at: '', card_count: 0 })
      await idbSaveCards([])
      updateSyncState({ offlineVersion: '', cardCount: 0, lastSyncAt: 0, lastError: '' })
      return { ok: true }
    },
    async syncLogs() {
      return []
    },
    async syncLog(entry) {
      // H5 预览环境不落 SQLite；错误信息已写入 storage sync_state
      void entry
      return null
    },
    async rebuild() {
      await this.reset()
      return this.init()
    },
  }
}

/* ======================================================================
 * 统一入口
 * ==================================================================== */

let adapter = null

function createPlatformAdapter() {
  // #ifdef APP-PLUS
  if (plusSqliteAvailable()) return createPlusAdapter()
  // #endif
  return createWebAdapter()
}

export function getLocalAdapter() {
  if (!adapter) adapter = createPlatformAdapter()
  return adapter
}

export function isAppPlusRuntime() {
  // #ifdef APP-PLUS
  return plusSqliteAvailable()
  // #endif
  // eslint-disable-next-line no-unreachable
  return false
}

/** 启动时调用：打开库 / 建表 / WAL / FTS 降级 / 损坏重建 */
export async function initLocalDatabase() {
  return getLocalAdapter().init()
}

/** 本地检索（第一步，命中不发起网络请求） */
export async function searchLocalCards(query, options = {}) {
  const current = getLocalAdapter()
  const result = await current.search(query, options)
  return { ...result, adapterKind: current.kind }
}

/** 本地库统计 */
export async function getLocalStats() {
  return getLocalAdapter().stats()
}

/** 应用同步计划（事务 / 失败回滚） */
export async function applyLocalPlan(plan, options = {}) {
  return getLocalAdapter().apply(plan, options)
}

/** 清空本地故障库 */
export async function resetLocalDatabase() {
  return getLocalAdapter().reset()
}

/** 清空缓存并重建（设置页「清理缓存」） */
export async function clearLocalCache() {
  const current = getLocalAdapter()
  if (typeof current.rebuild === 'function') return current.rebuild()
  return current.reset()
}

/** 最近同步日志（APP 端） */
export async function getRecentSyncLogs(limit = 10) {
  const current = getLocalAdapter()
  if (typeof current.syncLogs === 'function') return current.syncLogs(limit)
  return []
}

/** 写入一条同步日志（sync_log 表；失败静默） */
export async function logSyncEntry(entry) {
  const current = getLocalAdapter()
  if (typeof current.syncLog === 'function') return current.syncLog(entry)
  return null
}

/** 当前本地库版本（从 storage 镜像读取，供请求头快速使用） */
export function currentOfflineVersion() {
  return getOfflineVersion()
}

export function currentLocalCardCount() {
  return getLocalCardCount()
}

export { cardToLocalRow, localRowToCard, KEYS }
