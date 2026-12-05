import { get, put } from './client'

export const settingsApi = {
  get: (options = {}) => get('/settings', null, options),
  update: (payload, options = {}) => put('/settings', payload, options),
}
