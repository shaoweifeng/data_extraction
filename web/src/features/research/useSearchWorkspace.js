import { applyDateRange, normalizeDateRange } from './dateRange'
import { computed, reactive, watch } from 'vue'
import { getResearch, postResearch, downloadResearch, researchError } from './api'
import { active, isPreview, matchesPreview, readSession, writeSession } from './searchState'

export function createSearchWorkspace(projectId, userId, api = { getResearch, postResearch, downloadResearch }, options = {}) {
  const key = `research-workspace-v1:${userId}:${projectId}`
  const stored = readSession(key, {})
  const state = reactive({ historyScope: stored.historyScope === 'project' || (!stored.historyScope && options.projectHistory) ? 'project' : 'topic',
    topic_id: stored.topic_id || '', topic: typeof stored.topic === 'string' ? stored.topic : '', migrationSignature: stored.migrationSignature || '', summary: { completed_full: false, running: false }, step: [0, 1, 2].includes(stored.step) ? stored.step : options.projectHistory ? 1 : 0,
    form: { source: ['pubmed', 'europe_pmc'].includes(stored.form?.source) ? stored.form.source : 'pubmed',
      query: typeof stored.form?.query === 'string' ? stored.form.query : '', limit: [50, 100, 200].includes(stored.form?.limit) ? stored.form.limit : 50,
      date_range: stored.form?.date_range || {}, strategy_id: stored.form?.strategy_id, strategy_query: stored.form?.strategy_query },
    page: Number.isInteger(stored.page) && stored.page > 0 ? stored.page : 1, pages: 1,
    searches: [], activeRun: null, preview: null, detail: null, recordPage: 1,
    feedback: {}, busy: false, loading: false, error: '', notice: '', initialized: false })
  let noticeTarget = null
  let disposed = false, generation = 0, detailGeneration = 0, noticeTimer
  const stopSaving = watch(() => [state.historyScope, state.topic_id, state.topic, state.migrationSignature, state.step, state.form, state.page, state.preview?.id, state.detail?.id], () => {
    writeSession(key, { historyScope: state.historyScope, topic_id: state.topic_id, topic: state.topic, migrationSignature: state.migrationSignature, step: state.step, form: state.form, page: state.page, previewId: state.preview?.id, detailId: state.detail?.id })
  }, { deep: true })
  const effectiveQuery = computed(() => { try { return applyDateRange(state.form.query, state.form.date_range) } catch { return '' } })
  const previewMatches = computed(() => matchesPreview(state.preview, state.form))
  function clearNotice() { clearTimeout(noticeTimer); state.notice = '' }
  function notice(text) { if (disposed) return; if (noticeTarget !== null) { state.feedback[noticeTarget] = { kind: 'success', text }; return }; clearNotice(); state.notice = text; noticeTimer = setTimeout(clearNotice, 4500) }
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
      const topicFilter = state.historyScope === 'project' ? {}
        : state.topic_id ? { topic_id: state.topic_id } : state.topic ? { topic: state.topic } : {}
      let data
      try { data = await api.getResearch('searches/', { project_id: projectId, ...topicFilter, page: state.page, page_size: 10 }) }
      catch (cause) {
        if (state.page === 1 || cause.response?.status !== 400) throw cause
        if (disposed || token !== generation) return
        state.page = 1
        data = await api.getResearch('searches/', { project_id: projectId, ...topicFilter, page: 1, page_size: 10 })
      }
      if (disposed || token !== generation) return
      state.searches = data.items; state.pages = data.pages; state.activeRun = data.active_run || null; state.summary = data.summary || { completed_full: data.items.some(run => !isPreview(run) && run.status === 'completed' && run.retrieved > 0), running: data.items.some(run => active(run.status)) }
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
  async function action(fn, runId = null) {
    if (disposed || state.busy) return
    state.busy = true; state.error = ''; clearNotice(); noticeTarget = runId
    if (runId !== null) state.feedback[runId] = { kind: 'pending', text: '正在处理，请稍候…' }
    try { return await fn() }
    catch (cause) { if (!disposed) { const text = await researchError(cause); if (runId !== null) state.feedback[runId] = { kind: 'error', text }; else state.error = text } }
    finally { noticeTarget = null; if (!disposed) { state.busy = false; if (runId !== null && state.feedback[runId]?.kind === 'pending') delete state.feedback[runId] } }
  }
  async function initialize() {
    await refresh()
    if (disposed || !state.initialized) return
    try {
      // Stored IDs are re-authorized by the backend; no cached bibliography is trusted.
      if (stored.previewId) {
        const preview = await api.getResearch(`searches/${stored.previewId}/`)
        if (disposed) return
        if (matchesTopic(preview)) state.preview = preview
      }
      if (disposed) return
      if (stored.detailId) { const detail = await loadDetail(stored.detailId); if (detail && !matchesTopic(detail)) closeDetail() }
      if (!disposed && state.activeRun && matchesTopic(state.activeRun)) {
        state.step = 1
        if (isPreview(state.activeRun) && !state.preview) {
          state.preview = state.activeRun
          state.form = { source: state.preview.source, query: state.preview.query, limit: state.preview.limit, strategy_id: state.preview.strategy_snapshot?.strategy_id, strategy_query: state.preview.query }
        }
      }
    } catch { if (!disposed) notice('之前查看的记录暂不可用，可从检索历史重新选择。') }
  }
  function selectPage(page) { state.page = page; return refresh() }
  function setHistoryScope(scope) {
    state.historyScope = scope === 'project' ? 'project' : 'topic'
    state.page = 1
    return refresh()
  }
  function closeDetail() { ++detailGeneration; state.detail = null }
  function view(id, page = 1) { return action(() => loadDetail(id, page), id) }
  function openPreview(run) {
    state.preview = run; state.form = { source: run.source, query: run.strategy_snapshot?.input_query || run.strategy_snapshot?.snapshot?.query_without_dates || run.query, date_range: run.strategy_snapshot?.date_range || run.strategy_snapshot?.snapshot?.date_range || {}, limit: run.limit, strategy_id: run.strategy_snapshot?.strategy_id, strategy_query: run.query }
    return view(run.id)
  }
  function startPreview() { return action(async () => {
    if (state.activeRun) throw Error('当前项目已有检索运行，请先等待或停止。')
    const { source, query, limit, strategy_id, strategy_query } = state.form
    const dates = normalizeDateRange(state.form.date_range)
    const effective = applyDateRange(query, dates)
    const run = await api.postResearch('searches/', { project_id: projectId, topic: state.topic, ...(state.topic_id ? {topic_id: state.topic_id} : {}), source, query, limit, preview: true, ...(Object.keys(dates).length ? {date_range:dates} : {}),
      ...(source === 'pubmed' && strategy_id && effective === strategy_query ? { strategy_id } : {}) })
    if (disposed) return
    state.preview = run; state.detail = null; ++detailGeneration; state.page = 1
    notice('预览任务已提交，可在下方查看进度。'); await refresh(true)
  }) }
  function startFull(selectedPreview) { return action(async () => {
    const preview = selectedPreview || state.preview
    if (!selectedPreview && !previewMatches.value) return
    if (state.activeRun || !preview || preview.status !== 'completed' || !preview.retrieved) return
    const { id, source, query } = preview
    await api.postResearch('searches/', { project_id: projectId, source, query, limit: 0, preview_id: id })
    if (disposed) return
    state.page = 1; notice('已提交完整获取；达到容量或时间预算时将保留部分结果。'); await refresh(true)
  }, selectedPreview?.id || state.preview?.id || null) }
  function cancel(id) { return action(async () => {
    const run = await api.postResearch(`searches/${id}/cancel/`, {})
    if (disposed) return
    upsert(run); notice('已停止获取，已保存记录保留。'); await refresh(true)
  }, id) }
  function retry(id) { return action(async () => {
    const run = await api.postResearch(`searches/${id}/retry/`, {})
    if (disposed) return
    state.page = 1
    if (isPreview(run)) state.preview = run
    notice('已创建新一轮检索，旧轮次和已保存记录保留。'); await refresh(true)
  }, id) }
  function download(id, format) { return action(async () => {
    await api.downloadResearch(`searches/${id}/export/?export_format=${format}`, `search-${(state.searches.find(run => run.id === id) || state.detail)?.display_number || 1}.${format}`)
    notice(`${format.toUpperCase()} 文件已生成，已交给浏览器下载。`)
  }, id) }
  function handoff(run, confirmPartial = () => true) { return action(async () => {
    if (run.status === 'partial' && !confirmPartial()) return
    try {
      const result = await api.postResearch(`searches/${run.id}/export/`, { acknowledge_partial: run.status === 'partial' })
      if (disposed) return
      upsert({ ...run, screening_batch_id: result.batch_id, screening_batch_status: result.batch_status, screening_import_state: result.batch_status === 'completed' ? 'active' : 'pending' })
      notice(result.message || '题录已转入文献初筛。')
      return result
    } catch (cause) {
      const data = cause.response?.data
      if (!disposed && data?.batch_id) upsert({ ...run, screening_batch_id: data.batch_id, screening_batch_status: data.batch_status })
      throw cause
    }
  }, run.id) }
  const runTopic = run => run.topic ?? run.strategy_snapshot?.topic ?? run.strategy_snapshot?.snapshot?.topic ?? ''
  const matchesTopic = run => state.topic_id ? run.topic_id === state.topic_id : runTopic(run) === state.topic
  function setTopic(selection) {
    const topic = (typeof selection === 'string' ? selection : selection.topic).trim()
    const topicId = typeof selection === 'string' ? '' : selection.topic_id || ''
    if (state.topic === topic && state.topic_id === topicId) return
    ++generation; ++detailGeneration
    state.feedback = {}; state.topic_id = topicId; state.topic = topic; state.migrationSignature = ''; state.step = state.historyScope === 'project' ? 1 : 0
    state.form = { source: 'pubmed', query: '', limit: 50 }
    state.preview = null; state.detail = null; state.searches = []; state.page = 1; state.pages = 1
    state.summary = { completed_full: false, running: false }; clearNotice(); state.error = ''
    return refresh(true)
  }
  function completeMigration(signature) { state.migrationSignature = signature }
  function dispose() { disposed = true; ++generation; ++detailGeneration; clearTimeout(noticeTimer); stopSaving() }
  return { state, effectiveQuery, setTopic, setHistoryScope, completeMigration, previewMatches, initialize, refresh, action, closeDetail, view, openPreview, startPreview, startFull, cancel, retry, download, handoff, selectPage, notice, clearNotice, dismissFeedback: id => { delete state.feedback[id] }, dispose }
}
