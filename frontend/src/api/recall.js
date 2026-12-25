import http from './http'

export const listRecalls = (params) => http.get('/recalls', { params })
export const getRecall = (id) => http.get(`/recalls/${id}`)
/** 发起召回：按批次冻结全部可售量，并把批次置为 RECALLED */
export const createRecall = (data) => http.post('/recalls', data)
/** 通知客户：服务端按"该批次已确认出库量"生成通知单 */
export const notifyRecall = (id) => http.post(`/recalls/${id}/notify`)
export const registerReturn = (id, data) => http.post(`/recalls/${id}/returns`, data)
export const disposeNotice = (id, data) => http.post(`/recalls/${id}/dispose`, data)
export const closeRecall = (id) => http.post(`/recalls/${id}/close`)
export const cancelRecall = (id) => http.post(`/recalls/${id}/cancel`)
