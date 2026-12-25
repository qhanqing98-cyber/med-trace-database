import http from './http'

export const listOrders = (params) => http.get('/sales-orders', { params })
export const getOrder = (id) => http.get(`/sales-orders/${id}`)
export const createOrder = (data) => http.post('/sales-orders', data)
export const submitOrder = (id) => http.post(`/sales-orders/${id}/submit`)
export const cancelOrder = (id) => http.post(`/sales-orders/${id}/cancel`)
/** FEFO 候选：下单前先看"这个药品还有哪些批次能卖、能卖多少" */
export const candidates = (drugId) =>
  http.get('/sales-orders/candidates', { params: { drug_id: drugId, page_size: 50 } })
export const deliver = (id, data) => http.post(`/sales-orders/${id}/deliver`, data)

export const listDeliveries = (params) => http.get('/deliveries', { params })
export const getDelivery = (id) => http.get(`/deliveries/${id}`)
export const createDelivery = (data) => http.post('/deliveries', data)
export const confirmDelivery = (id) => http.post(`/deliveries/${id}/confirm`)
