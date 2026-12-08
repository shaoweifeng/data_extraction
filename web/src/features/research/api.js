import http from '@/shared/api/http'

const root = '/research'
export const getResearch = (path, params = {}) => http.get(`${root}/${path}`, { params }).then(r => r.data)
export const postResearch = (path, data) => http.post(`${root}/${path}`, data, { timeout: ['strategies/preview/', 'strategies/verify-mesh/'].includes(path) ? 120000 : 60000 }).then(r => r.data)
export async function downloadResearch(path, filename) {
  const response = await http.get(`${root}/${path}`, { responseType: 'blob' })
  const url = URL.createObjectURL(response.data)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

