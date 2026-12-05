import { get, requestBlob } from './client'

export const logsApi = {
  list: (params = {}, options = {}) => get('/monitor/logs', params, options),
  exportCsv: (params = {}, options = {}) => requestBlob('/monitor/export.csv', params, options),
}
