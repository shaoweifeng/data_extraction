import { afterEach, describe, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import ServiceContact from './ServiceContact.vue'
const contact = { enabled: true, display_name: 'MetaFlow 服务助手', wechat_id: 'service-wechat', contact_email: 'service@example.com', service_hours: '09:00–18:00', qr_available: true, qr_url: '/api/billing/service-contact/qr/', address: '不应公开的地址' }
const render = props => renderToString(createSSRApp(ServiceContact, props))
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })
describe('shared homepage and billing service contact', () => {
  it('shows only email on the homepage and full contact methods in the billing dialog', async () => {
    const homepage = await render({ inline: true, emailOnly: true, contact })
    const billing = await render({ contact })
    expect(homepage).toContain('联系我们')
    expect(billing).toContain('我有疑问')
    expect(billing).toContain('service-wechat')
    expect(billing).toContain('点击放大微信二维码')
    expect(homepage).not.toContain('service-wechat')
    expect(homepage).not.toContain('/api/billing/service-contact/qr/')
    expect(homepage).not.toContain('服务时间')
    for (const html of [homepage, billing]) {
      expect(html).toContain('service@example.com')
      expect(html).not.toContain('不应公开的地址')
    }
  })
  it('honors disabled configuration without rendering contact methods', async () => {
    const html = await render({ inline: true, contact: { ...contact, enabled: false } })
    expect(html).not.toContain('service-wechat')
    expect(html).not.toContain('service@example.com')
    expect(html).not.toContain('src="/api/billing/service-contact/qr/"')
    expect(html).toContain('暂无公开联系方式')
  })
  it('copies contact information and reports denied clipboard access', async () => {
    vi.useFakeTimers()
    const writeText = vi.fn().mockResolvedValue()
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    let bindings
    const component = { ...ServiceContact, setup(props, context) { bindings = ServiceContact.setup(props, context); return bindings } }
    await renderToString(createSSRApp(component, { contact }))
    await bindings.copy(contact.wechat_id, 'wechat')
    expect(writeText).toHaveBeenCalledWith('service-wechat')
    expect(bindings.copied.value).toBe('wechat')
    writeText.mockRejectedValueOnce(new Error('denied'))
    await bindings.copy(contact.contact_email, 'email')
    expect(bindings.copyFailed.value).toBe(true)
    vi.runAllTimers()
    expect(bindings.copied.value).toBe('')
  })
})
