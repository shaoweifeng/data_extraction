import { describe, expect, it, vi } from 'vitest'
import { createSSRApp, reactive } from 'vue'
import { renderToString } from '@vue/server-renderer'
import RescreenAI from './RescreenAI.vue'
import RescreenReview from './RescreenReview.vue'
import RescreenExport from './RescreenExport.vue'
import RescreenPagination from './RescreenPagination.vue'
import RescreenUpload from './RescreenUpload.vue'
import RescreenFulltext from './RescreenFulltext.vue'
import RescreenCriteria from './RescreenCriteria.vue'
import RescreenReferenceList from './RescreenReferenceList.vue'
import RescreenEvidence from './RescreenEvidence.vue'
import ExclusionCriteriaGuide from '@/shared/components/ExclusionCriteriaGuide.vue'
import { emptyPage } from '../state'

function workspace() {
  return {
    state: reactive({
      working: false,
      selected: [],
      run: null,
      runId: null,
      refs: emptyPage(),
      runs: emptyPage(),
      runItems: emptyPage(),
      history: emptyPage(),
      models: [],
      filters: { q: '', status: '' },
      detail: null,
      aiDetail: null,
      imports: emptyPage(),
      assets: emptyPage(),
      lookups: emptyPage(),
      lookupItems: emptyPage(),
      source: null,
      info: {
        busy: false,
        counts: {
          total: 1000,
          ready: 20,
          ai_pending: 14,
          ai_completed: 6,
          finalized: 6,
          included: 4,
          excluded: 2,
          not_retrieved: 0,
          remaining: 994,
          bound: 20,
          missing: 980,
          fulltext_failed: 0,
          pending: 2,
          conflict: 3,
        },
        configuration: {
          version: 1,
          model_ids: [],
          criteria: [],
          custom_prompt: 'SECRET-PROMPT',
          protocol_prompt: 'PRIVATE-PROTOCOL',
        },
        capabilities: { max_run: 1000, max_lookup: 50 },
      },
    }),
    read: vi.fn(),
    action: vi.fn(),
    api: {},
  }
}
const render = (component, ws, props = {}) =>
  renderToString(createSSRApp(component, props).provide('rescreen', ws))
describe('rescreen component visibility and layout contracts', () => {
  it('limits bibliography and fulltext filters to mutually exclusive binding states', async () => {
    const ws = workspace()
    for (const variant of ['upload', 'fulltext']) {
      const html = await render(RescreenReferenceList, ws, { variant })
      const filter = html.match(/<select[^>]*aria-label="筛选文献状态"[^>]*>(.*?)<\/select>/s)[1]
      expect([...filter.matchAll(/<option value="([^"]*)"/g)].map(match => match[1])).toEqual(['', 'bound', 'missing'])
    }
  })
  it('always shows ready fulltext and opens the selected reference in a detail dialog', async () => {
    const ws = workspace()
    ws.state.refs.items = [{ id: 1, title: '已绑定文献', ai_ready: true, fulltext_status: 'ready' }]
    ws.read = callback => callback()
    ws.selectReference = vi.fn(async () => ({ bibliography: { title: '已绑定文献' }, pdf_url: '/api/fulltext/assets/1/download/' }))
    let b
    const component = { ...RescreenAI, setup(props, context) { b = RescreenAI.setup(props, context); return b } }
    const html = await render(component, ws)
    expect(html).toContain('已绑定 · 全文已就绪')
    await b.openReference(ws.state.refs.items[0])
    expect(b.resultDetail.value.bibliography.title).toBe('已绑定文献')
    expect(b.detailTab.value).toBe('fulltext')
    expect(html).toContain('文献详情')
  })
  it('uses AI-aware review categories while keeping final confirmation separate', async () => {
    const ws = workspace()
    ws.state.info.review_counts = { unreviewed: 7, conflict: 2, included: 3, excluded: 4, pending: 5 }
    let b
    const component = { ...RescreenReview, setup(props, context) { b = RescreenReview.setup(props, context); return b } }
    await render(component, ws)
    for (const [key, count] of Object.entries(ws.state.info.review_counts)) expect(b.tabCount(key)).toBe(count)
    expect(ws.state.info.counts.finalized).toBe(6)
  })
  it('omits repeated completion labels but retains unfinished and failed states', async () => {
    const ws = workspace()
    ws.state.run = { id: 1, status: 'completed', processed_count: 3, total_count: 3, counts: { completed: 3 } }
    ws.state.runItems.items = [{ id: 1, title: '已完成文章', status: 'completed', consensus: 'included' }, { id: 2, title: '失败文章', status: 'failed', consensus: '' }]
    const component = { ...RescreenAI, setup(props, context) { const b = RescreenAI.setup(props, context); b.configuringNewRound.value = false; return b } }
    const html = await render(component, ws)
    expect(html).not.toContain('已完成 3')
    expect(html).not.toMatch(/<p[^>]*>已完成<\/p>/)
    expect(html).toMatch(/<p[^>]*>失败<\/p>/)
  })
  it('displays project run numbers and explains partial model completion', async () => {
    const ws=workspace()
    ws.state.run={id:902,project_number:1,status:'partial',processed_count:5,total_count:5,counts:{completed:2,partial:3}}
    const component={...RescreenAI,setup(props,context){const b=RescreenAI.setup(props,context);b.configuringNewRound.value=false;return b}}
    const html=await render(component,ws)
    expect(html).toContain('运行 #1')
    expect(html).not.toContain('运行 #902')
    expect(html).toContain('部分模型未完成；已有 AI 结果可审阅，未完成项可续跑。')
  })
  it('shows model-specific failure reasons directly in partial and failed run records', async () => {
    const ws = workspace()
    ws.state.models = [{ sub_models: [{ id: 'qwen', name: '千问 Flash' }] }]
    ws.state.run = { id: 1, project_number: 1, status: 'partial', processed_count: 2, total_count: 2, counts: { partial: 1, failed: 1 } }
    ws.state.runItems.items = [
      { id: 1, title: '部分完成文献', status: 'partial', consensus: 'pending', failed_models: [{ model_id: 'qwen', error: '返回格式错误：模型未返回有效 JSON，请续跑重试。' }] },
      { id: 2, title: '失败文献', status: 'failed', consensus: '', failed_models: [{ model_id: 'unknown-model', error: '判断矛盾：整体结论与逐条排除判断不一致，请续跑或人工审阅。' }] },
    ]
    const component = { ...RescreenAI, setup(props, context) { const b = RescreenAI.setup(props, context); b.configuringNewRound.value = false; return b } }
    const html = await render(component, ws)
    expect(html).toContain('千问 Flash')
    expect(html).toContain('unknown-model')
    expect(html).toContain('返回格式错误')
    expect(html).toContain('判断矛盾')
    expect(html.match(/class="model-failure"/g)).toHaveLength(2)
  })
  it('keeps failed model reasons visible before expanding results in both review and result dialogs', async () => {
    const ws = workspace()
    const detail = { models: [
      { id: 1, model_id: 'qwen', status: 'failed', error: '返回格式错误，请续跑重试。', criteria_results: [] },
      { id: 2, model_id: 'deepseek', status: 'failed', error_message: '整体结论与逐条判断矛盾。', criteria_results: [] },
      { id: 3, model_id: 'kimi', status: 'failed', criteria_results: [] },
    ] }
    for (const compact of [false, true]) {
      const html = await render(RescreenEvidence, ws, { detail, compact })
      const summaries = [...html.matchAll(/<summary class="model-result-summary"[^>]*>([\s\S]*?)<\/summary>/g)].map(match => match[1])
      expect(summaries[0]).toContain('返回格式错误')
      expect(summaries[1]).toContain('整体结论与逐条判断矛盾')
      expect(summaries[2]).toContain('模型评价未完成')
      expect(html).not.toMatch(/<details[^>]*class="rs-model-result"[^>]*\bopen/)
    }
  })
  it('saves a note independently and immediately marks the literature row', async () => {
    const ws = workspace()
    ws.state.step = 5
    ws.state.detail = { id: 12, input_version: 1, title: '备注文献', bibliography: {} }
    ws.state.refs.items = [{ ...ws.state.detail, has_notes: false }]
    ws.api.appendNote = vi.fn().mockResolvedValue({ id: 4, has_notes: true })
    ws.api.saveReview = vi.fn()
    ws.action = action => action()
    ws.keyed = (_name, _payload, action) => action('note-key')
    let bindings
    const component = { ...RescreenReview, setup(props, context) {
      bindings = RescreenReview.setup(props, context)
      return bindings
    } }
    await render(component, ws)
    bindings.note.value = '需要核对样本量'
    await bindings.saveNote()
    expect(ws.api.appendNote).toHaveBeenCalledWith(12, { input_version: 1, text: '需要核对样本量' }, 'note-key')
    expect(ws.api.saveReview).not.toHaveBeenCalled()
    expect(bindings.decision.value).toBe('')
    expect(bindings.note.value).toBe('')
    expect(ws.state.refs.items[0].has_notes).toBe(true)
    expect(await render(RescreenReview, ws)).toContain('查看备注历史')
  })
  it.each([
    { name: '全部栏目保留当前行', before: [1, 2, 3], after: [1, 2, 3], current: 2, target: 3 },
    { name: '待审栏目保存后当前行移出', before: [1, 2, 3], after: [1, 3, 4], current: 2, target: 3 },
    { name: '页末移出后下一页文献补位', before: [1, 2], after: [1, 3], current: 2, target: 3 },
    { name: '全部栏目翻到下一页', before: [1, 2], after: [1, 2], current: 2, target: 3, nextPage: [3, 4], pages: 2 },
    { name: '最后一篇仍在当前栏目', before: [1, 2], after: [1, 2], current: 2, target: null },
    { name: '最后一篇移出后清空详情', before: [1], after: [], current: 1, target: null, clear: true },
  ])('silently includes and advances within the current category: $name', async scenario => {
    const ws = workspace()
    ws.state.step = 5
    ws.state.projectId = 82
    ws.state.detail = { id: scenario.current, input_version: 1, review_version: 0, bibliography: {} }
    ws.state.refs = { ...emptyPage(), page: 1, page_size: scenario.before.length, pages: scenario.pages || 1, items: scenario.before.map(id => ({ id, title: `文献${id}` })) }
    ws.api.saveReview = vi.fn(async () => ({ ...ws.state.detail, review: { decision: 'included' } }))
    ws.action = vi.fn(async callback => {
      const result = await callback()
      ws.state.refs = { ...ws.state.refs, items: scenario.after.map(id => ({ id, title: `文献${id}` })) }
      return result
    })
    ws.read = callback => callback()
    ws.selectReference = vi.fn(async id => { ws.state.detail = { id, bibliography: {} } })
    ws.clearReference = vi.fn(() => { ws.state.detail = null })
    ws.loadReferences = vi.fn(async page => {
      ws.state.refs = { ...ws.state.refs, page, items: scenario.nextPage.map(id => ({ id, title: `文献${id}` })) }
      return ws.state.refs
    })
    let bindings
    const component = { ...RescreenReview, setup(props, context) { bindings = RescreenReview.setup(props, context); return bindings } }
    await render(component, ws)
    await bindings.chooseDecision('included')
    expect(ws.api.saveReview.mock.calls[0][1].decision).toBe('included')
    expect(ws.action.mock.calls[0][1]).toBe('')
    if (scenario.target) expect(ws.selectReference).toHaveBeenCalledWith(scenario.target)
    else expect(ws.selectReference).not.toHaveBeenCalled()
    expect(ws.clearReference).toHaveBeenCalledTimes(scenario.clear ? 1 : 0)
    if (scenario.nextPage) expect(ws.loadReferences).toHaveBeenCalledWith(2, undefined)
  })
  it('keeps the exclusion reason panel and stays on the article after silently saving exclusion', async () => {
    const ws = workspace()
    ws.state.step = 5
    ws.state.detail = { id: 1, input_version: 1, bibliography: {} }
    ws.state.refs.items = [{ id: 1 }, { id: 2 }]
    ws.api.saveReview = vi.fn(async () => ({ ...ws.state.detail, review: { decision: 'excluded' } }))
    ws.action = vi.fn(callback => callback())
    ws.selectReference = vi.fn()
    let bindings
    const component = { ...RescreenReview, setup(props, context) { bindings = RescreenReview.setup(props, context); return bindings } }
    await render(component, ws)
    await bindings.chooseDecision('excluded')
    expect(bindings.reasonPanelOpen.value).toBe(true)
    expect(ws.api.saveReview).not.toHaveBeenCalled()
    bindings.reason.value = '研究人群不符合'
    await bindings.confirmExclude()
    expect(ws.api.saveReview.mock.calls[0][1]).toMatchObject({ decision: 'excluded', exclusion_reason: '研究人群不符合' })
    expect(ws.action.mock.calls[0][1]).toBe('')
    expect(bindings.reasonPanelOpen.value).toBe(false)
    expect(ws.selectReference).not.toHaveBeenCalled()
  })
  it('does not advance when inclusion fails to save', async () => {
    const ws = workspace()
    ws.state.step = 5
    ws.state.detail = { id: 1, bibliography: {} }
    ws.state.refs.items = [{ id: 1 }, { id: 2 }]
    ws.action = vi.fn(async () => null)
    ws.selectReference = vi.fn()
    let bindings
    const component = { ...RescreenReview, setup(props, context) { bindings = RescreenReview.setup(props, context); return bindings } }
    await render(component, ws)
    await bindings.chooseDecision('included')
    expect(ws.selectReference).not.toHaveBeenCalled()
    expect(ws.state.detail.id).toBe(1)
  })
  it('renders export history as one table row per record with the standard heading icon', async () => {
    const ws = workspace()
    ws.state.exports = { ...emptyPage(), total: 2, items: [
      { id: 1, format: 'pdf', scope: 'included', mode: 'draft', status: 'completed', total_count: 3, processed_count: 3, current: true },
      { id: 2, format: 'xlsx', scope: 'included', mode: 'draft', status: 'completed', total_count: 3, processed_count: 3 },
    ] }
    const html = await render(RescreenExport, ws)
    expect(html).toContain('export-heading-icon')
    expect(html).toContain('fas fa-file-export')
    const body = html.match(/<tbody[^>]*>([\s\S]*?)<\/tbody>/)[1]
    expect(body.match(/<tr\b/g)).toHaveLength(2)
    expect(body).toContain('PDF 全文包')
    expect(body).toContain('Excel')
    expect(body).toContain('当前版本')
  })
  it('shows batch progress while keeping per-reference lookup details collapsed', async () => {
    const ws = workspace()
    ws.state.lookupId = 6
    ws.state.lookups.items = [{ id: 6, project_number: 1, status: 'running', processed: 4, total: 10,
      counts: { bound: 2, found: 1, not_found: 1 }, mode: 'online' }]
    ws.state.lookupItems.items = [{ id: 9, reference_id: 1, title: '文献查找示例',
      status: 'not_found', candidates: [], article_links: { 'DOI 原文': 'https://doi.org/10.1234/test' }, resolver_messages: { crossref: '未找到' } }]
    const html = await render(RescreenFulltext, ws)
    expect(html).toContain('批次 1 查找进度')
    expect(html).toContain('#1 ·')
    expect(html).not.toContain('#6 ·')
    expect(html).toContain('value="4" max="10"')
    expect(html).toContain('40%')
    expect(html).toContain('lookup-item-summary')
    const details = html.match(/<details[^>]*class="lookup-item"[^>]*>/)?.[0]
    expect(details).toBeTruthy()
    expect(details).not.toContain(' open')
    expect(html).toContain('文献查找示例')
    const results = html.slice(html.indexOf('class="lookup-results"'))
    expect(results.match(/class="rs-pagination"/g)).toHaveLength(1)
    expect(results).toContain('选择查找批次')
    expect(results).toContain('DOI 原文')
    expect(results).toContain('href="https://doi.org/10.1234/test"')
    expect(results).toContain('有 PDF 候选')
    expect(results).toMatch(/lookup-status--not_found[^>]*>无 PDF 候选</)
    expect(results).not.toContain('仅有链接')
    expect(results).not.toContain('当前批次')
  })
  it('keeps restricted PDF links visible without offering an ineffective download', async () => {
    const ws = workspace()
    ws.state.lookupId = 7
    ws.state.lookupItems.items = [{ id: 1, title: 'Study', status: 'found', candidates: [
      { id: 1, license: 'cc by-nc-nd', can_download: false, error_code: 'license_not_allowed',
        url: 'https://example.org/paper', source: 'europe_pmc', status: 'offered' },
    ] }]
    const html = await render(RescreenFulltext, ws)
    expect(html).toMatch(/lookup-status--found[^>]*>有 PDF 候选</)
    expect(html).not.toContain('仅有链接')
    expect(html).toContain('仅供查看')
    expect(html).toContain('查看来源页面')
    expect(html).not.toContain('下载 PDF')
    ws.state.lookupItems.items[0].candidates = [{ id: 2, license: 'cc-by', can_download: true }]
    expect(await render(RescreenFulltext, ws)).toContain('下载 PDF')
  })
  it('restores the source branch upload tabs and keeps paginated import history', async () => {
    const ws = workspace()
    ws.state.info.import_mode = 'screening'
    const html = await render(RescreenUpload, ws)
    expect(html).toContain('upload-tabs')
    expect(html).toContain('从初筛导入')
    expect(html).toContain('上传 PDF 全文')
    expect(html).toContain('上传题录')
    expect(html).toContain('dropzone--import')
    expect(html).toContain('导入记录与文件处理详情')
    expect(html).not.toContain('rs-upload-grid')
  })
  it('requires splitting a lookup selection above fifty without silently submitting a subset', async () => {
    const ws = workspace()
    ws.state.selected = Array.from({ length: 51 }, (_, i) => i + 1)
    ws.api.lookupStart = vi.fn()
    let bindings
    const component = { ...RescreenFulltext, setup(props, context) {
      bindings = RescreenFulltext.setup(props, context)
      return bindings
    } }
    const html = await render(component, ws)
    expect(bindings.canBatchLookup.value).toBe(false)
    expect(html).toContain('单次查找最多 50 篇，请分批选择并执行')
    bindings.batchLookup()
    expect(ws.api.lookupStart).not.toHaveBeenCalled()
    expect(ws.state.selected).toHaveLength(51)
    ws.state.selected = ws.state.selected.slice(0, 50)
    expect(bindings.canBatchLookup.value).toBe(true)
  })
  it('explains disabled binding during lookup and enables it only when idle', async () => {
    const ws = workspace()
    const candidate = { id: 8, asset_id: 4, title: '已下载全文', source: 'europe_pmc', status: 'downloaded' }
    const item = { id: 3, reference_id: 1, input_version: 1, status: 'found', title: '文献', candidates: [candidate] }
    ws.state.lookupId = 10
    ws.state.lookups.items = [{ id: 10, project_number: 1, status: 'running', total: 166, processed: 5, counts: {} }]
    ws.state.lookupItems.items = [item]
    ws.state.info.busy = true
    ws.api.confirmCandidate = vi.fn()
    ws.action = callback => callback()
    let bindings
    const component = { ...RescreenFulltext, setup(props, context) {
      bindings = RescreenFulltext.setup(props, context)
      return bindings
    } }
    const busy = await render(component, ws)
    expect(busy).toMatch(/<button[^>]*disabled[^>]*>确认绑定<\/button>/)
    expect(busy).toContain('全文查找正在进行，任务结束后即可确认绑定。')
    bindings.confirm(candidate, item)
    expect(ws.api.confirmCandidate).not.toHaveBeenCalled()
    expect(busy).toContain('#1 ·')
    expect(busy).not.toContain('#10 ·')
    ws.state.info.busy = false
    ws.state.lookups.items[0].status = 'completed'
    const idle = await render(component, ws)
    expect(idle).toMatch(/<button(?![^>]*disabled)[^>]*>确认绑定<\/button>/)
    expect(idle).not.toContain('全文查找正在进行，任务结束后即可确认绑定。')
    bindings.confirm(candidate, item)
    expect(ws.api.confirmCandidate).toHaveBeenCalledWith(8, 1)
    ws.state.info.busy = true
    expect(await render(component, ws)).toContain('当前项目有任务正在运行，结束后即可确认绑定。')
  })
  it('shows project-local import numbers without displaying database IDs', async () => {
    const ws = workspace()
    ws.state.imports.items = [{ id: 907, project_number: 2, source_type: 'bibliography', status: 'completed', accepted_count: 5 }]
    const html = await render(RescreenUpload, ws)
    expect(html).toContain('第 2 批')
    expect(html).not.toContain('#907')
  })
  it('keeps selection actions in one toolbar even after selecting references', async () => {
    const ws = workspace()
    ws.state.selected = [1, 2]
    const html = await render(RescreenUpload, ws)
    expect(html).not.toContain('selection-toolbar')
    expect(html).not.toContain('已选择')
    expect(html.match(/class="selection-tools"/g)).toHaveLength(1)
    expect(html).toContain('移除所选')
    expect(html).toContain('导入与文件处理详情')
  })
  it('shows pending screening import feedback and hides its obsolete preview', async () => {
    const ws = workspace()
    ws.state.source = { new_count: 960, existing_count: 0, changed_count: 0 }
    ws.state.screeningImport = { id: 7, status: 'uploaded' }
    const html = await render(RescreenUpload, ws)
    expect(html).toContain('等待后台导入')
    expect(html).toContain('正在导入…')
    expect(html).not.toContain('确认导入')
    expect(html).not.toContain('新增 960')
  })
  it('does not offer confirmation when all screening references are already imported', async () => {
    const ws = workspace()
    ws.state.source = { new_count: 0, existing_count: 960, changed_count: 0 }
    const html = await render(RescreenUpload, ws)
    expect(html).toContain('已导入 960')
    expect(html).not.toContain('确认导入')
  })
  it('offers confirmation for a fresh preview with new screening references', async () => {
    const ws = workspace()
    ws.state.source = { new_count: 960, existing_count: 0, changed_count: 0 }
    const html = await render(RescreenUpload, ws)
    expect(html).toContain('确认导入')
  })
  it('keeps batch fulltext selection alongside per-reference operations', async () => {
    const ws = workspace()
    ws.state.selected = [1, 2]
    ws.state.refs.items = [{ id: 1, title: '待绑定全文', fulltext_status: 'missing' }]
    const html = await render(RescreenFulltext, ws)
    expect(html).toContain('selection-tools')
    expect(html).toContain('批量在线查找')
    expect(html).not.toContain('批量本地匹配')
    expect(html).toContain('查看结果')
    expect(html).toContain('选择已有 PDF')
    expect(html).not.toContain('本地选择')
    expect(html).not.toContain('本地匹配</button>')
    expect(html).not.toContain('查找结果</button>')
    expect(html).not.toContain('row-download')
    expect(html).not.toContain('全文详情')
    expect(html).not.toContain('查看全文')
    expect(html).toContain('已选 2 篇')
    expect(html).toContain('选择本页')
    expect(html).not.toContain('>清空<')
  })
  it('restores fulltext status cards and preview drawer without manual asset ID entry', async () => {
    const ws = workspace()
    ws.state.detail = { id: 1, title: '示例文献', fulltext_status: 'missing' }
    const html = await render(RescreenFulltext, ws)
    expect(html).toContain('status-cards')
    expect(html).toContain('已绑定全文')
    expect(html).toContain('未绑定全文')
    expect(html).toContain('preview-drawer')
    expect(html).toContain('980')
    expect(html).not.toContain('项目全文与查找记录 / 候选确认')
    expect(html).toContain('选择已有 PDF')
    expect(html).not.toContain('资产 ID')
  })
  it('restores criteria entry rows and writing guide while retaining explicit versioned save', async () => {
    const ws = workspace()
    ws.state.info.configuration.criteria = [{ id: 'C1', text: '排除动物实验' }]
    const html = await render(RescreenCriteria, ws)
    expect(html).toContain('input-row')
    expect(html).toContain('criteria-item')
    expect(html).toContain('查看初筛标准')
    expect(html).not.toContain('保存排除标准')
    expect(html).not.toContain('有未保存的修改')
    expect(html).toContain('查看撰写指南')
    expect(html).not.toContain('常用排除标准（勾选后自动添加）')
    expect(html).not.toContain('未以人类为研究对象（如动物实验、细胞实验）')
    expect(html).toContain('自定义：输入一条复筛排除理由，按 Enter 确认')
    expect(html).toContain('排除动物实验')
    expect(html).not.toContain('rows="12"')
    expect(html).not.toContain('更改后已有审核需要重新确认')
  })
  it('separates fulltext writing examples from the initial-screening guide', async () => {
    const fulltextContext = {}
    await renderToString(createSSRApp(ExclusionCriteriaGuide, { modelValue: true, fulltext: true }), fulltextContext)
    const html = fulltextContext.teleports.body
    expect(html).toContain('全文复筛排除标准撰写指南')
    for (const example of ['食管癌化疗后骨髓抑制影响因素 meta 分析', '健康生活方式干预（饮食、运动、心理等）控制体重的研究', '混合癌种研究中，未单独报告食管癌化疗患者的数据', '未报告体重、BMI或体脂率等体重控制相关结局']) expect(html).toContain(example)
    expect(html).toContain('片段不足')
    expect(html).not.toContain('无法获取摘要')
    expect(html).not.toContain('会议摘要、评论、社论')
    expect(html).not.toContain('非英文文献')
    expect(html).not.toContain('不同研究方向的独立示例')
    const initialContext = {}
    await renderToString(createSSRApp(ExclusionCriteriaGuide, { modelValue: true }), initialContext)
    expect(initialContext.teleports.body).toContain('食管癌化疗后骨髓抑制影响因素 meta 分析')
    expect(initialContext.teleports.body).not.toContain('全文复筛排除标准撰写指南')
  })
  it('allows switching import sources without resetting existing literature', async () => {
    const ws = workspace()
    ws.state.info.import_mode = 'pdf'
    const html = await render(RescreenUpload, ws)
    expect(html).toContain('清空当前文献')
    expect(html).toContain('确认清空')
    const tabs = html.match(/<button[^>]*class="[^"]*upload-tab[^"]*"[^>]*>/g)
    expect(tabs).toHaveLength(3)
    expect(tabs.some(tag => tag.includes('disabled'))).toBe(false)
    expect(html).not.toContain('dropzone--import')
    const fresh = workspace()
    fresh.state.info.import_mode = ''
    expect(await render(RescreenUpload, fresh)).toContain('dropzone--import')
    fresh.state.info.import_mode = 'mixed'
    const mixed = await render(RescreenUpload, fresh)
    expect(mixed).toContain('可切换方式追加导入')
    expect((mixed.match(/<button[^>]*class="[^"]*upload-tab[^"]*"[^>]*>/g)).some(tag => tag.includes('disabled'))).toBe(false)
    fresh.state.info.busy = true
    const busy = await render(RescreenUpload, fresh)
    expect((busy.match(/<button[^>]*class="[^"]*upload-tab[^"]*"[^>]*>/g)).every(tag => tag.includes('disabled'))).toBe(true)
  })
  it('places literature on the left and AI model, billing and progress controls on the right', async () => {
    const ws = workspace()
    ws.state.models = [
      {
        id: 'deepseek',
        name: 'DeepSeek',
        configured: true,
        sub_models: [{ id: 'flash', name: 'Flash', configured: true }],
      },
    ]
    ws.state.info.configuration.model_ids = ['flash']
    const html = await render(RescreenAI, ws)
    expect(html).toContain('ai-layout')
    expect(html).toContain('ai-left')
    const right = html.indexOf('aria-label="模型与任务进度"')
    expect(right).toBeGreaterThan(0)
    expect(html.slice(0, right)).toContain('待复筛文献')
    expect(html.slice(0, right)).toContain('全部')
    expect(html.slice(0, right)).toContain('已复筛文献')
    expect(html.slice(0, right)).not.toContain('运行明细')
    expect(html.slice(0, right)).toContain('ai-list-tools')
    expect(html.slice(0, right)).toContain('选本页')
    expect(html.slice(0, right)).not.toContain('筛选文献状态')
    expect(html.slice(0, right)).not.toContain('跨页保留')
    expect(html.slice(right)).toContain('选择模型')
    expect(html.slice(right)).toContain('ai-submodel-btn-active')
    expect(html.slice(right)).toContain('开始 AI 复筛')
    expect(html).not.toContain('任务输入')
    expect(html).not.toContain('排除标准摘要')
    expect(html).not.toContain('保存模型选择')
    expect(html).toContain('实际消费按返回用量结算')
    expect(html).not.toContain('复筛运行进度')
    expect(html).not.toContain('历史运行')
  })
  it('shows an explicit cancel-page action when this page is selected', async () => {
    const ws = workspace()
    ws.state.refs.items = [{ id: 1, title: '文献一', ai_ready: true }]
    ws.state.selected = [1, 2]
    const html = await render(RescreenAI, ws)
    expect(html).toContain('取消本页')
    expect(html).toContain('只取消本页，保留其他页的选择')
    expect(html).toContain('清空已选')
    expect(html).not.toContain('fa-check-double')
  })
  it.each([
    ['running', '复筛进度', '暂停筛选'],
    ['settlement_pending', '复筛进度', '恢复结算'],
  ])(
    'replaces configuration with the %s run view',
    async (status, heading, action) => {
      const ws = workspace()
      ws.state.run = {
        id: 1,
        status,
        processed_count: 2,
        total_count: 4,
        counts: {},
      }
      ws.state.runId = 1
      const html = await render(RescreenAI, ws)
      expect(html).toContain(heading)
      expect(html).toContain(action)
      expect(html).not.toContain('历史运行')
      expect(html).toContain('运行明细')
      const right = html.indexOf('aria-label="模型与任务进度"')
      expect(html.slice(0, right)).not.toContain('运行明细')
      expect(html.slice(right)).toContain('run-items-details')
      expect(html).not.toContain('选择模型')
      expect(html).not.toContain('开始 AI 复筛')
    },
  )
  it('reopens a completed run in model configuration with pending and screened tabs', async () => {
    const ws = workspace()
    ws.state.run = {
      id: 1,
      status: 'completed',
      processed_count: 4,
      total_count: 4,
      counts: {},
    }
    ws.state.runId = 1
    const html = await render(RescreenAI, ws)
    expect(html).toContain('选择模型')
    expect(html).toContain('开始 AI 复筛')
    expect(html).toContain('待复筛文献')
    expect(html).toContain('已复筛文献')
    expect(html).toContain('查看运行结果')
    expect(html).not.toContain('class="panel run-panel"')
  })
  it('restores the two-column review and exclusion drawer instead of a third inspector', async () => {
    const ws = workspace()
    ws.state.detail = {
      id: 1,
      title: '示例文献',
      bibliography: { abstract: '不应替代全文展示的摘要' },
      fulltext_status: 'missing',
    }
    const html = await render(RescreenReview, ws)
    expect(html).toContain('list-panel')
    expect(html).toContain('detail-panel')
    expect(html).toContain('abstract-box')
    expect(html).toContain('detail-ai')
    expect(html).toContain('review-reading-grid')
    expect(html).toContain('aria-label="AI 判断与审核历史"')
    expect(html).toContain('detail-action')
    expect(html).toContain('没有绑定全文')
    expect(html).toContain('上传 / 绑定全文')
    expect(html).toContain('rescreen_step=2')
    expect(html).not.toContain('不应替代全文展示的摘要')
    expect(html).toMatch(/class="tab-count-num"[^>]*>3</)
    expect(html).toMatch(/class="tab-count-num"[^>]*>2</)
    expect(html).not.toContain('rs-review-inspector')
    expect(html).not.toContain('rs-review-grid')
  })
  it('uses one export panel with formats, scope and generated files together', async () => {
    const html = await render(RescreenExport, workspace())
    expect(html).toContain('summary-grid')
    expect(html).toContain('export-selection')
    expect(html).toContain('生成文件')
    expect(html).toContain('全文 PDF 包（ZIP）')
    expect(html).toContain('完整原始记录（JSONL）')
    expect(html).not.toContain('export-options')
    expect(html).not.toContain('history-card')
    expect(html.match(/aria-label="导出文件格式"/g)).toHaveLength(1)
    expect(html).toContain('分批导出')
    expect(html).not.toContain('导入质量评价')
  })
  it('does not render private prompt UI or text for an ordinary account', async () => {
    const html = await render(RescreenAI, workspace(), { canPrompt: false })
    expect(html).not.toContain('Prompt 设置')
    expect(html).not.toContain('SECRET-PROMPT')
    expect(html).not.toContain('PRIVATE-PROTOCOL')
    expect(html).not.toContain('管理员：')
  })
  it('researcher/admin receives a real prompt editor, not a hidden element', async () => {
    const html = await render(RescreenAI, workspace(), { canPrompt: true })
    expect(html).toContain('Prompt 设置')
    expect(html).toContain('SECRET-PROMPT')
    expect(html).toContain('PRIVATE-PROTOCOL')
  })
  it('review displays server totals and does not embed arbitrary PDF URLs', async () => {
    const ws = workspace()
    ws.state.detail = {
      id: 1,
      title: '长文献名'.repeat(25),
      bibliography: {},
      pdf_url: 'javascript:alert(1)',
    }
    const html = await render(RescreenReview, ws)
    expect(html).toContain('rs-pagination--compact')
    expect(html).not.toContain('已最终确认')
    expect(html).not.toContain('<iframe')
    expect(html).toContain('没有绑定全文')
  })
  it('keeps AI evidence collapsed and leaves human decisions independent from AI suggestions', async () => {
    const ws = workspace()
    ws.state.detail = {
      id: 1,
      title: '示例文献',
      bibliography: {},
      fulltext_status: 'missing',
    }
    ws.state.aiDetail = {
      consensus: 'included',
      models: [
        {
          id: 1,
          model_id: 'flash',
          status: 'completed',
          decision: 'included',
          reason: '研究符合标准',
          criteria_results: [],
          evidence: [{ id: 'e1', page: 2, text: '原文证据' }],
        },
      ],
    }
    const html = await render(RescreenReview, ws)
    expect(html).not.toContain('采纳到表单')
    expect(html).not.toContain('保存人工决定')
    expect(html).toContain('保存备注')
    const modelDisclosure = html.match(/<details[^>]*class="rs-model-result"[^>]*>/)?.[0]
    expect(modelDisclosure).toBeTruthy()
    expect(modelDisclosure).not.toMatch(/\bopen(?:\s|=|>)/)
    const modelSummary = html.match(/<summary class="model-result-summary"[^>]*>[\s\S]*?<\/summary>/)?.[0]
    expect(modelSummary).toContain('flash')
    expect(modelSummary).toContain('纳入')
    expect(modelSummary).not.toContain('研究符合标准')
    expect(modelSummary).not.toContain('原文证据')
    expect(html).toMatch(/ai-result-heading[^>]*>[\s\S]*?AI 判断结果[\s\S]*?纳入[\s\S]*?<\/div>/)
    expect(html).toContain('研究符合标准')
    expect(html).toContain('查看 AI 证据')
    const disclosure = html.match(
      /<details[^>]*class="evidence-disclosure"[^>]*>/,
    )?.[0]
    expect(disclosure).toBeTruthy()
    expect(disclosure).not.toMatch(/\bopen(?:\s|=|>)/)
    expect(html).toContain('第 2 页')
  })
  it('submits selected format, scope and optional bounds through one export action', async () => {
    const ws = workspace()
    ws.state.info.counts.remaining = 0
    ws.state.info.fingerprint = 'current-version'
    ws.api.startExport = vi.fn().mockResolvedValue({})
    ws.keyed = (_name, _payload, action) => action('request-key')
    ws.action = action => action()
    let bindings
    const component = { ...RescreenExport, setup(props, context) {
      bindings = RescreenExport.setup(props, context)
      return bindings
    } }
    await render(component, ws)
    bindings.format.value = 'ris'
    bindings.scope.value = 'included'
    bindings.batched.value = false
    bindings.first.value = 51
    bindings.size.value = 20
    await bindings.generate()
    const commonPayload = ws.api.startExport.mock.calls[0][1]
    expect(commonPayload).toMatchObject({ format: 'ris', scope: 'included', mode: 'final' })
    expect(commonPayload).not.toHaveProperty('offset')
    expect(commonPayload).not.toHaveProperty('limit')
    bindings.batched.value = true
    await bindings.generate()
    expect(ws.api.startExport.mock.calls[1][1]).toMatchObject({ offset: 50, limit: 20 })
    bindings.first.value = 0
    await bindings.generate()
    expect(ws.api.startExport).toHaveBeenCalledTimes(2)
  })
  it('exports expose a single format selector and draft restrictions', async () => {
    const html = await render(RescreenExport, workspace())
    expect(html).toContain('EndNote / RIS')
    expect(html).toContain('仅可导出草稿')
    expect(html).not.toContain('预览待导入内容')
    expect(html).toContain('994')
    expect(html).not.toContain('download=')
  })
  it('checks PDF sizes before generating and blocks an oversized range', async () => {
    const ws=workspace()
    ws.api.exportPreflight=vi.fn().mockResolvedValue({pdf_bytes:600*1024**2,limit_bytes:512*1024**2,exceeds_limit:true})
    ws.api.startExport=vi.fn()
    let bindings
    const component={...RescreenExport,setup(props,context){bindings=RescreenExport.setup(props,context);return bindings}}
    await render(component,ws)
    bindings.format.value='pdf'
    expect(await bindings.checkExportSize()).toBe(false)
    expect(bindings.sizeExceeded.value).toBe(true)
    expect(bindings.exportDisabled.value).toBe(true)
    await bindings.generate()
    expect(ws.api.startExport).not.toHaveBeenCalled()
    bindings.batched.value=true;bindings.first.value=11;bindings.size.value=10
    ws.api.exportPreflight.mockResolvedValue({pdf_bytes:100*1024**2,limit_bytes:512*1024**2,exceeds_limit:false})
    expect(await bindings.checkExportSize()).toBe(true)
    expect(ws.api.exportPreflight).toHaveBeenLastCalledWith(ws.state.projectId,{scope:'all',offset:10,limit:10})
    expect(bindings.sizeExceeded.value).toBe(false)
  })
  it('shows export limit errors in the export panel and failed history row', async () => {
    const ws=workspace()
    ws.state.exports={...emptyPage(),total:1,items:[{id:1,format:'pdf',scope:'all',mode:'draft',status:'failed',error_code:'export_too_large'}]}
    const component={...RescreenExport,setup(props,context){const b=RescreenExport.setup(props,context);b.format.value='pdf';b.sizeCheck.value={pdf_bytes:600*1024**2,exceeds_limit:true};return b}}
    const html=await render(component,ws)
    expect(html).toContain('当前范围 PDF 超过 512MiB 上限')
    expect(html).toContain('超过 512MiB，请分批导出')
    expect(html).toContain('role="alert"')
  })
  it('ignores a late size response after the export range changes', async () => {
    const ws=workspace()
    let resolve
    ws.api.exportPreflight=vi.fn(()=>new Promise(done=>{resolve=done}))
    let b
    const component={...RescreenExport,setup(props,context){b=RescreenExport.setup(props,context);return b}}
    await render(component,ws)
    b.format.value='pdf'
    const pending=b.checkExportSize()
    b.scope.value='included'
    resolve({pdf_bytes:600*1024**2,exceeds_limit:true})
    expect(await pending).toBe(false)
    expect(b.sizeCheck.value).toBeNull()
  })
  it('uses combined AI and human export counts and permits AI-only draft exports', async () => {
    const ws = workspace()
    ws.state.info.export_counts = { total: 1000, included: 24, excluded: 35, pending: 941, not_retrieved: 0 }
    ws.state.info.fingerprint = 'current-version'
    ws.api.startExport = vi.fn().mockResolvedValue({})
    ws.keyed = (_name, _payload, action) => action('ai-export')
    ws.action = action => action()
    let bindings
    const component = { ...RescreenExport, setup(props, context) { bindings = RescreenExport.setup(props, context); return bindings } }
    const html = await render(component, ws)
    expect(html).toMatch(/<b[^>]*>24<\/b><span[^>]*>纳入文献<\/span>/)
    expect(html).toMatch(/<b[^>]*>35<\/b><span[^>]*>排除文献<\/span>/)
    expect(html).not.toContain('人工纳入')
    expect(html).not.toContain('人工排除')
    expect(html).toContain('AI 结果可直接导出')
    bindings.scope.value = 'included'
    await bindings.generate()
    expect(ws.api.startExport).toHaveBeenCalledWith(ws.state.projectId,
      { format: 'xlsx', scope: 'included', mode: 'draft', fingerprint: 'current-version' }, 'ai-export')
  })
  it('pagination always supports jump and page size selection, including a single page', async () => {
    const html = await renderToString(
      createSSRApp(RescreenPagination, { page: { ...emptyPage(), total: 1 } }),
    )
    expect(html).toContain('跳转页码')
    expect(html).toContain('value="20"')
    expect(html).toContain('value="50"')
    expect(html).toContain('value="100"')
  })
  it('only embeds authenticated export downloads and distinguishes historical/expired records', async () => {
    const ws = workspace()
    ws.state.info.export_completed_id = 1
    ws.state.exports = {
      ...emptyPage(),
      total: 2,
      items: [
        {
          id: 1,
          format: 'xlsx',
          scope: 'included',
          mode: 'final',
          current: false,
          status: 'completed',
          processed_count: 4,
          total_count: 4,
          download_url: 'https://untrusted.example/output.xlsx',
        },
        {
          id: 2,
          format: 'xml',
          scope: 'all',
          mode: 'draft',
          current: true,
          status: 'completed',
          expired: true,
          total_count: 1000,
          processed_count: 1000,
        },
      ],
    }
    const html = await render(RescreenExport, ws)
    expect(html).toContain('历史版本')
    expect(html).toContain('文件已清理，请重新生成')
    expect(html).not.toContain('https://untrusted.example')
    expect(html).toContain('本版本已完成导出')
  })
})
