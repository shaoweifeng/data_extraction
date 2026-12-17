import { describe, expect, it } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import PurchasePaymentDialog from './PurchasePaymentDialog.vue'
import SiteFiling from '@/shared/components/SiteFiling.vue'
const render = item => renderToString(createSSRApp(PurchasePaymentDialog, { item, account: 'buyer@example.com' }))
describe('manual Alipay payment instructions', () => {
  it('shows actual catalog price and manual redemption rather than automatic payment confirmation', async () => {
    const html = await render({ name: 'Lite', version: 'personal-v4-2026-12-17', monthly_price_cny: 199, included_credits: 20000, ai_call_slots: 4, project_limit: 3 })
    expect(html).toContain('¥199')
    expect(html).toContain('确认订单')
    expect(html).toContain('buyer@example.com')
    expect(html).toContain('支付宝安全收银台')
    expect(html).not.toContain('/payments/alipay-merchant-qr.jpg')
    expect(html).toContain('服务器验签通知或查单')
    expect(html).not.toContain('支付成功')
    expect(html).not.toContain('暂不公开售卖')
  })
  it('uses add-on prices and preserves entitlement terms', async () => {
    const html = await render({ name: '体验积分', version: 'trial', kind: 'TRIAL', reference_price_cny: 49, credits: 5000, valid_months: 12 })
    expect(html).toContain('¥49')
    expect(html).toContain('5,000 积分')
    expect(html).toContain('12 个月')
  })
  it('links both filing numbers to their respective official sites', async () => {
    const html = await renderToString(createSSRApp(SiteFiling))
    expect(html).toContain('浙ICP备2026106489号-1')
    expect(html).toContain('https://beian.miit.gov.cn/')
    expect(html).toContain('浙公网安备33060402002158号')
    expect(html).toContain('https://beian.mps.gov.cn/#/query/webSearch?code=33060402002158')
    expect(html).toContain('<img')
    expect(html.match(/rel="noopener noreferrer"/g)).toHaveLength(2)
  })
})
