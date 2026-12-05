import { get, post } from './client'

export const cacheApi = {
  stats: (options = {}) => get('/cache/stats', null, options),
  keys: (params = {}, options = {}) => get('/cache/keys', params, options),
  /** body: {query?, brand?, model?, all?: boolean} */
  refresh: (payload = {}, options = {}) => post('/cache/refresh', payload, options),
}
