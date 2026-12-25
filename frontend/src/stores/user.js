import { defineStore } from 'pinia'
import { ref } from 'vue'
import { fetchMe, login as loginApi } from '../api/auth'

/**
 * 用户会话。
 *
 * token 放 localStorage（刷新页面不丢），用户信息也缓存一份用于首屏渲染菜单；
 * 但"是否有某个权限"永远以后端为准——前端隐藏菜单只是体验，后端每个写接口
 * 都按角色再校验一次，不能靠前端挡。
 */
export const useUserStore = defineStore('user', () => {
  const token = ref(localStorage.getItem('med_token') || '')
  const user = ref(JSON.parse(localStorage.getItem('med_user') || 'null'))

  const role = () => user.value?.role_code || ''

  async function login(payload) {
    const data = await loginApi(payload)
    token.value = data.access_token
    user.value = data.user
    localStorage.setItem('med_token', data.access_token)
    localStorage.setItem('med_user', JSON.stringify(data.user))
    return data.user
  }

  async function loadMe() {
    const me = await fetchMe()
    user.value = me
    localStorage.setItem('med_user', JSON.stringify(me))
    return me
  }

  function logout() {
    token.value = ''
    user.value = null
    localStorage.removeItem('med_token')
    localStorage.removeItem('med_user')
  }

  function hasRole(roles) {
    if (!roles || roles.length === 0) return true
    return roles.includes(role())
  }

  return { token, user, login, loadMe, logout, hasRole }
})
