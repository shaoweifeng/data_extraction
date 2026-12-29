import { describe, expect, it } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import Summary from './ScreeningBillingSummary.vue'

const billing = { balance: 5000, baseEstimated: 135, estimated: 149, sufficient: true, overagePolicy: 'platform_covers_above_hold' }
const render = (value, props = {}) => renderToString(createSSRApp(Summary, { billing: value, refCount: 829, modelCount: 2, ...props }))

describe('initial screening expected charge and whole-task hold', () => {
  it('shows separate expected and held amounts with the fixed-cap contract', async () => {
    const html = await render(billing)
    expect(html).toContain('预计消耗')
    expect(html).toContain('135')
    expect(html).toContain('预占积分')
    expect(html).toContain('149')
    expect(html).toContain('整任务一次性预占')
    expect(html).toContain('由平台承担，不追加扣费')
    expect(html).not.toContain('～')
  })
  it('reports insufficient funds against the hold rather than only the estimate', async () => {
    const html = await render({ ...billing, balance: 140, sufficient: false })
    expect(html).toContain('可用积分不足')
    expect(html).toContain('is-insufficient')
  })
  it('does not promise a cap on legacy non-reservation deployments', async () => {
    const html = await render({ ...billing, overagePolicy: null, reservationEnabled: false })
    expect(html).toContain('启动所需积分')
    expect(html).not.toContain('不追加扣费')
  })
  it('shows free administrator use and renders long numbers without a range', async () => {
    const free = await render({ balance: '∞', isUnlimited: true })
    expect(free).toContain('管理员免费使用')
    expect(free).not.toContain('预占积分')
    const loading = await render({ balance: null })
    expect(loading).toContain('…')
    const large = await render({ ...billing, baseEstimated: 123456789, estimated: 135802468 }, { refCount: 1000000 })
    expect(large).toContain('1,000,000')
  })
})
