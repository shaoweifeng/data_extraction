import http from '@/shared/api/http'

const root = '/research'
export const getResearch = (path, params = {}) => http.get(`${root}/${path}`, { params }).then(r => r.data)
export const postResearch = (path, data) => http.post(`${root}/${path}`, data, { timeout: ['strategies/preview/', 'strategies/verify-mesh/'].includes(path) ? 120000 : 60000 }).then(r => r.data)
export const putEffect = (id, data) => http.put(`${root}/effects/${id}/`, data, { timeout: 60000 }).then(r => r.data)
export const uploadFulltext = (projectId, file) => {
  const data = new FormData()
  data.append('project_id', projectId)
  data.append('files', file)
  return http.post('/fulltext/assets/upload/', data, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 60000 })
}
export async function downloadResearch(path, filename) {
  const response = await http.get(`${root}/${path}`, { responseType: 'blob' })
  const url = URL.createObjectURL(response.data)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const importExtractionCsv = (projectId, file) => {
  const data = new FormData()
  data.append('project_id', projectId)
  data.append('file', file)
  return http.post(`${root}/effects/csv/`, data, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 60000 }).then(r => r.data)
}
