import { describe, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import ResearchWorkspace from './ResearchWorkspace.vue'

vi.mock('../api', () => ({ getResearch: vi.fn(), postResearch: vi.fn(), downloadResearch: vi.fn() }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
describe('standalone literature search workspace', () => {
  it('keeps both search providers without extraction or meta-analysis UI', async () => {
    const html = await renderToString(createSSRApp(ResearchWorkspace, { projectId: 1 }))
    expect(html).toContain('PubMed')
    expect(html).toContain('Europe PMC')
    expect(html).toContain('部分结果')
    expect(html).toContain('设计检索式')
    expect(html).not.toContain('运行 Meta 分析')
    expect(html).not.toContain('数据提取')
    expect(html).not.toContain('CSV')
  })
})
