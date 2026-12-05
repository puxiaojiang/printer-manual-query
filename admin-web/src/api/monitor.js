import { get, requestBlob } from './client'

export const monitorApi = {
  /** KPI、来源分布、TOP20、异常、耗时、客户端、告警 */
  overview: (params = {}, options = {}) => get('/monitor/overview', params, options),
  slowQueries: (params = {}, options = {}) => get('/monitor/slow-queries', params, options),
  alerts: (options = {}) => get('/monitor/alerts', null, options),
  /** 导出 CSV（UTF-8 BOM），返回 Blob */
  exportCsv: (params = {}, options = {}) => requestBlob('/monitor/export.csv', params, options),
}
