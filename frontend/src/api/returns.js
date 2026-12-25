import http from './http'

export const listReturns = (params) => http.get('/returns', { params })
export const getReturn = (id) => http.get(`/returns/${id}`)
export const createReturn = (data) => http.post('/returns', data)
/** 质检裁决：PASS 回可售（需剩余效期达标），FAIL 进隔离区冻结 */
export const inspectReturn = (id, data) => http.post(`/returns/${id}/inspect`, data)
