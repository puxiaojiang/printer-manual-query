import { del, get, post, put, requestBlob, upload } from './client'

export const faultCardsApi = {
  list: (params = {}, options = {}) => get('/fault-cards', params, options),
  create: (payload, options = {}) => post('/fault-cards', payload, options),
  update: (id, payload, options = {}) =>
    put(`/fault-cards/${encodeURIComponent(id)}`, payload, options),
  remove: (id, options = {}) => del(`/fault-cards/${encodeURIComponent(id)}`, options),
  publish: (id, options = {}) => post(`/fault-cards/${encodeURIComponent(id)}/publish`, {}, options),
  /** multipart 上传 CSV/JSONL，返回 {job_id,accepted,rejected,errors[]} */
  importFile: (file, options = {}) => {
    const form = new FormData()
    form.append('file', file)
    return upload('/fault-cards/import', form, options)
  },
  exportCsv: (params = {}, options = {}) => requestBlob('/fault-cards/export.csv', params, options),
}
