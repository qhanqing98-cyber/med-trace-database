import http from './http'

export const login = (data) => http.post('/auth/login', data)
export const fetchMe = () => http.get('/auth/me')
