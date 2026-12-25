import axios from 'axios'
import { ElMessage } from 'element-plus'

/**
 * 全局唯一的 HTTP 客户端。
 *
 * 后端的响应永远是 `{code, message, data, trace_id}`，所以这里统一做两件事：
 * 1. 成功时直接把 `data` 剥出来，页面里不用再写 `res.data.data`；
 * 2. 失败时统一弹中文提示：业务码在响应体里，HTTP 状态码只用来判断"是否要重新登录"。
 *
 * 这样每个页面只关心自己的数据，不会出现"这个页面忘了弹错误、那个页面弹两遍"。
 */
const http = axios.create({
  baseURL: '/api/v1',
  timeout: 20000,
})

http.interceptors.request.use((config) => {
  const token = localStorage.getItem('med_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

let redirecting = false
function toLogin() {
  if (redirecting) return
  redirecting = true
  localStorage.removeItem('med_token')
  localStorage.removeItem('med_user')
  const back = encodeURIComponent(window.location.pathname + window.location.search)
  window.location.href = `/login?redirect=${back}`
}

http.interceptors.response.use(
  (response) => {
    const body = response.data
    // 200 但业务码非 0 也视为失败（后端大部分业务失败走 4xx，这里兜底）
    if (body && typeof body.code === 'number' && body.code !== 0) {
      ElMessage.error(body.message || '请求失败')
      return Promise.reject(new Error(body.message || '请求失败'))
    }
    return body ? body.data : null
  },
  (error) => {
    const body = error.response?.data
    const code = body?.code
    if (code === 1002 || error.response?.status === 401) {
      ElMessage.error('登录已过期，请重新登录')
      toLogin()
    } else {
      ElMessage.error(body?.message || error.message || '网络异常，请稍后重试')
    }
    return Promise.reject(error)
  },
)

export default http
