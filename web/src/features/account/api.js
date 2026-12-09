/**
 * features/account/api.js
 * 认证相关 API（登录接口不走 axios，避免 401 拦截器干扰）
 */
import http from '@/shared/api/http'

/** 获取当前登录用户，未登录返回 null */
export async function fetchCurrentUser() {
  try {
    // Anonymous visits to public pages probe this endpoint too. Only protected
    // business requests should trigger the global expired-session redirect.
    const res = await http.get('/auth/me/', { skipAuthRedirect: true })
    return res.data
  } catch {
    return null
  }
}

/** 登录，成功返回 { user }，失败抛出 Error */
export async function login(form) {
  // 登录直接用 fetch，避免 axios 拦截器对 401 的干扰
  function getCsrf() {
    return document.cookie.split('; ').find((r) => r.startsWith('csrftoken='))?.split('=')[1]
  }
  const res = await fetch('/api/auth/login/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrf() || '' },
    credentials: 'include',
    body: JSON.stringify(form),
  })
  const data = await res.json()
  if (!res.ok) throw new Error(data.error || '登录失败')
  return data
}

/** 注册 */
export async function register(form) {
  const res = await http.post('/auth/register/', form)
  return res.data
}

export async function fetchCurrentLegalDocuments() {
  const res = await http.get('/auth/legal/current/')
  return res.data.documents
}

export async function fetchLegalDocument(type) {
  const res = await http.get(`/auth/legal/${type}/`)
  return res.data
}

/** 验证邮箱激活 Token */
export async function verifyEmail(token) {
  const res = await http.post('/auth/email/verify/', { token })
  return res.data
}

/** 重新发送验证邮件；响应不会暴露邮箱是否存在 */
export async function resendVerificationEmail(email) {
  const res = await http.post('/auth/email/resend/', { email })
  return res.data
}

/** 申请密码重置；响应不暴露邮箱是否存在 */
export async function forgotPassword(email) {
  const res = await http.post('/auth/password/forgot/', { email })
  return res.data
}

/** 使用单次 Token 重置密码 */
export async function resetPassword(form) {
  const res = await http.post('/auth/password/reset/', form)
  return res.data
}

/** 登录状态下修改密码 */
export async function changePassword(form) {
  const res = await http.post('/auth/password/change/', form)
  return res.data
}

/** 申请绑定或修改可信邮箱 */
export async function requestEmailChange(form) {
  const res = await http.post('/auth/email/change/request/', form)
  return res.data
}

/** 验证并确认可信邮箱变更 */
export async function confirmEmailChange(token) {
  const res = await http.post('/auth/email/change/confirm/', { token })
  return res.data
}

/** 登出 */
export async function logout() {
  await http.post('/auth/logout/')
}
