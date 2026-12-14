import { afterEach, describe, expect, it, vi } from 'vitest'
import { createRescreenWorkspace } from './useWorkspace'
import { emptyPage } from './state'

const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no }); return { promise, resolve, reject } }
function info(id, polling = false) {
  return { project_id: id, revision: 3, counts: { total: 0 }, latest_run_id: null, active_run_id: null, poll_required: polling,
    configuration: { version: 1, criteria: [{ id: 'C1', text: 'exclude' }], model_ids: [] },
    capabilities: { max_run: 3 }, steps: Array.from({ length: 6 }, (_, index) => ({ index: index+1, enabled: true, completed: false })) }
}
function fakeApi() {
  return { workspace: vi.fn(async id => info(id)), references: vi.fn(async (_id, params) => ({ ...emptyPage(), ...params })),
    models: vi.fn(async () => []), run: vi.fn(async id => ({ id, status: 'completed' })),
    runItems: vi.fn(async () => emptyPage()), imports: vi.fn(async () => emptyPage()),
    assets: vi.fn(async () => emptyPage()), lookups: vi.fn(async () => emptyPage()),
    runs: vi.fn(async () => emptyPage()), exports: vi.fn(async () => emptyPage()), lookupItems: vi.fn(async () => emptyPage()),
    review: vi.fn(async id => ({ id, suggestion_id: null })), item: vi.fn(), history: vi.fn(async () => emptyPage()),
    preview: vi.fn(async () => ({ fingerprint: 'initial-source', new_count: 960, existing_count: 0, changed_count: 0 })),
    importScreening: vi.fn(async () => ({ id: 7, source_type: 'screening', status: 'uploaded', accepted_count: 0 })),
    importDetail: vi.fn(async id => ({ id, source_type: 'screening', status: 'importing', accepted_count: 0 })),
    importAction: vi.fn() }
}
afterEach(() => vi.useRealTimers())

describe('rescreen workspace controller', () => {
  it('selects and deselects all matching identifiers beyond the lookup and page limits', async () => {
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    api.referenceIds = vi.fn(async () => Array.from({ length: 553 }, (_, i) => i + 1))
    await ws.initialize(1, 2)
    ws.state.info.capabilities.max_lookup = 50
    await ws.selectAll()
    expect(ws.state.selected).toHaveLength(553)
    expect(api.referenceIds).toHaveBeenCalledWith(1, { q: '', status: '' })
    await ws.selectAll()
    expect(ws.state.selected).toEqual([])
    ws.state.refs.items = Array.from({ length: 100 }, (_, i) => ({ id: i + 1 }))
    ws.selectPage()
    expect(ws.state.selected).toHaveLength(100)
    ws.dispose()
  })
  it('discards a slow select-all result after switching projects', async () => {
    const api = fakeApi(), ws = createRescreenWorkspace(api), slow = deferred()
    api.referenceIds = vi.fn(() => slow.promise)
    await ws.initialize(1)
    const selection = ws.selectAll()
    await ws.initialize(2)
    slow.resolve([1, 2, 3])
    await selection
    expect(ws.state.selected).toEqual([])
    expect(ws.state.selectingAll).toBe(false)
    ws.dispose()
  })
  it('dismisses success notices after four seconds and renews the timer for a new notice', async () => {
    vi.useFakeTimers()
    const ws = createRescreenWorkspace(fakeApi())
    await ws.initialize(1)
    await ws.action(async () => true, '第一次保存', false)
    await vi.advanceTimersByTimeAsync(3000)
    expect(ws.state.notice).toBe('第一次保存')
    await ws.action(async () => true, '第二次保存', false)
    await vi.advanceTimersByTimeAsync(1000)
    expect(ws.state.notice).toBe('第二次保存')
    await vi.advanceTimersByTimeAsync(3000)
    expect(ws.state.notice).toBe('')
    await ws.action(async () => true, '可以关闭', false)
    ws.clearNotice()
    expect(vi.getTimerCount()).toBe(0)
    await ws.action(async () => true, '切换项目', false)
    await ws.initialize(2)
    expect(ws.state.notice).toBe('')
    expect(vi.getTimerCount()).toBe(0)
    await ws.action(async () => true, '离开页面', false)
    ws.dispose()
    expect(vi.getTimerCount()).toBe(0)
  })
  it('does not reopen a reference after closing its drawer or selecting an empty filter', async () => {
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    const slow = deferred()
    api.review.mockReturnValue(slow.promise)
    const selecting = ws.selectReference(42)
    ws.clearReference()
    slow.resolve({ id: 42, suggestion_id: 50 })
    await selecting
    expect(ws.state.detail).toBeNull()
    expect(ws.state.aiDetail).toBeNull()
    expect(api.item).not.toHaveBeenCalled()
    ws.dispose()
  })
  it('refreshes exports on step 6 and discards old-project export responses', async () => {
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1, '6')
    await ws.refresh()
    expect(api.exports).toHaveBeenCalledWith(1, { page: 1, page_size: 50 })
    const slow = deferred()
    api.exports.mockImplementation(id => id === 1 ? slow.promise : Promise.resolve(emptyPage()))
    const loading = ws.loadExports(2)
    await ws.initialize(2, '6')
    slow.resolve({ ...emptyPage(), items: [{ id: 99 }] })
    await loading
    expect(ws.state.exports.items).toEqual([])
    ws.dispose()
  })
  it('restores an unfinished requested step on reload when navigation is unrestricted', async () => {
    const api = fakeApi()
    api.workspace.mockResolvedValue({ ...info(1), steps: info(1).steps.map(step => ({ ...step, enabled: step.index === 1 })) })
    const ws = createRescreenWorkspace(api)
    await ws.initialize(1, '5')
    expect(ws.state.step).toBe(5)
    expect(ws.state.refs.page_size).toBe(50)
    ws.dispose()
  })
  it('restores the server active run instead of a local browser completion flag', async () => {
    const api = fakeApi()
    api.workspace.mockResolvedValue({ ...info(1), active_run_id: 42 })
    const ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    expect(ws.state.runId).toBe(42)
    expect(api.run).toHaveBeenCalledWith(42)
    ws.dispose()
  })
  it('discards responses from a previous project', async () => {
    const slow = deferred()
    const api = fakeApi()
    api.workspace.mockImplementation(id => id === 1 ? slow.promise : Promise.resolve(info(id)))
    const ws = createRescreenWorkspace(api)
    const first = ws.initialize(1)
    await ws.initialize(2)
    slow.resolve(info(1))
    await first
    expect(ws.state.projectId).toBe(2)
    expect(ws.state.info.project_id).toBe(2)
    expect(api.references.mock.calls.map(row => row[0])).toEqual([2])
    ws.dispose()
  })
  it('keeps the most recently requested page when responses arrive out of order', async () => {
    const api = fakeApi()
    const ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    const slow = deferred()
    api.references.mockImplementation((_id, params) => params.page === 2 ? slow.promise : Promise.resolve({ ...emptyPage(), page: params.page }))
    const first = ws.loadReferences(2)
    await ws.loadReferences(3)
    slow.resolve({ ...emptyPage(), page: 2 })
    await first
    expect(ws.state.refs.page).toBe(3)
    ws.dispose()
  })
  it('a late detail cannot replace the next selected reference or its AI evidence', async () => {
    const api = fakeApi(), slow = deferred()
    api.review.mockImplementation(id => id === 1 ? slow.promise : Promise.resolve({ id, suggestion_id: null }))
    const ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    const first = ws.selectReference(1)
    await ws.selectReference(2)
    slow.resolve({ id: 1, suggestion_id: 123 })
    await first
    expect(ws.state.detail.id).toBe(2)
    expect(api.item).not.toHaveBeenCalled()
    ws.dispose()
  })
  it('failed requests show errors and do not invent a successful import', async () => {
    const ws = createRescreenWorkspace(fakeApi())
    await ws.initialize(1)
    const result = await ws.action(() => Promise.reject({ response: { data: { error: '文件过大' } } }))
    expect(result).toBeNull()
    expect(ws.state.error).toBe('文件过大')
    expect(ws.state.refs.items).toEqual([])
    ws.dispose()
  })
  it('blocks duplicate mutations and keeps idempotency keys after a lost response', async () => {
    const ws = createRescreenWorkspace(fakeApi())
    await ws.initialize(1)
    const pending = deferred()
    const first = ws.action(() => pending.promise)
    const second = vi.fn()
    await ws.action(second)
    expect(second).not.toHaveBeenCalled()
    pending.resolve('ok'); await first
    let key
    await expect(ws.keyed('start', { ids: [1] }, async value => { key = value; throw new Error('network lost') })).rejects.toThrow()
    await ws.keyed('start', { ids: [1] }, async value => expect(value).toBe(key))
    ws.dispose()
  })
  it('polls while the server has active work and stops on terminal state', async () => {
    vi.useFakeTimers()
    const api = fakeApi()
    api.workspace.mockResolvedValueOnce(info(1, true)).mockResolvedValue(info(1, false))
    const ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    await vi.advanceTimersByTimeAsync(2501)
    expect(api.workspace).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(10000)
    expect(api.workspace).toHaveBeenCalledTimes(2)
    ws.dispose()
  })
  it('never writes results or restarts polling after disposal', async () => {
    const slow = deferred(), api = fakeApi()
    api.workspace.mockReturnValue(slow.promise)
    const ws = createRescreenWorkspace(api)
    const loading = ws.initialize(1)
    ws.dispose()
    slow.resolve(info(1, true)); await loading
    expect(ws.state.info).toBeNull()
    expect(api.references).not.toHaveBeenCalled()
  })
  it('preserves explicit cross-page selections and never loads all references', async () => {
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    ws.state.refs.items = [{ id: 1, ai_ready: true }, { id: 2, ai_ready: false }]
    ws.selectPage(true)
    ws.state.refs.items = [{ id: 3, ai_ready: true }]
    ws.selectPage(true)
    expect(ws.state.selected).toEqual([1, 3])
    expect(api.references).toHaveBeenCalledTimes(1)
    ws.dispose()
  })
  it('does not drop component initialization reads while a navigation or mutation is pending', async () => {
    const api = fakeApi(), pending = deferred(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    const mutation = ws.action(() => pending.promise)
    await ws.read(() => ws.loadRuns())
    expect(api.runs).toHaveBeenCalledOnce()
    pending.resolve('ok'); await mutation
    ws.dispose()
  })
})

describe('screening import lifecycle', () => {
  it('clears the preview on acceptance and reports the actual published count after polling', async () => {
    vi.useFakeTimers()
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    await ws.previewScreeningImport()
    expect(ws.state.source.new_count).toBe(960)
    await ws.importScreening()
    expect(api.importScreening).toHaveBeenCalledWith(1, 'initial-source', expect.any(String), 3)
    expect(ws.state.source).toBeNull()
    expect(ws.screeningImportPending()).toBe(true)
    expect(ws.state.notice).not.toContain('成功导入')
    const published = { ...info(1), revision: 4, counts: { total: 960 } }
    api.workspace.mockResolvedValue(published)
    api.references.mockResolvedValue({ ...emptyPage(), total: 960, items: [{ id: 100, title: '已导入文献' }] })
    api.importDetail.mockResolvedValue({ id: 7, source_type: 'screening', status: 'completed', accepted_count: 960 })
    await vi.advanceTimersByTimeAsync(2500)
    expect(ws.state.screeningImport.status).toBe('completed')
    expect(ws.state.notice).toBe('从初筛成功导入 960 篇文献。')
    expect(ws.state.source).toBeNull()
    expect(ws.state.info.counts.total).toBe(960)
    expect(ws.state.refs.items[0].title).toBe('已导入文献')
    const calls = api.importDetail.mock.calls.length
    await vi.advanceTimersByTimeAsync(4000)
    expect(ws.state.notice).toBe('')
    expect(api.importDetail).toHaveBeenCalledTimes(calls)
    ws.dispose()
  })

  it('recognizes an import that completes before the submission response returns', async () => {
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    await ws.previewScreeningImport()
    api.importScreening.mockResolvedValue({ id: 7, source_type: 'screening', status: 'completed', accepted_count: 956 })
    await ws.importScreening()
    expect(ws.state.source).toBeNull()
    expect(ws.state.notice).toContain('成功导入 956 篇')
    expect(ws.screeningImportPending()).toBe(false)
    expect(api.importDetail).not.toHaveBeenCalled()
    ws.dispose()
  })

  it('keeps the preview and the idempotency key when submission fails or its response is lost', async () => {
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    await ws.previewScreeningImport()
    api.importScreening.mockRejectedValueOnce(new Error('网络中断'))
    await ws.importScreening()
    expect(ws.state.source.new_count).toBe(960)
    expect(ws.state.screeningImport).toBeNull()
    expect(ws.state.notice).toBe('')
    expect(ws.state.error).toBe('网络中断')
    await ws.importScreening()
    expect(api.importScreening.mock.calls[0][2]).toBe(api.importScreening.mock.calls[1][2])
    expect(ws.state.source).toBeNull()
    ws.dispose()
  })

  it.each(['failed', 'cancelled'])('reports a %s batch without inventing successful literature', async (status) => {
    vi.useFakeTimers()
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    await ws.previewScreeningImport()
    await ws.importScreening()
    api.importDetail.mockResolvedValue({ id: 7, source_type: 'screening', status, accepted_count: 0, error: '来源初筛结果已变化' })
    await vi.advanceTimersByTimeAsync(2500)
    expect(ws.state.notice).toBe('')
    expect(ws.state.error).toContain(status === 'failed' ? '来源初筛结果已变化' : '已取消')
    expect(ws.state.refs.items).toEqual([])
    expect(ws.state.source).toBeNull()
    expect(ws.screeningImportPending()).toBe(false)
    ws.dispose()
  })

  it('continues tracking an accepted batch even when refreshing workspace status fails', async () => {
    vi.useFakeTimers()
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    await ws.previewScreeningImport()
    api.workspace.mockRejectedValueOnce(new Error('状态读取失败'))
    await ws.importScreening()
    expect(ws.state.source).toBeNull()
    expect(ws.screeningImportPending()).toBe(true)
    api.importDetail.mockResolvedValue({ id: 7, source_type: 'screening', status: 'completed', accepted_count: 960 })
    await vi.advanceTimersByTimeAsync(2500)
    expect(ws.state.notice).toContain('成功导入 960 篇')
    expect(ws.state.error).toBe('')
    ws.dispose()
  })

  it('discards late previews after submission and late import responses after switching project', async () => {
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    await ws.previewScreeningImport()
    const slowPreview = deferred()
    api.preview.mockReturnValue(slowPreview.promise)
    const preview = ws.previewScreeningImport()
    await ws.importScreening()
    slowPreview.resolve({ fingerprint: 'obsolete', new_count: 960 })
    await preview
    expect(ws.state.source).toBeNull()
    await ws.initialize(2)
    api.preview.mockResolvedValue({ fingerprint: 'second', new_count: 4 })
    await ws.previewScreeningImport()
    const slowImport = deferred()
    api.importScreening.mockReturnValue(slowImport.promise)
    const importing = ws.importScreening()
    await ws.initialize(3)
    slowImport.resolve({ id: 8, source_type: 'screening', status: 'completed', accepted_count: 4 })
    await importing
    expect(ws.state.projectId).toBe(3)
    expect(ws.state.screeningImport).toBeNull()
    expect(ws.state.notice).toBe('')
    ws.dispose()
  })

  it('restores tracking after reloading an in-progress batch and tracks retries', async () => {
    vi.useFakeTimers()
    const api = fakeApi(), ws = createRescreenWorkspace(api)
    await ws.initialize(1)
    api.imports.mockResolvedValue({ ...emptyPage(), items: [{ id: 7, source_type: 'screening', status: 'uploaded' }] })
    await ws.loadImports()
    expect(ws.screeningImportPending()).toBe(true)
    api.importDetail.mockResolvedValue({ id: 7, source_type: 'screening', status: 'failed', error: '任务失败' })
    await vi.advanceTimersByTimeAsync(2500)
    expect(ws.state.error).toContain('任务失败')
    api.importAction.mockResolvedValue({ id: 7, source_type: 'screening', status: 'uploaded' })
    api.importDetail.mockResolvedValue({ id: 7, source_type: 'screening', status: 'completed', accepted_count: 960 })
    await ws.importAction(7, 'retry')
    expect(ws.state.notice).toContain('成功导入 960 篇')
    ws.dispose()
  })
})
