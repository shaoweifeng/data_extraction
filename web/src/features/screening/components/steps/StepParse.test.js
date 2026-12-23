import { afterEach, describe, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import { createPinia, setActivePinia } from 'pinia'
import { useScreeningStore } from '../../store'
import { useProjectStore } from '@/features/projects/store'
import { useTaskStore } from '@/features/workflow/store'
import * as imports from '../../api'
import * as workflow from '@/shared/api/workflow'
import StepParse from './StepParse.vue'
const nav = vi.hoisted(() => ({ route: {query:{import_batch:'17'}}, replace:vi.fn() }))
vi.mock('vue-router', () => ({useRoute:()=>nav.route,useRouter:()=>({replace:nav.replace})}))
vi.mock('../../api', () => ({fetchImportBatches:vi.fn(),fetchImportBatch:vi.fn()}))
vi.mock('@/shared/api/workflow', () => ({fetchFiles:vi.fn(),fetchTask:vi.fn()}))
afterEach(()=>{vi.useRealTimers();vi.clearAllMocks()})
async function setup(batch) {
  const pinia=createPinia();setActivePinia(pinia)
  const project=useProjectStore(),s=useScreeningStore(),tasks=useTaskStore()
  project.currentProject={id:1};project.fetchStages=vi.fn().mockResolvedValue()
  tasks.fetchRecentTasks=vi.fn().mockResolvedValue()
  imports.fetchImportBatches.mockResolvedValue({data:{results:[batch]}})
  workflow.fetchFiles.mockResolvedValue({data:[]})
  let b
  const component={...StepParse,setup(props,context){b=StepParse.setup(props,context);return b}}
  await renderToString(createSSRApp(component).use(pinia))
  return {b,s,project}
}
describe('screening import reattachment',()=>{
  it('resumes external batch polling and refreshes stages with a success result',async()=>{
    vi.useFakeTimers()
    const batch={id:17,display_number:1,status:'importing',operation:'add',task:{id:9}}
    const {b,s,project}=await setup(batch)
    workflow.fetchTask.mockResolvedValueOnce({data:{status:'running',config:{parse_progress:{current:50,total:100}}}}).mockResolvedValueOnce({data:{status:'completed'}})
    imports.fetchImportBatch.mockResolvedValueOnce({data:batch}).mockResolvedValueOnce({data:{...batch,status:'completed',accepted_count:42}})
    await b.initializeImports()
    expect(s.isParsing).toBe(true);expect(s.uploadPhase).toBe('parsing')
    expect(b.batchNumber(batch)).toBe(1)
    await vi.advanceTimersByTimeAsync(500)
    expect(s.isParsing).toBe(false);expect(s.uploadPhase).toBe('idle')
    expect(b.importFeedback.value.text).toContain('42')
    expect(project.fetchStages).toHaveBeenCalledWith(1)
  })
  it('does not report historical success after the imported sources were deleted',async()=>{
    const {b}=await setup({id:17,display_number:1,status:'completed',source_state:'removed',active_reference_count:0,operation:'add',accepted_count:4296,task:{id:9}})
    await b.initializeImports()
    expect(b.importFeedback.value.kind).toBe('error')
    expect(b.importFeedback.value.text).toContain('重新点击')
    expect(b.importFeedback.value.text).not.toContain('导入成功')
  })
  it('shows an already completed linked import without waiting for another upload',async()=>{
    const {b,s}=await setup({id:17,display_number:1,status:'completed',operation:'add',accepted_count:4296,task:{id:9}})
    await b.initializeImports()
    expect(b.importFeedback.value.text).toContain('4296')
    expect(s.uploadPhase).toBe('idle')
    expect(workflow.fetchTask).not.toHaveBeenCalled()
  })
})
