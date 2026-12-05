import { get, post } from './client'

/** 旧后台兼容代理（依赖后端配置 LEGACY_ADMIN_USERNAME / LEGACY_ADMIN_PASSWORD） */
export const legacyApi = {
  dashboard: (options = {}) => get('/legacy/dashboard', null, { silent: true, ...options }),
  users: (params = {}, options = {}) => get('/legacy/users', params, options),
  userStatus: (payload, options = {}) => post('/legacy/user/status', payload, options),
  announcements: (options = {}) => get('/legacy/announcements', null, options),
  activity: (params = {}, options = {}) => get('/legacy/activity', params, options),
  manualRequests: (options = {}) => get('/legacy/manual-requests', null, options),
}
