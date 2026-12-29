import { afterEach, describe, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { createPinia, setActivePinia } from 'pinia'
import { useScreeningStore } from '../../store'
import { useProjectStore } from '@/features/projects/store'
import { useTaskStore } from '@/features/workflow/store'
import StepAiScreen from './StepAiScreen.vue'

const { api } = vi.hoisted(() => ({ api: {} }))
vi.mock('../../composables/useAiScreenController', () => ({ createAiScreenController: () => api }))

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

async function mountCompletedRun() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const s = useScreeningStore()
  const project = useProjectStore()
  const tasks = useTaskStore()
  project.currentProject = { id: 1 }
  s.criteriaList = ['排除动物研究']
  const run = { id: 10, project: 1, task_type: 'ai_screen', status: 'completed', progress_percentage: 100,
    config: { ai_models: ['old'], enable_thinking: true, screen_progress: { total_refs: 3, processed_refs: 3 } } }
  tasks.recentTasks = [run]
  s.latestAiScreenTask = run
  s.selectedAiModels = ['old']
  s.selectedAiModel = 'old'
  s.aiModelsList = [{ id: 'deepseek', name: 'DeepSeek', configured: true, sub_models: [{ id: 'old', name: '上轮模型', configured: true }, { id: 'new', name: '新模型', configured: true }] }]
  s.aiScreenStats = { included_count: 2, excluded_count: 1, conflict_count: 0 }
  s.totalRefs = 3
  vi.spyOn(tasks, 'fetchRecentTasks').mockResolvedValue()
  api.loadModels = vi.fn().mockResolvedValue({ data: [{ id: 'deepseek', name: 'DeepSeek', configured: true,
    sub_models: [{ id: 'old', name: '上轮模型', configured: true }, { id: 'new', name: '新模型', configured: true }] }] })
  api.loadStats = vi.fn().mockResolvedValue({ data: { total: 3, processed_count: 3, included_count: 2, excluded_count: 1, conflict_count: 0 } })
  api.loadInputs = vi.fn().mockResolvedValue({ data: { results: [], total: 0 } })
  api.loadResults = vi.fn().mockResolvedValue({ data: { results: [], total: 3 } })
  api.loadBalance = vi.fn().mockResolvedValue({ data: { balance: 10000 } })
  api.estimate = vi.fn().mockResolvedValue({ data: { estimated_credits: 5, sufficient: true } })
  api.clearResults = vi.fn().mockResolvedValue()
  api.createTask = vi.fn().mockResolvedValue({ data: { id: 11, project: 1, status: 'pending', config: { ai_models: ['new'] } } })
  api.loadTask = vi.fn().mockReturnValue(new Promise(() => {}))
  vi.stubGlobal('window', { confirm: vi.fn().mockReturnValue(false) })
  vi.stubGlobal('alert', vi.fn())
  let bindings
  const component = { ...StepAiScreen, setup(props, context) { bindings = StepAiScreen.setup(props, context); return bindings } }
  const app = createSSRApp(component).use(pinia)
  app.component('RouterLink', { template: '<a><slot /></a>' })
  const html = await renderToString(app)
  return { s, bindings, html }
}

describe('completed AI screening rerun', () => {
  it('opens configuration without clearing results and keeps old progress independent of draft models', async () => {
    const { s, bindings, html } = await mountCompletedRun()
    expect(html).not.toContain('class="ai-model-section"')
    bindings.beginRerun()
    expect(bindings.showConfiguration.value).toBe(true)
    expect(api.clearResults).not.toHaveBeenCalled()
    s.selectedAiModels = ['new']
    expect(bindings.resultModels.value.map(model => model.name)).toEqual(['上轮模型'])
    expect(bindings.hasConflict.value).toBe(false)
    bindings.cancelRerun()
    expect(s.selectedAiModels).toEqual(['old'])
    expect(bindings.showConfiguration.value).toBe(false)
    expect(api.createTask).not.toHaveBeenCalled()
  })

  it('requires confirmation and submits the chosen models only after approval', async () => {
    const { s, bindings } = await mountCompletedRun()
    bindings.beginRerun()
    // Wait for the asynchronous balance and whole-corpus estimate.
    for (let i = 0; i < 10; i++) await Promise.resolve()
    expect(api.estimate).toHaveBeenCalledWith(3, 'old', { enable_thinking: false })
    s.selectedAiModels = ['new']
    s.enableThinking = false
    await bindings.startScreening()
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('新模型'))
    expect(api.clearResults).not.toHaveBeenCalled()
    window.confirm.mockReturnValue(true)
    await bindings.startScreening()
    expect(api.clearResults).toHaveBeenCalledTimes(1)
    expect(api.createTask).toHaveBeenCalledWith(expect.objectContaining({
      config: expect.objectContaining({ ai_models: ['new'], enable_thinking: false }),
    }))
  })
  it('uses distinct expected and reserved values from the quote response', async () => {
    const { bindings } = await mountCompletedRun()
    api.estimate.mockResolvedValue({ data: { expected_credits: 18, reserve_credits: 20,
      estimated_credits: 20, sufficient: true, reservation_enabled: true,
      overage_policy: 'platform_covers_above_hold' } })
    bindings.beginRerun()
    await bindings.loadBilling()
    expect(bindings.billing.value.baseEstimated).toBe(18)
    expect(bindings.billing.value.estimated).toBe(20)
    expect(bindings.billing.value.overagePolicy).toBe('platform_covers_above_hold')
  })

})
