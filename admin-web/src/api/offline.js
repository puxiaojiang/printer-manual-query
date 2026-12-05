import { get, post } from './client'

export const offlineApi = {
  versions: (options = {}) => get('/offline/versions', null, options),
  build: (payload = {}, options = {}) => post('/offline/versions/build', payload, options),
  publish: (id, options = {}) =>
    post(`/offline/versions/${encodeURIComponent(id)}/publish`, {}, options),
  archive: (id, options = {}) =>
    post(`/offline/versions/${encodeURIComponent(id)}/archive`, {}, options),
  manifest: (id, options = {}) =>
    get(`/offline/versions/${encodeURIComponent(id)}/manifest`, null, options),
  clients: (params = {}, options = {}) => get('/offline/clients', params, options),
  stats: (options = {}) => get('/offline/stats', null, options),
}
