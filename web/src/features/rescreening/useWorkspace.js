import { reactive } from 'vue'
import * as defaultApi from './api'
import { emptyPage, errorMessage, toggleSelection, stepNumber } from './state'

const ACTIVE_IMPORTS = ['uploaded', 'importing', 'cancelling', 'ready']

/** Project generation + per-resource epochs discard out-of-order responses. */
export function createRescreenWorkspace(api = defaultApi) {
  const state = reactive({
    projectId: null,
    info: null,
    loading: false,
    working: false,
    error: '',
    notice: '',
    refs: emptyPage(),
    imports: emptyPage(),
    assets: emptyPage(),
    lookups: emptyPage(),
    lookupItems: emptyPage(),
    runs: emptyPage(),
    runItems: emptyPage(),
    history: emptyPage(),
    exports: emptyPage(),
    selected: [],
    selectingAll: false,
    detail: null,
    aiDetail: null,
    run: null,
    runId: null,
    lookupId: null,
    lookupReferenceId: null,
    source: null,
    screeningImport: null,
    models: [],
    estimate: null,
    uploadProgress: null,
    uploadSession: null,
    filters: { q: '', status: '' },
    step: 1,
  })
  let generation = 0
  const epochs = {}
  let timer = null
  let noticeTimer = null
  let disposed = false
  const keys = new Map()
  function clearNotice() {
    clearTimeout(noticeTimer)
    noticeTimer = null
    state.notice = ''
  }
  function showNotice(message) {
    clearNotice()
    if (!message) return
    state.notice = message
    noticeTimer = setTimeout(clearNotice, 4000)
  }
  function stopPolling() {
    clearTimeout(timer)
    timer = null
  }
  function dispose() {
    disposed = true
    generation++
    stopPolling()
    clearNotice()
  }
  async function resource(name, fetcher) {
    const stamp = generation
    const epoch = (epochs[name] = (epochs[name] || 0) + 1)
    let value
    try { value = await fetcher() } catch (error) {
      if (disposed || stamp !== generation || epoch !== epochs[name]) return null
      throw error
    }
    if (disposed || stamp !== generation || epoch !== epochs[name]) return null
    state[name] = value
    return value
  }
  async function initialize(projectId, requestedStep = 1) {
    stopPolling()
    clearNotice()
    keys.clear()
    generation++
    disposed = false
    Object.assign(state, {
      projectId,
      info: null,
      loading: true,
      error: '',
      notice: '',
      selected: [],
      selectingAll: false,
      detail: null,
      aiDetail: null,
      run: null,
      runId: null,
      lookupId: null,
    lookupReferenceId: null,
      source: null,
      screeningImport: null,
      estimate: null,
      working: false,
      uploadProgress: null,
      uploadSession: null,
      filters: { q: '', status: '' },
      step: 1,
      dirty: false,
      promptDirty: false,
      reviewDirty: false,
    })
    for (const key of [
      'refs',
      'imports',
      'assets',
      'lookups',
      'lookupItems',
      'runs',
      'runItems',
      'history',
      'exports',
    ])
      state[key] = emptyPage()
    const stamp = generation
    try {
      await resource('info', () => api.workspace(projectId))
      if (stamp !== generation || disposed) return
      state.step = stepNumber(requestedStep, state.info)
      if (state.step === 4) state.filters.status = 'ai_pending'
      await Promise.all([
        loadReferences(1),
        resource('models', () => api.models()),
      ])
      if (stamp !== generation || disposed) return
      await loadRun(state.info.active_run_id || state.info.latest_run_id)
    } catch (error) {
      if (stamp === generation && !disposed) state.error = errorMessage(error)
    } finally {
      if (stamp === generation && !disposed) {
        state.loading = false
        schedule()
      }
    }
  }
  const loadReferences = (
    page = state.refs.page,
    size = state.refs.page_size,
  ) =>
    resource('refs', () =>
      api.references(state.projectId, {
        ...state.filters,
        page,
        page_size: size,
      }),
    )
  const loadImports = async (
    page = state.imports.page,
    size = state.imports.page_size,
  ) => {
    const result = await resource('imports', () =>
      api.imports(state.projectId, { page, page_size: size }),
    )
    if (result && !state.screeningImport) {
      const pending = result.items.find(
        (batch) => batch.source_type === 'screening' && ACTIVE_IMPORTS.includes(batch.status),
      )
      if (pending) {
        trackScreeningImport(pending, false)
        schedule()
      }
    }
    return result
  }
  const loadAssets = (
    page = state.assets.page,
    size = state.assets.page_size,
  ) =>
    resource('assets', () =>
      api.assets(state.projectId, { page, page_size: size }),
    )
  const loadLookups = (
    page = state.lookups.page,
    size = state.lookups.page_size,
  ) =>
    resource('lookups', () =>
      api.lookups(state.projectId, { batches_only: 1, page, page_size: size, reference_id: state.lookupReferenceId || undefined }),
    )
  const loadRuns = (page = state.runs.page, size = state.runs.page_size) =>
    resource('runs', () => api.runs(state.projectId, { page, page_size: size }))
  const loadExports = (page = state.exports.page, size = state.exports.page_size) =>
    resource('exports', () => api.exports(state.projectId, { page, page_size: size }))
  const loadRunItems = (
    page = state.runItems.page,
    size = state.runItems.page_size,
  ) =>
    state.runId
      ? resource('runItems', () =>
          api.runItems(state.runId, { page, page_size: size }),
        )
      : Promise.resolve()
  async function loadRun(id) {
    state.runId = id || null
    epochs.run = (epochs.run || 0) + 1
    if (!id) {
      state.run = null
      state.runItems = emptyPage()
      return
    }
    await resource('run', () => api.run(id))
    if (state.runId === id) await loadRunItems(1)
  }
  async function loadLookup(id, page = 1, size = 50) {
    state.lookupId = id
    return resource('lookupItems', () =>
      api.lookupItems(id, { page, page_size: size, reference_id: state.lookupReferenceId || undefined }),
    )
  }
  function clearReference() {
    for (const key of ['detail', 'aiDetail', 'history'])
      epochs[key] = (epochs[key] || 0) + 1
    state.detail = null
    state.aiDetail = null
    state.history = emptyPage()
  }
  async function selectReference(id) {
    clearReference()
    const detail = await resource('detail', () => api.review(id))
    if (detail?.suggestion_id)
      await resource('aiDetail', () => api.item(detail.suggestion_id))
    return detail
  }
  const loadHistory = (page = 1, size = 50) =>
    state.detail
      ? resource('history', () =>
          api.history(state.detail.id, { page, page_size: size }),
        )
      : Promise.resolve()
  function screeningImportPending() {
    return ACTIVE_IMPORTS.includes(state.screeningImport?.status)
  }
  function trackScreeningImport(batch, notify = true) {
    epochs.screeningImport = (epochs.screeningImport || 0) + 1
    epochs.source = (epochs.source || 0) + 1
    state.screeningImport = batch
    state.source = null
    if (!notify) return
    if (batch.status === 'completed') {
      state.error = ''
      showNotice(`从初筛成功导入 ${batch.accepted_count} 篇文献。`)
    } else if (batch.status === 'failed') {
      clearNotice()
      state.error = `从初筛导入失败：${batch.error || '请在导入记录中查看详情并重试。'}`
    } else if (batch.status === 'cancelled') {
      clearNotice()
      state.error = '从初筛导入已取消，本批文献未导入。'
    }
  }
  async function refreshScreeningImport() {
    if (!screeningImportPending()) return
    const batch = await resource('screeningImport', () =>
      api.importDetail(state.screeningImport.id),
    )
    if (batch) trackScreeningImport(batch)
  }
  async function previewScreeningImport() {
    if (state.working || screeningImportPending()) return null
    state.error = ''
    return read(() => resource('source', () => api.preview(state.projectId)))
  }
  async function importScreening() {
    const source = state.source
    if (!source?.new_count || source.changed_count || screeningImportPending()) return null
    const projectId = state.projectId
    const revision = state.info.revision
    return action(async () => {
      const stamp = generation
      const batch = await keyed('import-screening', source.fingerprint, (key) =>
        api.importScreening(projectId, source.fingerprint, key, revision),
      )
      if (stamp === generation && !disposed) {
        trackScreeningImport(batch)
        if (screeningImportPending()) showNotice('导入任务已提交，正在后台处理。')
      }
      return batch
    })
  }
  async function importAction(id, operation) {
    return action(async () => {
      const stamp = generation
      const batch = await api.importAction(id, operation)
      if (stamp === generation && !disposed && batch.source_type === 'screening')
        trackScreeningImport(batch)
      return batch
    })
  }
  async function refresh() {
    const stamp = generation
    const projectId = state.projectId
    // Read this batch before the workspace/list, so completion is followed by
    // a fresh published count even if it finished between two polling reads.
    await refreshScreeningImport()
    await refreshUpload()
    if (stamp !== generation || disposed) return
    await resource('info', () => api.workspace(projectId))
    if (stamp !== generation || disposed) return
    await Promise.all([
      loadReferences(),
      ...(state.step === 1 ? [loadImports()] : []),
      ...(state.step === 2 ? [loadAssets(), loadLookups()] : []),
      ...(state.step === 4 ? [loadRuns()] : []),
      ...(state.step === 6 ? [loadExports()] : []),
    ])
    if (stamp !== generation || disposed) return
    if (!state.runId && state.info.latest_run_id)
      await loadRun(state.info.latest_run_id)
    else if (state.runId) {
      await resource('run', () => api.run(state.runId))
      if (stamp === generation && !disposed) await loadRunItems()
    }
    if (state.lookupId)
      await loadLookup(
        state.lookupId,
        state.lookupItems.page,
        state.lookupItems.page_size,
      )
  }
  function schedule() {
    stopPolling()
    const stamp = generation
    if (!disposed && (state.info?.poll_required || screeningImportPending() || state.uploadSession?.phase === 'processing'))
      timer = setTimeout(async () => {
        try {
          await refresh()
        } catch (error) {
          if (stamp === generation && !disposed)
            state.error = errorMessage(error)
        } finally {
          if (stamp === generation && !disposed) schedule()
        }
      }, 2500)
  }
  async function action(callback, message = '', refreshAfter = true) {
    if (state.working) return null
    state.working = true
    state.error = ''
    clearNotice()
    const stamp = generation
    try {
      const result = await callback()
      if (stamp !== generation || disposed) return null
      if (message) showNotice(message)
      if (refreshAfter) await refresh()
      return result
    } catch (error) {
      if (stamp === generation && !disposed) state.error = errorMessage(error)
      return null
    } finally {
      if (stamp === generation && !disposed) {
        state.working = false
        schedule()
      }
    }
  }
  async function keyed(name, payload, callback) {
    const fingerprint = JSON.stringify([state.projectId, name, payload])
    if (!keys.has(fingerprint))
      keys.set(
        fingerprint,
        globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`,
      )
    const result = await callback(keys.get(fingerprint))
    keys.delete(fingerprint)
    return result
  }
  async function upload(files, pdf, createReferences) {
    if (state.working || !files.length) return null
    const projectId = state.projectId
    const stamp = generation
    const session = {
      phase: 'transferring', pdf, files: files.map(file => ({ name: file.name, size: file.size })),
      bytes: files.reduce((sum, file) => sum + file.size, 0), assets: [], batchId: null, message: '',
    }
    state.uploadProgress = 0
    state.uploadSession = session
    const result = await action(async () => {
      const response = await keyed('upload', [pdf, createReferences, files.map(file => [file.name, file.size, file.lastModified])], key =>
        api.upload(projectId, files, pdf, createReferences, key, value => {
          if (stamp === generation && state.projectId === projectId) state.uploadProgress = value
        }, state.info.revision),
      )
      if (stamp !== generation || disposed) return response
      state.uploadProgress = 100
      Object.assign(state.uploadSession, { phase: 'processing', assets: response.assets || [],
        batchId: pdf ? null : response.id, message: pdf ? '正在校验并提取 PDF 全文' : '正在解析题录，完成后更新文献列表' })
      return response
    })
    if (stamp !== generation || disposed) return result
    if (!result && state.uploadSession.phase === 'transferring') Object.assign(state.uploadSession, { phase: 'failed', message: state.error || '上传未完成，请重试。' })
    if (result && state.step !== 1) showNotice('上传已接收，正在后台处理。')
    schedule()
    return result
  }
  async function refreshUpload() {
    const session = state.uploadSession
    if (session?.phase !== 'processing') return
    const stamp = generation
    if (session.pdf) {
      // One bounded page normally covers a request (at most 20 PDFs). Fetch
      // older missing assets individually instead of silently dropping them.
      const listed = await api.assets(state.projectId, { page: 1, page_size: 200 })
      const byId = new Map(listed.items.map(asset => [asset.id, asset]))
      const rows = []
      for (const original of session.assets) {
        if (['ready', 'failed', 'rejected'].includes(original.status)) rows.push(original)
        else rows.push(byId.get(original.id) || await api.assetDetail(original.id))
      }
      if (stamp !== generation || disposed || state.uploadSession !== session) return
      session.assets = rows
      const done = rows.filter(asset => ['ready', 'failed', 'rejected'].includes(asset.status)).length
      const failed = rows.filter(asset => ['failed', 'rejected'].includes(asset.status)).length
      session.message = `已处理 ${done} / ${rows.length} 个 PDF${failed ? `，${failed} 个未通过，请查看文件详情` : ''}`
      if (rows.length && done === rows.length) session.phase = failed ? 'failed' : 'completed'
    } else if (session.batchId) {
      const batch = await api.importDetail(session.batchId)
      if (stamp !== generation || disposed || state.uploadSession !== session) return
      if (batch.status === 'completed') {
        session.phase = 'completed'
        session.message = `成功导入 ${batch.accepted_count} 篇文献`
      } else if (['failed', 'cancelled'].includes(batch.status)) {
        session.phase = 'failed'
        session.message = batch.error || '本批导入未完成，请查看导入记录。'
      }
    }
  }
  async function estimate(payload) {
    state.estimate = null
    return action(
      () => resource('estimate', () => api.estimate(state.projectId, payload)),
      '',
      false,
    )
  }
  async function start(payload) {
    return action(async () => {
      const stamp = generation
      const result = await keyed('start', payload, (key) =>
        api.start(state.projectId, payload, key),
      )
      if (stamp === generation && !disposed) await loadRun(result.id)
      return result
    }, '任务已创建，可离开页面，返回后继续查看。')
  }
  function toggle(id) {
    state.selected = toggleSelection(
      state.selected,
      id,
      selectionLimit(),
    )
    state.estimate = null
  }
  function selectPage(readyOnly = false) {
    const ids = state.refs.items
      .filter((row) => !readyOnly || row.ai_ready)
      .map((row) => row.id)
    state.selected = [...new Set([...state.selected, ...ids])].slice(
      0,
      selectionLimit(),
    )
    state.estimate = null
  }
  function selectionLimit() { return state.step === 4 ? state.info?.capabilities.max_run || 1000 : Infinity }
  async function selectAll() {
    if (state.selectingAll || state.working) return
    const stamp = generation
    const filters = JSON.stringify(state.filters)
    state.selectingAll = true
    try {
      await read(async () => {
        const ids = await api.referenceIds(state.projectId, { ...state.filters })
        if (stamp !== generation || disposed || filters !== JSON.stringify(state.filters)) return
        const selected = new Set(state.selected)
        if (ids.length && ids.every(id => selected.has(id))) {
          const matching = new Set(ids)
          state.selected = state.selected.filter(id => !matching.has(id))
        } else {
          state.selected = [...new Set([...state.selected, ...ids])]
        }
        state.estimate = null
      })
    } finally {
      if (stamp === generation && !disposed) state.selectingAll = false
    }
  }
  async function read(callback) {
    const stamp = generation
    try {
      const value = await callback()
      return stamp === generation && !disposed ? value : null
    } catch (error) {
      if (stamp === generation && !disposed) state.error = errorMessage(error)
      return null
    }
  }
  return {
    state,
    api,
    initialize,
    dispose,
    clearNotice,
    action,
    read,
    refresh,
    keyed,
    upload,
    estimate,
    start,
    toggle,
    selectPage,
    selectAll,
    loadReferences,
    loadExports,
    loadImports,
    screeningImportPending,
    previewScreeningImport,
    importScreening,
    importAction,
    loadAssets,
    loadLookups,
    loadRuns,
    loadRun,
    loadRunItems,
    loadLookup,
    selectReference,
    clearReference,
    loadHistory,
    schedule,
    stopPolling,
  }
}
