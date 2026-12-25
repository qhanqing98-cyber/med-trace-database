import http from './http'

export const listOrders = (params) => http.get('/purchase-orders', { params })
export const getOrder = (id) => http.get(`/purchase-orders/${id}`)
export const createOrder = (data) => http.post('/purchase-orders', data)
export const submitOrder = (id) => http.post(`/purchase-orders/${id}/submit`)
export const cancelOrder = (id) => http.post(`/purchase-orders/${id}/cancel`)

export const listArrivals = (params) => http.get('/arrivals', { params })
export const createArrival = (data) => http.post('/arrivals', data)
