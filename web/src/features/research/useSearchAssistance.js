import { computed, ref } from 'vue'
import { getResearch, loadSearchBalance, loadSearchModels, postResearch } from './api'
import { readSession, writeSession } from './searchState'

// Keep uncertain requests across navigation. Reconciliation always replays the SAME key/body.
export function createSearchAssistance(projectId, userId, api = { getResearch, loadSearchBalance, loadSearchModels, postResearch }) {
  let disposed = false, pollTimer = null, wakePoll = null
  const wait = () => api.wait ? api.wait() : new Promise(resolve => { wakePoll = resolve; pollTimer = setTimeout(resolve, 1500) })
  function notifyTasks() {
    if (!disposed && typeof window !== 'undefined') window.dispatchEvent(new CustomEvent('app:tasks-changed', { detail: { projectId } }))
  }
  const key = `research-ai-v1:${userId}:${projectId}`
  const stored = readSession(key, {})
  const providers = ref([]), modelId = ref(stored.modelId || ''), balance = ref(null)
  const busy = ref(false), loading = ref(false), error = ref(''), billing = ref(stored.recovered?.result?.billing || null)
  const pending = ref(stored.pending || null), recovered = ref(stored.recovered || null)
  const modelList = computed(() => providers.value.flatMap(p => p.sub_models || []))
  const ready = computed(() => !!modelList.value.find(m => m.id === modelId.value && m.configured))
  const save = () => writeSession(key, { modelId: modelId.value, pending: pending.value, recovered: recovered.value })
  function select(id) { if (!busy.value && !pending.value) { modelId.value = id; save() } }
  async function refreshBalance() {
    try { balance.value = await api.loadSearchBalance() } catch { balance.value = null }
  }
  async function load() {
    loading.value = true; error.value = ''
    try {
      providers.value = await api.loadSearchModels()
      if (!ready.value) modelId.value = (modelList.value.find(m => m.is_default && m.configured) || modelList.value.find(m => m.configured))?.id || ''
      save()
      await refreshBalance()
    } catch { error.value = '模型列表读取失败，请重试。' }
    finally { loading.value = false }
  }
  async function call(path, payload, replay = false) {
    if (busy.value) throw Error('已有 AI 操作进行中，请稍候。')
    if (!replay && pending.value) throw Error('上一次 AI 请求结果尚未确认，请先点击“恢复上次结果”，避免重复扣费。')
    if (!replay && !ready.value) throw Error('请先选择已配置的 AI 模型。')
    const request = replay ? pending.value : {
      path, payload: JSON.parse(JSON.stringify({ ...payload, project_id: projectId, model_id: modelId.value })),
      id: globalThis.crypto?.randomUUID?.() || `search-${Date.now()}-${Math.random().toString(36).slice(2)}`,
    }
    if (!request) return null
    busy.value = true; error.value = ''; pending.value = request; save()
    try {
      let result = request.callId
        ? await api.getResearch(`ai-calls/${request.callId}/`)
        : await api.postResearch(request.path, request.payload, { headers: { 'Idempotency-Key': request.id } })
      notifyTasks()
      // The worker allows 180s generation plus settlement/recovery time.
      const deadline = Date.now() + 300000
      while (result?.call_id) {
        request.callId = result.call_id; pending.value = request; save()
        if (disposed || Date.now() >= deadline) throw Error('AI 任务仍在后台执行，请通过任务与日志查看进度或恢复上次结果。')
        await wait()
        if (disposed) throw Error('页面已离开，任务继续在后台执行。')
        result = await api.getResearch(`ai-calls/${request.callId}/`)
      }
      pending.value = null; billing.value = result.billing; recovered.value = { request, result }; save()
      return result
    } catch (cause) {
      const code = cause.response?.data?.code
      // A transport timeout says nothing about whether the server has finished billing.
      const data = cause.response?.data
      const knownBackendError = typeof data?.error === 'string' && typeof code === 'string'
        && (code.startsWith('search_') || ['invalid_input', 'insufficient_credits', 'storage_quota_exceeded'].includes(code))
      const rejectedBeforeCall = [400,401,402,403,404,410,413,429].includes(cause.response?.status)
        && (typeof data?.error === 'string' || typeof data?.detail === 'string')
      if ((knownBackendError || rejectedBeforeCall) && !['search_ai_in_progress', 'search_settlement_pending'].includes(code)) {
        pending.value = null; save()
      }
      error.value = cause.response?.data?.error || (/\p{Script=Han}/u.test(cause.message || '') ? cause.message : '连接中断，结果尚未确认；请恢复上次结果，不要重新生成。')
      throw cause
    } finally {
      busy.value = false
      if (!disposed) {
        await refreshBalance(); notifyTasks()
        if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent('app:balance-changed'))
      }
    }
  }
  async function recover() {
    try {
      const request = pending.value
      const result = await call(null, null, true)
      if (result) recovered.value = { request, result }
    } catch { /* The shared status bar shows the error and retains uncertain requests. */ }
  }
  function dispose() { disposed = true; clearTimeout(pollTimer); wakePoll?.() }
  return { providers, modelId, balance, busy, loading, error, billing, pending, recovered, ready, select, load, call, recover, dispose }
}
