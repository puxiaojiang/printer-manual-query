import { get, post, put } from './client'

export const aiReviewApi = {
  list: (params = {}, options = {}) => get('/ai-records', params, options),
  stats: (options = {}) => get('/ai-records/stats', null, options),
  detail: (id, options = {}) => get(`/ai-records/${encodeURIComponent(id)}`, null, options),
  update: (id, payload, options = {}) =>
    put(`/ai-records/${encodeURIComponent(id)}`, payload, options),
  approve: (id, reviewNote = '', options = {}) =>
    post(`/ai-records/${encodeURIComponent(id)}/approve`, { review_note: reviewNote }, options),
  reject: (id, reason, options = {}) =>
    post(`/ai-records/${encodeURIComponent(id)}/reject`, { reason }, options),
  batchApprove: (ids, reviewNote = '', options = {}) =>
    post('/ai-records/batch-approve', { ids, review_note: reviewNote }, options),
}
