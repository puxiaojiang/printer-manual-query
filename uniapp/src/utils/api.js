/**
 * API 封装（/api/v2）
 *
 * 职责：
 *  - baseURL 可配（src/config.js，本地调试可在设置页临时覆盖）
 *  - 设备 Token 存储 / 自动注册 / 自动刷新（X-App-Key → /api/v2/auth/device）
 *  - 旧系统账号密码登录（/api/v2/auth/login，换取同一套设备 Token）
 *  - 搜索、离线库（latest/manifest/chunk/report）、埋点上报封装
 *  - 超时/重试/错误归一（网络错误、鉴权错误、限流错误、服务错误）
 */

import { config } from '../config.js'
import {
  getStoredToken,
  saveStoredToken,
  clearStoredToken,
  saveUserInfo,
  getUserInfo,
  getDeviceId,
  getPlatform,
  storageGet,
  storageSet,
} from './storage.js'
import { currentOfflineVersion } from './sqlite.js'
import { sleep, uuid } from './util.js'
import { md5Hex } from './md5.js'

const API_BASE_OVERRIDE_KEY = 'ywt_api_base_url'

export function getApiBaseUrl() {
  const override = String(storageGet(API_BASE_OVERRIDE_KEY, '') || '').trim()
  return (override || config.apiBaseUrl || '').replace(/\/+$/, '')
}

/** 本地调试用：设置页可临时覆盖 API 地址（空字符串恢复默认） */
export function setApiBaseUrl(url) {
  const value = String(url || '').trim().replace(/\/+$/, '')
  if (value) storageSet(API_BASE_OVERRIDE_KEY, value)
  else storageSet(API_BASE_OVERRIDE_KEY, '')
}

/* ---------------- 错误类型 ---------------- */

export class ApiError extends Error {
  constructor(message, options = {}) {
    super(message)
    this.name = options.name || 'ApiError'
    this.code = options.code || 'api_error'
    this.statusCode = options.statusCode || 0
    this.retryAfter = options.retryAfter || 0
    this.data = options.data || null
    this.isNetworkError = Boolean(options.isNetworkError)
    this.isAuthError = Boolean(options.isAuthError)
  }
}

export function isNetworkError(error) {
  return Boolean(error && (error.isNetworkError || error.name === 'NetworkError'))
}

export function isAuthError(error) {
  return Boolean(error && (error.isAuthError || error.statusCode === 401 || error.statusCode === 403))
}

export function isRateLimited(error) {
  return Boolean(error && (error.statusCode === 429 || error.code === 'rate_limited'))
}

function parseBody(data) {
  if (data === null || data === undefined) return {}
  if (typeof data === 'object') return data
  if (typeof data === 'string') {
    try {
      return JSON.parse(data)
    } catch (e) {
      return { raw: data }
    }
  }
  return { raw: data }
}

function apiErrorFromResponse(statusCode, body) {
  const payload = body || {}
  const message =
    payload.error ||
    payload.message ||
    (statusCode === 429 ? '请求太快了，请稍后再试' : '') ||
    (statusCode >= 500 ? '服务暂时不可用，请稍后再试' : '') ||
    `请求失败（HTTP ${statusCode}）`
  return new ApiError(String(message), {
    code: payload.code || (statusCode === 429 ? 'rate_limited' : `http_${statusCode}`),
    statusCode,
    retryAfter: Number(payload.retry_after) || 0,
    data: payload,
    isAuthError: statusCode === 401 || statusCode === 403,
  })
}

function networkError(error) {
  return new ApiError('网络不可用或请求超时，请检查网络后重试', {
    name: 'NetworkError',
    code: 'network_error',
    isNetworkError: true,
    data: error,
  })
}

/* ---------------- uni.request Promise 化 ---------------- */

function uniRequest(options) {
  return new Promise((resolve, reject) => {
    if (typeof uni === 'undefined' || !uni.request) {
      reject(new ApiError('当前环境不支持网络请求', { code: 'unsupported' }))
      return
    }
    uni.request({
      ...options,
      success: resolve,
      fail: (error) => reject(networkError(error)),
    })
  })
}

function devicePayload() {
  return {
    device_id: getDeviceId(),
    app_version: config.version,
    offline_version: currentOfflineVersion() || '',
    platform: getPlatform(),
  }
}

function baseHeaders(extra = {}) {
  const headers = {
    'Content-Type': 'application/json',
    'X-Device-Id': getDeviceId(),
    'X-App-Version': config.version,
    'X-Offline-Version': currentOfflineVersion() || '',
    'X-Request-Id': `req_${Date.now()}_${uuid().replace(/-/g, '').slice(0, 8)}`,
    ...extra,
  }
  return headers
}

function buildUrl(path) {
  if (/^https?:\/\//i.test(String(path))) return String(path)
  return `${getApiBaseUrl()}${String(path).startsWith('/') ? '' : '/'}${path}`
}

/* ---------------- 设备 Token ---------------- */

let authPromise = null
let refreshPromise = null

function tokenValid(stored) {
  if (!stored || !stored.token) return false
  if (!stored.expiresAt) return true
  return stored.expiresAt - Date.now() > 60 * 1000
}

async function deviceRegister() {
  const response = await uniRequest({
    url: buildUrl('/api/v2/auth/device'),
    method: 'POST',
    timeout: config.requestTimeoutMs,
    header: {
      ...baseHeaders(),
      'X-App-Key': config.appKey,
    },
    data: devicePayload(),
  })
  const body = parseBody(response.data)
  if (response.statusCode !== 200 || !body || body.ok === false || !body.token) {
    throw apiErrorFromResponse(response.statusCode || 500, body)
  }
  saveStoredToken(body.token, body.expires_in)
  return body.token
}

/**
 * 确保有可用设备 Token。
 * @param {object} [options] { force: boolean }
 */
export async function ensureAuthToken(options = {}) {
  const stored = getStoredToken()
  if (!options.force && tokenValid(stored)) return stored.token
  if (!authPromise) {
    authPromise = (async () => {
      if (stored && stored.token) {
        try {
          return await refreshToken()
        } catch (e) {
          // 旧 Token 不可用，重新设备注册
        }
      }
      return deviceRegister()
    })().finally(() => {
      authPromise = null
    })
  }
  return authPromise
}

async function refreshToken() {
  if (refreshPromise) return refreshPromise
  refreshPromise = (async () => {
    const stored = getStoredToken()
    if (!stored || !stored.token) throw new ApiError('缺少设备 Token', { code: 'auth_required', statusCode: 401 })
    const response = await uniRequest({
      url: buildUrl('/api/v2/auth/refresh'),
      method: 'POST',
      timeout: config.requestTimeoutMs,
      header: { ...baseHeaders(), Authorization: `Bearer ${stored.token}` },
      data: devicePayload(),
    })
    const body = parseBody(response.data)
    if (response.statusCode !== 200 || !body || body.ok === false || !body.token) {
      throw apiErrorFromResponse(response.statusCode || 401, body)
    }
    saveStoredToken(body.token, body.expires_in)
    return body.token
  })().finally(() => {
    refreshPromise = null
  })
  return refreshPromise
}

export function hasValidToken() {
  return tokenValid(getStoredToken())
}

/* ---------------- 请求核心 ---------------- */

async function performRequest(path, options = {}) {
  const {
    method = 'GET',
    data,
    auth = true,
    timeout = config.requestTimeoutMs,
    headers = {},
    retries = config.requestRetries,
    responseType,
  } = options

  const url = buildUrl(path)
  let attempt = 0
  let authRetried = false

  // eslint-disable-next-line no-constant-condition
  while (true) {
    let token = ''
    if (auth) {
      try {
        token = await ensureAuthToken()
      } catch (error) {
        throw error
      }
    }
    const header = baseHeaders({
      ...headers,
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    })
    let response
    try {
      response = await uniRequest({ url, method, data, header, timeout, responseType })
    } catch (error) {
      if (attempt < retries) {
        attempt += 1
        await sleep(config.retryBaseDelayMs * attempt)
        continue
      }
      throw error
    }

    const statusCode = Number(response.statusCode) || 0
    if (statusCode === 401 && auth && !authRetried) {
      authRetried = true
      try {
        await refreshToken()
      } catch (error) {
        try {
          await deviceRegister()
        } catch (registerError) {
          clearStoredToken()
          throw new ApiError('登录状态已失效，请重新登录', {
            code: 'auth_required',
            statusCode: 401,
            isAuthError: true,
          })
        }
      }
      continue
    }

    if (responseType === 'arraybuffer') {
      if (statusCode >= 200 && statusCode < 300) return response
      const body = parseBody(response.data)
      const error = apiErrorFromResponse(statusCode, body)
      if (statusCode >= 500 && attempt < retries) {
        attempt += 1
        await sleep(config.retryBaseDelayMs * attempt)
        continue
      }
      throw error
    }

    const body = parseBody(response.data)
    if (statusCode >= 200 && statusCode < 300 && (!body || body.ok !== false)) return body

    const error = apiErrorFromResponse(statusCode, body)
    if (statusCode >= 500 && attempt < retries) {
      attempt += 1
      await sleep(config.retryBaseDelayMs * attempt)
      continue
    }
    throw error
  }
}

export async function request(path, options = {}) {
  return performRequest(path, options)
}

async function requestBinary(path, options = {}) {
  return performRequest(path, { ...options, responseType: 'arraybuffer' })
}

/* ---------------- 鉴权接口 ---------------- */

/** 旧系统账号密码登录（换取设备 Token） */
export async function loginWithPassword(username, password) {
  const user = String(username || '').trim()
  if (!user || !password) {
    throw new ApiError('请输入账号和密码', { code: 'bad_request', statusCode: 400 })
  }
  const body = await request('/api/v2/auth/login', {
    method: 'POST',
    auth: false,
    data: { username: user, password: String(password), device: devicePayload() },
  })
  if (!body || !body.token) throw new ApiError('登录失败：服务端未返回 Token', { code: 'auth_error' })
  saveStoredToken(body.token, body.expires_in)
  if (body.user) saveUserInfo(body.user)
  return body
}

export async function fetchCurrentUser() {
  const body = await request('/api/v2/auth/me')
  if (body && body.user) saveUserInfo(body.user)
  return body
}

export async function logout() {
  clearStoredToken()
  return { ok: true }
}

export function getCachedUser() {
  return getUserInfo()
}

/* ---------------- 搜索 ---------------- */

/**
 * 远端搜索（只在本地未命中时调用）
 * @param {string} query
 * @param {object} [options] { limit, useGet }
 */
export async function searchRemote(query, options = {}) {
  const limit = Math.max(1, Math.min(50, Number(options.limit) || config.searchLimit))
  const payload = { q: String(query || '').trim(), limit, device: devicePayload() }
  if (options.useGet) {
    return request(`/api/v2/search?q=${encodeURIComponent(payload.q)}&limit=${limit}`)
  }
  return request('/api/v2/search', { method: 'POST', data: payload })
}

/* ---------------- 离线库接口 ---------------- */

export async function fetchOfflineLatest(currentVersion = '') {
  const suffix = currentVersion ? `?current_version=${encodeURIComponent(currentVersion)}` : ''
  return request(`/api/v2/offline/latest${suffix}`)
}

export async function fetchOfflineManifest(version) {
  return request(`/api/v2/offline/manifest/${encodeURIComponent(String(version))}`)
}

function toUint8Array(data) {
  if (!data) return new Uint8Array(0)
  if (data instanceof Uint8Array) return data
  if (typeof ArrayBuffer !== 'undefined' && data instanceof ArrayBuffer) return new Uint8Array(data)
  if (Array.isArray(data)) return new Uint8Array(data)
  if (data && data.buffer instanceof ArrayBuffer) return new Uint8Array(data.buffer)
  return new Uint8Array(0)
}

/**
 * 下载单个分块（gzip 二进制），内部做「分块失败重试 + MD5 校验重试」。
 * 断点续传：sync.js 会把已校验分块缓存到本地文件/内存，重试时跳过。
 */
export async function downloadChunk(version, seq, options = {}) {
  const expectedMd5 = String(options.expectedMd5 || '').trim().toLowerCase()
  const retries = Math.max(0, Number(options.retries == null ? config.chunkRetries : options.retries))
  const url = `/api/v2/offline/chunk/${encodeURIComponent(String(version))}/${Number(seq)}`
  let lastError = null
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    try {
      const response = await requestBinary(url, {
        method: 'GET',
        timeout: config.chunkTimeoutMs,
        retries: 0,
        headers: { Accept: 'application/octet-stream' },
      })
      const bytes = toUint8Array(response.data)
      if (!bytes.length) throw new ApiError('分块内容为空', { code: 'chunk_empty' })
      if (expectedMd5 && md5Hex(bytes) !== expectedMd5) {
        throw new ApiError('分块 MD5 校验失败（内容损坏，将重试）', { code: 'chunk_md5_mismatch' })
      }
      return bytes
    } catch (error) {
      lastError = error
      if (attempt < retries) {
        await sleep(config.retryBaseDelayMs * (attempt + 1))
        if (typeof options.onRetry === 'function') {
          options.onRetry({ seq, attempt: attempt + 1, error })
        }
      }
    }
  }
  throw lastError || new ApiError('分块下载失败', { code: 'chunk_failed' })
}

/** 上报客户端离线库版本（心跳/版本分布） */
export async function reportOfflineVersion(extra = {}) {
  return request('/api/v2/offline/report', {
    method: 'POST',
    data: {
      ...devicePayload(),
      ...extra,
      offline_version: extra.offline_version || currentOfflineVersion() || '',
    },
  })
}

/* ---------------- 埋点 ---------------- */

export async function sendTelemetry(events) {
  return request('/api/v2/telemetry', {
    method: 'POST',
    data: { events: Array.isArray(events) ? events : [] },
  })
}

export default {
  ApiError,
  getApiBaseUrl,
  setApiBaseUrl,
  ensureAuthToken,
  hasValidToken,
  loginWithPassword,
  fetchCurrentUser,
  logout,
  getCachedUser,
  searchRemote,
  fetchOfflineLatest,
  fetchOfflineManifest,
  downloadChunk,
  reportOfflineVersion,
  sendTelemetry,
  request,
}
