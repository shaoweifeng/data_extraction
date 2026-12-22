import { afterEach, describe, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import SearchMigration from './SearchMigration.vue'
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })
describe('migration copy feedback', () => {
  it('keeps the copy label and clears a separate notification after the latest copy', async () => {
    vi.useFakeTimers()
    vi.stubGlobal('navigator', { clipboard: { writeText: vi.fn().mockResolvedValue() } })
    let b
    const component = { ...SearchMigration, setup(props, context) { b=SearchMigration.setup(props,context); return b } }
    const html = await renderToString(createSSRApp(component,{draft:{groups:[{name:'A',enabled:true,terms:[{text:'asthma',field:'tiab'}]}],operator:'AND',study_types:[]}}))
    expect(html).toContain('复制检索式')
    await b.copy({key:'cochrane',query:'asthma'})
    expect(b.copiedKey.value).toBe('cochrane')
    await vi.advanceTimersByTimeAsync(1000)
    await b.copy({key:'embase',query:'asthma'})
    await vi.advanceTimersByTimeAsync(300)
    expect(b.copiedKey.value).toBe('embase')
    await vi.advanceTimersByTimeAsync(900)
    expect(b.copiedKey.value).toBe('')
  })
})
