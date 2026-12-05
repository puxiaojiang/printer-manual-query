import { ElMessage } from 'element-plus'
import { useAppStore } from '@/stores/app'
import { ApiError, toApiError } from './errors'
import { mockRequest } from './mock'

const ENV = import.meta.env
const API_BASE = String(ENV.VITE_API_BASE || '/api/v1/admin').replace(/\/+$/, '')
const FORCE_MOCK = String(ENV.VITE_USE_MOCK || '').toLowerCase() === 'true'
const MOCK_FALLBACK = String(ENV.VITE_MOCK_FALLBACK ?? 'true').toLowerCase() !== 'false'
const REQUEST_TIMEOUT_MS = Number(ENV.VITE_REQUEST_TIMEOUT || 20000)

let authFailureHandler = null
let mockWarned = false

function appStore() {
  try {
    return useAppStore()
  } catch (err) {
    return null
  }
}

export function setAuthFailureHandler(handler) {
  authFailureHandler = handler
}

export function isMockMode() {
  const store = appStore()
  return FORCE_MOCK || Boolean(store && store.mockEnabled)
}

export function apiBase() {
  return API_BASE
}

function requestId() {
  try {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) {
      return `adm_${crypto.randomUUID()}`
    }
  } catch (err) {
    /* ignore */
  }
  return `adm_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`
}

function buildUrl(path, params) {
  const base = /^https?:\/\//i.test(path) ? path : `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`
  if (!params) return base
  const query = new URLSearchParams()
  Object.keys(params).forEach((key) => {
    const value = params[key]
    if (value === undefined || value === null || value === '') return
    if (Array.isArray(value)) {
      value.forEach((item) => {
        if (item !== undefined && item !== null && item !== '') query.append(key, item)
      })
    } else if (value instanceof Date) {
      query.append(key, value.toISOString())
    } else {
      query.append(key, String(value))
    }
  })
  const text = query.toString()
  if (!text) return base
  return `${base}${base.includes('?') ? '&' : '?'}${text}`
}

function normalizeOptions(options = {}) {
  return {
    method: options.method || 'GET',
    params: options.params || null,
    body: options.body,
    responseType: options.responseType || 'json',
    silent: options.silent === true,
    skipAuthRedirect: options.skipAuthRedirect === true,
    noFallback: options.noFallback === true,
    headers: options.headers || {},
    timeout: options.timeout || REQUEST_TIMEOUT_MS,
  }
}

function activateMock(reason) {
  const store = appStore()
  if (store) store.enableMock(reason)
}

function handleApiError(err, options) {
  const error = toApiError(err)
  if (error.status === 401) {
    if (!options.skipAuthRedirect) {
      const store = appStore()
      if (store) store.clearUser()
      if (authFailureHandler) {
        authFailureHandler(error)
      }
      if (!options.silent) {
        ElMessage.error(error.message || '登录已失效，请重新登录')
      }
    }
    return error
  }
  if (!options.silent) {
    ElMessage.error(error.message || '请求失败，请稍后重试')
  }
  return error
}
async function realCall(path, options) {
  const url = buildUrl(path, options.params)
  const rid = requestId()
  const headers = { 'X-Request-Id': rid, Accept: 'application/json', ...options.headers }
  const init = {
    method: options.method,
    credentials: 'include',
    headers,
    signal: undefined,
  }

  if (options.body instanceof FormData) {
    init.body = options.body
    delete headers['Content-Type']
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(options.body)
  }

  let timedOut = false
  let timer = null
  if (typeof AbortController !== 'undefined') {
    const controller = new AbortController()
    init.signal = controller.signal
    timer = setTimeout(() => {
      timedOut = true
      controller.abort()
    }, options.timeout)
  }

  let response
  try {
    response = await fetch(url, init)
  } catch (err) {
    if (timedOut) {
      throw new ApiError('请求超时，请检查后端服务', {
        code: 'timeout',
        isNetwork: true,
        isTimeout: true,
        requestId: rid,
      })
    }
    throw new ApiError('无法连接后端服务', {
      code: 'network_error',
      isNetwork: true,
      requestId: rid,
    })
  } finally {
    if (timer) clearTimeout(timer)
  }

  if (!response.ok) {
    let data = null
    try {
      data = await response.json()
    } catch (err) {
      try {
        const text = await response.text()
        data = text ? { error: text } : null
      } catch (err2) {
        data = null
      }
    }
    const hasStructuredError = Boolean(
      data && (data.error || data.detail || data.message || data.code),
    )
    // 5xx 且不是后端返回的结构化错误（多为 Vite/Nginx 代理到未启动后端时的空响应），
    // 视为后端不可达，允许自动降级为演示数据。
    const upstreamUnreachable = response.status >= 500 && !hasStructuredError
    const message =
      (data && (data.error || data.detail || data.message)) ||
      `请求失败（HTTP ${response.status}）`
    const requestIdValue = (data && data.request_id) || rid
    throw new ApiError(upstreamUnreachable ? '无法连接后端服务' : message, {
      status: response.status,
      code: (data && data.code) || 'http_error',
      requestId: requestIdValue,
      data,
      isNetwork: upstreamUnreachable,
    })
  }

  if (options.responseType === 'blob') {
    return await response.blob()
  }

  const text = await response.text()
  let data = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch (err) {
      return text
    }
  }
  if (data && data.ok === false && (data.error || data.message)) {
    throw new ApiError(data.error || data.message, {
      status: response.status,
      code: data.code || 'business_error',
      requestId: data.request_id || rid,
      data,
    })
  }
  return data
}

async function mockCall(path, options) {
  try {
    return await mockRequest({
      method: options.method,
      path,
      params: options.params,
      body: options.body,
      responseType: options.responseType,
    })
  } catch (err) {
    const error = handleApiError(err, options)
    throw error
  }
}

async function dispatch(path, rawOptions) {
  const options = normalizeOptions(rawOptions)
  if (isMockMode()) {
    return mockCall(path, options)
  }
  try {
    return await realCall(path, options)
  } catch (err) {
    const error = toApiError(err)
    const canFallback = MOCK_FALLBACK && error.isNetwork && !options.noFallback
    if (canFallback) {
      activateMock(
        error.isTimeout
          ? '后端请求超时，已自动切换演示数据'
          : '后端未启动（无法连接），已自动切换演示数据',
      )
      if (!mockWarned) {
        mockWarned = true
        ElMessage.warning({
          message: error.isTimeout
            ? '后端请求超时，已切换为演示数据（页面数据仅供预览）'
            : '无法连接后端服务，已自动切换为演示数据（页面数据仅供预览）',
          duration: 5000,
          showClose: true,
        })
      }
      return mockCall(path, options)
    }
    throw handleApiError(error, options)
  }
}

export function request(path, options = {}) {
  return dispatch(path, options)
}

export function get(path, params = null, options = {}) {
  return dispatch(path, { ...options, method: 'GET', params })
}

export function post(path, body = undefined, options = {}) {
  return dispatch(path, { ...options, method: 'POST', body })
}

export function put(path, body = undefined, options = {}) {
  return dispatch(path, { ...options, method: 'PUT', body })
}

export function del(path, options = {}) {
  return dispatch(path, { ...options, method: 'DELETE' })
}

export function upload(path, formData, options = {}) {
  return dispatch(path, { ...options, method: 'POST', body: formData })
}

/** 以 Blob 形式下载（CSV 导出等） */
export function requestBlob(path, params = null, options = {}) {
  return dispatch(path, { ...options, method: 'GET', params, responseType: 'blob' })
}
