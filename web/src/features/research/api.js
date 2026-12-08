import http from '@/shared/api/http'
import { downloadBlob } from '@/shared/composables/useDownload'

const root = '/research'
export const getResearch = (path, params = {}) => http.get(`${root}/${path}`, { params }).then(r => r.data)
export const postResearch = (path, data, options = {}) => http.post(`${root}/${path}`, data, {
  timeout: 75000, ...options,
}).then(r => {
  if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent('app:tasks-changed', { detail: { projectId: data?.project_id } }))
  return r.data
})
export const loadSearchModels = () => http.get('/ai-models/').then(r => r.data)
export const loadSearchBalance = () => http.get('/billing/balance/').then(r => r.data)

export async function researchError(error) {
  if (error.response?.data instanceof Blob) {
    try { return JSON.parse(await error.response.data.text()).error || '下载失败，请重试。' } catch { return '下载失败，请重试。' }
  }
  if (['ECONNABORTED', 'ETIMEDOUT'].includes(error.code)) return '请求超时，请刷新状态后再操作。'
  if (error.message === 'Network Error') return '网络连接中断，请检查连接后刷新状态。'
  return error.response?.data?.error || error.message || '操作失败，请重试。'
}
export async function downloadResearch(path, filename) {
  try {
    const response = await http.get(`${root}/${path}`, { responseType: 'blob', timeout: 120000 })
    downloadBlob(response.data, filename)
  } catch (error) {
    throw new Error(await researchError(error))
  }
}
