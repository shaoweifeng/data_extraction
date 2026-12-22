import { afterEach, describe, expect, it, vi } from 'vitest'
import { createSSRApp, reactive } from 'vue'
import { renderToString } from '@vue/server-renderer'
const { route, system } = vi.hoisted(() => ({ route: { path: '/projects', meta: {} }, system: { mode: 'normal', announcement_enabled: true, announcement_message: '新版本上线', announcement_level: 'info' } }))
vi.mock('vue-router', () => ({ useRoute: () => route }))
vi.mock('@/features/operations/store', () => ({ useOperationsStore: () => ({ system }) }))
import SystemStatusBanner from './SystemStatusBanner.vue'
const render = () => renderToString(createSSRApp(SystemStatusBanner))
afterEach(() => { route.meta = {}; system.mode = 'normal'; system.announcement_enabled = true; vi.unstubAllGlobals() })
describe('platform announcement coverage and measured height', () => {
  it.each(['/projects', '/billing', '/profile', '/workspace/1', '/legal/terms'])('shows the announcement on %s', async path => {
    route.path = path
    expect(await render()).toContain('新版本上线')
  })
  it.each(['/', '/login', '/login/', '/verify-email', '/forgot-password', '/reset-password', '/verify-email-change', '/operations', '/admin', '/admin/core/'])('hides the announcement on %s', async path => {
    route.path = path
    expect(await render()).not.toContain('新版本上线')
  })
  it('honors administrator route metadata and the announcement switch', async () => {
    route.path = '/future-admin'
    route.meta = { requiresAdmin: true }
    expect(await render()).not.toContain('新版本上线')
    route.path = '/projects'
    route.meta = {}
    system.announcement_enabled = false
    expect(await render()).not.toContain('新版本上线')
  })
  it('keeps maintenance warnings available even on the login page', async () => {
    route.path = '/login'
    system.mode = 'draining'
    expect(await render()).toContain('平台即将维护')
    expect(await render()).not.toContain('新版本上线')
  })
  it('reports the real combined banner height, including wrapped messages and no banner', async () => {
    let bindings
    const setProperty = vi.fn()
    vi.stubGlobal('document', { documentElement: { style: { setProperty } } })
    const component = { ...SystemStatusBanner, setup(props, context) { bindings = SystemStatusBanner.setup(props, context); return bindings } }
    await renderToString(createSSRApp(component))
    const box = reactive({ height: 76.5 })
    bindings.bannerStack.value = { getBoundingClientRect: () => box }
    bindings.syncHeight()
    expect(setProperty).toHaveBeenLastCalledWith('--system-banner-height', '77px')
    box.height = 114
    bindings.syncHeight()
    expect(setProperty).toHaveBeenLastCalledWith('--system-banner-height', '114px')
    box.height = 0
    bindings.syncHeight()
    expect(setProperty).toHaveBeenLastCalledWith('--system-banner-height', '0px')
  })
})
