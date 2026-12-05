import { get, post } from './client'

export const authApi = {
  login: (username, password, options = {}) =>
    post('/auth/login', { username, password }, { silent: true, skipAuthRedirect: true, ...options }),
  logout: (options = {}) => post('/auth/logout', undefined, { silent: true, ...options }),
  me: (options = {}) => get('/auth/me', null, { silent: true, skipAuthRedirect: true, ...options }),
}

export const systemApi = {
  health: (options = {}) => get('/health', null, { silent: true, noFallback: true, ...options }),
}
