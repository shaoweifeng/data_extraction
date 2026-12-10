import { beforeEach, describe, expect, it, vi } from 'vitest'
const mocks = vi.hoisted(() => ({ get: vi.fn(), download: vi.fn() }))
vi.mock('./http', () => ({ default: { get: mocks.get } }))
vi.mock('@/shared/composables/useDownload', () => ({ downloadBlob: mocks.download }))
import { downloadPrivateFile } from './files'

beforeEach(() => vi.clearAllMocks())
describe('private file downloads', () => {
  it('fetches an authenticated API blob before triggering a browser download', async () => {
    const blob = new Blob(['image'], { type: 'image/png' })
    mocks.get.mockResolvedValue({ data: blob })
    await downloadPrivateFile('/api/files/42/preview/', 'chart.png')
    expect(mocks.get).toHaveBeenCalledWith('/files/42/preview/', { responseType: 'blob', timeout: 60000 })
    expect(mocks.download).toHaveBeenCalledWith(blob, 'chart.png')
  })
  it('never downloads a login or permission error as a file', async () => {
    const error = { response: { status: 403, data: new Blob([JSON.stringify({ detail: '无权下载该文件' })]) } }
    mocks.get.mockRejectedValue(error)
    await expect(downloadPrivateFile('/api/files/42/download/', 'chart.png')).rejects.toMatchObject({ message: '无权下载该文件' })
    expect(mocks.download).not.toHaveBeenCalled()
  })
  it('does not save an HTML login page returned with an incorrect 200 status', async () => {
    mocks.get.mockResolvedValue({ data: new Blob(['<html>login</html>'], { type: 'text/html' }) })
    await expect(downloadPrivateFile('/api/files/42/preview/', 'chart.png')).rejects.toThrow('服务端未返回有效文件')
    expect(mocks.download).not.toHaveBeenCalled()
  })
  it('rejects arbitrary external, legacy and active-content URLs', async () => {
    for (const value of ['https://evil.test/file', '//evil.test/file', '/media/old.png',
      'data:text/html,<script>', '/api/files/../secret/download/']) {
      await expect(downloadPrivateFile(value, 'chart.png')).rejects.toThrow('文件链接已失效')
    }
    expect(mocks.get).not.toHaveBeenCalled()
  })
})
