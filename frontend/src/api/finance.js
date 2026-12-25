import http from './http'

export const listReceivables = (params) => http.get('/receivables', { params })
export const getReceivable = (id) => http.get(`/receivables/${id}`)
export const listReceipts = (id) => http.get(`/receivables/${id}/receipts`)
export const createReceipt = (id, data) => http.post(`/receivables/${id}/receipts`, data)
