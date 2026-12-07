import { describe, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import ResearchWorkspace from './ResearchWorkspace.vue'

vi.mock('../api', () => ({ getResearch: vi.fn(), postResearch: vi.fn(), putEffect: vi.fn(), uploadFulltext: vi.fn(), downloadResearch: vi.fn(), importExtractionCsv: vi.fn() }))
const render = stage => renderToString(createSSRApp(ResearchWorkspace, { projectId: 1, stage }))
describe('research workspace', () => {
  it('explains bounded search and offers both providers', async () => {
    const html = await render('SEARCH')
    expect(html).toContain('PubMed')
    expect(html).toContain('Europe PMC')
    expect(html).toContain('部分结果')
    expect(html).not.toContain('运行 Meta 分析')
  })
  it('keeps extraction pending and explains evidence limits', async () => {
    const html = await render('EXTRACT')
    expect(html).toContain('待审核')
    expect(html).toContain('原文证据')
    expect(html).toContain('人工声明')
    expect(html).toContain('RR/OR/HR')
  })
  it('requires selection and plan confirmation before calculation', async () => {
    const html = await render('META')
    expect(html).toContain('Knapp–Hartung')
    expect(html).toContain('重复研究或队列将阻止分析')
    expect(html).toMatch(/disabled[^>]*>运行 Meta 分析/)
    expect(html).toContain('临床可比性')
  })
})
