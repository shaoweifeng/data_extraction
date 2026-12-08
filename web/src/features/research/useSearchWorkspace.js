import { computed, reactive, watch } from 'vue'
import { getResearch, postResearch, downloadResearch, researchError } from './api'
import { active, isPreview, matchesPreview, readSession, writeSession } from './searchState'

export function createSearchWorkspace(projectId, userId, api = { getResearch, postResearch, downloadResearch }) {
  const key = `research-workspace-v1:${userId}:${projectId}`
  const stored = readSession(key, {})
  const state = reactive({ step: [0, 1, 2].includes(stored.step) ? stored.step : 0,
    form: { source: ['pubmed', 'europe_pmc'].includes(stored.form?.source) ? stored.form.source : 'pubmed',
      query: typeof stored.form?.query === 'string' ? stored.form.query : '', limit: [50, 100, 200].includes(stored.form?.limit) ? stored.form.limit : 50,
      strategy_id: stored.form?.strategy_id, strategy_query: stored.form?.strategy_query },
    page: Number.isInteger(stored.page) && stored.page > 0 ? stored.page : 1, pages: 1,
    searches: [], activeRun: null, preview: null, detail: null, recordPage: 1,
    busy: false, loading: false, error: '', notice: '', initialized: false })
  let disposed = false, generation = 0, detailGeneration = 0, noticeTimer
  const stopSaving = watch(() => [state.step, state.form, state.page, state.preview?.id, state.detail?.id], () => {
    writeSession(key, { step: state.step, form: state.form, page: state.page, previewId: state.preview?.id, detailId: state.detail?.id })
  }, { deep: true })
  const previewMatches = computed(() => matchesPreview(state.preview, state.form))
  function clearNotice() { clearTimeout(noticeTimer); state.notice = '' }
  function notice(text) { if (disposed) return; clearNotice(); state.notice = text; noticeTimer = setTimeout(clearNotice, 4500) }
  function upsert(run) {
    state.searches = state.searches.map(item => item.id === run.id ? run : item)
    if (state.preview?.id === run.id) state.preview = run
    if (state.detail?.id === run.id) state.detail = { ...state.detail, ...run }
  }
  async function loadDetail(id, page = 1) {
    const token = ++detailGeneration
    const data = await api.getResearch(`searches/${id}/`, { page, page_size: 20 })
    if (disposed || token !== detailGeneration) return
    state.detail = data; state.recordPage = data.records.page
    upsert(data)
    return data
  }
  async function refresh(silent = false) {
    const token = ++generation
    if (!silent) state.loading = true
    try {
      let data
      try { data = await api.getResearch('searches/', { project_id: projectId, page: state.page, page_size: 10 }) }
      catch (cause) {
        if (state.page === 1 || cause.response?.status !== 400) throw cause
        if (disposed || token !== generation) return
        state.page = 1
        data = await api.getResearch('searches/', { project_id: projectId, page: 1, page_size: 10 })
      }
      if (disposed || token !== generation) return
      state.searches = data.items; state.pages = data.pages; state.activeRun = data.active_run || null
      if (state.preview) {
        let run = data.items.find(item => item.id === state.preview.id)
        if (!run && active(state.preview.status)) run = await api.getResearch(`searches/${state.preview.id}/`)
        if (disposed || token !== generation) return
        if (run) state.preview = run
      }
      if (state.detail && active(state.detail.status)) await loadDetail(state.detail.id, state.recordPage)
      if (!disposed && token === generation) { state.initialized = true; if (!silent) state.error = '' }
    } catch (cause) { if (!disposed && token === generation) state.error = await researchError(cause) }
    finally { if (!disposed && token === generation) state.loading = false }
  }
  async function action(fn) {
    if (disposed || state.busy) return
    state.busy = true; state.error = ''; clearNotice()
    try { return await fn() }
    catch (cause) { if (!disposed) state.error = await researchError(cause) }
    finally { if (!disposed) state.busy = false }
  }
  async function initialize() {
    await refresh()
    if (disposed || !state.initialized) return
    try {
      // Stored IDs are re-authorized by the backend; no cached bibliography is trusted.
      if (stored.previewId) {
        const preview = await api.getResearch(`searches/${stored.previewId}/`)
        if (disposed) return
        state.preview = preview
      }
      if (disposed) return
      if (stored.detailId) await loadDetail(stored.detailId)
      if (!disposed && state.activeRun) {
        state.step = 1
        if (isPreview(state.activeRun) && !state.preview) {
          state.preview = state.activeRun
          state.form = { source: state.preview.source, query: state.preview.query, limit: state.preview.limit, strategy_id: state.preview.strategy_snapshot?.strategy_id, strategy_query: state.preview.query }
        }
      }
    } catch { if (!disposed) notice('之前查看的记录暂不可用，可从检索历史重新选择。') }
  }
  function selectPage(page) { state.page = page; return refresh() }
  function closeDetail() { ++detailGeneration; state.detail = null }
  function view(id, page = 1) { return action(() => loadDetail(id, page)) }
  function openPreview(run) {
    state.preview = run; state.form = { source: run.source, query: run.query, limit: run.limit, strategy_id: run.strategy_snapshot?.strategy_id, strategy_query: run.query }
    return view(run.id)
  }
  function startPreview() { return action(async () => {
    if (state.activeRun) throw Error('当前项目已有检索运行，请先等待或停止。')
    const { source, query, limit, strategy_id, strategy_query } = state.form
    const run = await api.postResearch('searches/', { project_id: projectId, source, query, limit, preview: true,
      ...(source === 'pubmed' && strategy_id && query.trim() === strategy_query ? { strategy_id } : {}) })
    if (disposed) return
    state.preview = run; state.detail = null; ++detailGeneration; state.page = 1
    notice('预览任务已提交，可在下方查看进度。'); await refresh(true)
  }) }
  function startFull() { return action(async () => {
    if (state.activeRun || !previewMatches.value || state.preview.status !== 'completed' || !state.preview.retrieved) return
    const { id, source, query } = state.preview
    await api.postResearch('searches/', { project_id: projectId, source, query, limit: 0, preview_id: id })
    if (disposed) return
    state.page = 1; notice('已提交完整获取；达到容量或时间预算时将保留部分结果。'); await refresh(true)
  }) }
  function cancel(id) { return action(async () => {
    const run = await api.postResearch(`searches/${id}/cancel/`, {})
    if (disposed) return
    upsert(run); notice('已停止获取，已保存记录保留。'); await refresh(true)
  }) }
  function retry(id) { return action(async () => {
    const run = await api.postResearch(`searches/${id}/retry/`, {})
    if (disposed) return
    state.page = 1
    if (isPreview(run)) state.preview = run
    notice('已创建新一轮检索，旧轮次和已保存记录保留。'); await refresh(true)
  }) }
  function download(id, format) { return action(async () => {
    await api.downloadResearch(`searches/${id}/export/?export_format=${format}`, `search-${id}.${format}`)
    notice('题录文件已下载。')
  }) }
  function handoff(run, confirmPartial = () => true) { return action(async () => {
    if (run.status === 'partial' && !confirmPartial()) return
    try {
      const result = await api.postResearch(`searches/${run.id}/export/`, { acknowledge_partial: run.status === 'partial' })
      if (disposed) return
      upsert({ ...run, screening_batch_id: result.batch_id, screening_batch_status: result.batch_status })
      notice(`${result.message} 导入批次 #${result.batch_id}`)
      return result
    } catch (cause) {
      const data = cause.response?.data
      if (!disposed && data?.batch_id) upsert({ ...run, screening_batch_id: data.batch_id, screening_batch_status: data.batch_status })
      throw cause
    }
  }) }
  function dispose() { disposed = true; ++generation; ++detailGeneration; clearTimeout(noticeTimer); stopSaving() }
  return { state, previewMatches, initialize, refresh, action, closeDetail, view, openPreview, startPreview, startFull, cancel, retry, download, handoff, selectPage, notice, clearNotice, dispose }
}
