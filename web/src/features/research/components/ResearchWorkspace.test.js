import { afterEach, describe, expect, it, vi } from 'vitest'
import { createSSRApp, ref } from 'vue'
import { createPinia } from 'pinia'
import { renderToString } from '@vue/server-renderer'
import ResearchWorkspace from './ResearchWorkspace.vue'
import SearchAssistanceBar from './SearchAssistanceBar.vue'
import { useAuthStore } from '@/features/account/store'
import { useProjectStore } from '@/features/projects/store'
const push = vi.hoisted(() => vi.fn())
vi.mock('../api', () => ({ getResearch: vi.fn(), postResearch: vi.fn(), downloadResearch: vi.fn(), loadSearchModels: vi.fn(), loadSearchBalance: vi.fn() }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))
afterEach(() => vi.unstubAllGlobals())
describe('standalone literature search workspace', () => {
  it.each([
    [{ id: 99, is_superuser: true }, 8, 'project', 1],
    [{ id: 99, profile: { role: 'admin' } }, 8, 'project', 1],
    [{ id: 8 }, 8, 'topic', 0],
    [{ id: 99, is_superuser: true }, 99, 'topic', 0],
  ])('initializes the record scope for user %j and project owner %s', async (user, owner, scope, step) => {
    const pinia = createPinia()
    useAuthStore(pinia).user = user
    useProjectStore(pinia).currentProject = { id: 1, owner }
    let bindings
    const component = { ...ResearchWorkspace, setup(props, context) {
      bindings = ResearchWorkspace.setup(props, context)
      return bindings
    } }
    await renderToString(createSSRApp(component, { projectId: 1 }).use(pinia))
    expect(bindings.s.historyScope).toBe(scope)
    expect(bindings.s.step).toBe(step)
  })
  it('offers only PubMed for new searches without extraction or meta-analysis UI', async () => {
    const html = await renderToString(createSSRApp(ResearchWorkspace, { projectId: 1 }).use(createPinia()))
    expect(html).toContain('PubMed')
    expect(html).not.toContain('<option value="europe_pmc"')
    expect(html).toContain('部分结果')
    expect(html).toContain('设计检索式')
    expect(html).not.toContain('运行 Meta 分析')
    expect(html).not.toContain('数据提取')
    expect(html).not.toContain('CSV')
  })
  it.each([0, 1, 2])('keeps a fixed navigation footer on search step %i', async step => {
    vi.stubGlobal('sessionStorage', { getItem: key => key.startsWith('research-workspace-v1:') ? JSON.stringify({ form: { source: 'europe_pmc' } }) : null, setItem: vi.fn() })
    let bindings
    const component = { ...ResearchWorkspace, setup(props, context) { bindings = ResearchWorkspace.setup(props, context); bindings.s.step = step; return bindings } }
    const html = await renderToString(createSSRApp(component, { projectId: 1 }).use(createPinia()))
    expect(html).toContain('class="research-main"')
    expect(html).toContain('class="search-step-footer"')
    expect(html).toContain('上一步')
    expect(html).toContain(step === 2 ? '前往文献初筛' : '下一步')
    expect(bindings.s.form.source).toBe('pubmed')
    if (step === 2) {
      bindings.goScreening()
      expect(push).toHaveBeenLastCalledWith({ path: '/workspace/1', query: { stage: 'SCREEN_1' } })
    }
  })
  it('derives completion from saved design, full acquisition and explicit migration copy', async () => {
    let b
    const component={...ResearchWorkspace,setup(props,context){b=ResearchWorkspace.setup(props,context);return b}}
    await renderToString(createSSRApp(component,{projectId:1}).use(createPinia()))
    b.s.topic='B'; b.designStatus.value={topic:'B',query:'asthma',completed:true}
    b.s.summary={running:false,completed_full:false}
    expect(b.searchSteps.value.map(step=>step.status)).toEqual(['completed','pending','pending'])
    b.s.summary.completed_full=true
    b.migrationDraft.value={groups:[]}
    b.ws.completeMigration(b.migrationSignature.value)
    expect(b.searchSteps.value.map(step=>step.status)).toEqual(['completed','completed','completed'])
    b.designStatus.value={topic:'C',query:'cancer',completed:false}
    expect(b.searchSteps.value[0].status).toBe('pending')
    expect(b.searchSteps.value[2].status).toBe('pending')
  })
  it('places records alongside the search form and removes the standalone preview summary', async () => {
    const html = await renderToString(createSSRApp(ResearchWorkspace,{projectId:1}).use(createPinia()))
    expect(html).not.toContain('preview-summary')
    expect(html).toContain('run-list')
    expect(html).toContain('detail-placeholder')
    expect(html.indexOf('run-list')).toBeLessThan(html.indexOf('detail-placeholder'))
    expect(html).not.toContain('数据库返回信息')
    expect(html).not.toContain('本轮最多')
  })
  it('does not display recovered AI output but retains recovery and error controls', async () => {
    const ai = { busy: ref(false), pending: ref(null), error: ref(''), recovered: ref({ result: { groups: [{ name: '不应显示的旧结果' }] } }) }
    const render = () => renderToString(createSSRApp(SearchAssistanceBar, { ai }))
    expect(await render()).not.toContain('assistance')
    ai.pending.value = { callId: 12 }
    expect(await render()).toContain('恢复上次结果')
    ai.error.value = '请求失败'
    const html = await render()
    expect(html).toContain('请求失败')
    expect(html).not.toContain('最近一次 AI 结果')
    expect(html).not.toContain('不应显示的旧结果')
  })
  it('restores saved query and version association without replacing a manually entered query', async () => {
    let b
    const component={...ResearchWorkspace,setup(props,context){b=ResearchWorkspace.setup(props,context);return b}}
    await renderToString(createSSRApp(component,{projectId:1}).use(createPinia()))
    b.s.topic='A'; b.s.form.query=''
    b.updateDesignStatus({topic:'A',query:'asthma',completed:true,versionId:101})
    expect(b.s.form.query).toBe('asthma')
    expect(b.s.form.strategy_id).toBe(101)
    b.s.form.query='manual query'
    b.updateDesignStatus({topic:'A',query:'cancer',completed:true,versionId:102})
    expect(b.s.form.query).toBe('manual query')
    expect(b.s.form.strategy_id).toBe(101)
    b.s.form.query=''
    b.updateDesignStatus({topic:'B',query:'other topic',completed:true,versionId:103})
    expect(b.s.form.query).toBe('')
  })
})
