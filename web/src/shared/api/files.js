import http from './http'
import { downloadBlob } from '@/shared/composables/useDownload'

/** Fetch via the current session so a login/permission error never saves an HTML file. */
export async function downloadPrivateFile(url, filename) {
  if (!/^\/api\/files\/\d+\/(preview|download)\/$/.test(url || '')) {
    throw new Error('文件链接已失效，请刷新后重新生成。')
  }
  try {
    const response = await http.get(url.slice('/api'.length), { responseType: 'blob', timeout: 60000 })
    const type = response.headers?.['content-type'] || response.data?.type || ''
    if (/^(text\/html|application\/json)\b/i.test(type)) {
      throw new Error('服务端未返回有效文件，请重新登录或刷新后重试。')
    }
    downloadBlob(response.data, filename)
  } catch (error) {
    const body = error.response?.data
    if (body instanceof Blob) {
      try {
        const payload = JSON.parse(await body.text())
        const message = typeof payload.error === 'string' ? payload.error : payload.detail
        if (message) error.message = message
      } catch { /* keep the HTTP error when the response is not JSON */ }
    }
    throw error
  }
}
