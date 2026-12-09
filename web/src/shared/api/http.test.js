import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import http, { httpNoTimeout } from './http'

beforeEach(() => {
  vi.stubGlobal('document', { cookie: '' })
  vi.stubGlobal('window', { dispatchEvent: vi.fn() })
  vi.stubGlobal('CustomEvent', class { constructor(type) { this.type = type } })
})
afterEach(() => vi.unstubAllGlobals())
const reject = status => async config => { throw { config, response: { status, data: { detail: 'test rejection' } } } }

describe.each([http, httpNoTimeout])('session failure handling', client => {
  it('redirects an expired business session but preserves authenticated 403 refusals', async () => {
    await client.post('/projects/', {}, { adapter: reject(403) }).catch(() => {})
    expect(window.dispatchEvent).not.toHaveBeenCalled()
    await client.post('/projects/', {}, { adapter: reject(401) }).catch(() => {})
    expect(window.dispatchEvent.mock.calls[0][0].type).toBe('app:unauthorized')
  })
  it('does not redirect public-page session probes', async () => {
    await client.get('/auth/me/', { skipAuthRedirect: true, adapter: reject(401) }).catch(() => {})
    expect(window.dispatchEvent).not.toHaveBeenCalled()
  })
})
