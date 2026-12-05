/** 统一 API 错误对象（HTTP 错误 / 网络错误 / mock 错误） */
export class ApiError extends Error {
  constructor(message, options = {}) {
    super(message || '请求失败')
    this.name = 'ApiError'
    this.status = options.status || 0
    this.code = options.code || 'request_failed'
    this.requestId = options.requestId || ''
    this.data = options.data || null
    this.isNetwork = options.isNetwork === true
    this.isTimeout = options.isTimeout === true
    this.mock = options.mock === true
  }
}

export function toApiError(err, fallbackMessage = '请求失败') {
  if (err instanceof ApiError) return err
  if (err && err.name === 'AbortError') {
    return new ApiError('请求超时，请稍后重试', {
      code: 'timeout',
      isNetwork: true,
      isTimeout: true,
    })
  }
  if (err instanceof TypeError) {
    return new ApiError('无法连接后端服务', {
      code: 'network_error',
      isNetwork: true,
    })
  }
  return new ApiError((err && err.message) || fallbackMessage, { code: 'internal_error' })
}
