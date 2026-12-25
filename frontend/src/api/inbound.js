import http from './http'

export const listInbounds = (params) => http.get('/inbounds', { params })
export const getInbound = (id) => http.get(`/inbounds/${id}`)
export const createInbound = (data) => http.post('/inbounds', data)
export const confirmInbound = (id) => http.post(`/inbounds/${id}/confirm`)
