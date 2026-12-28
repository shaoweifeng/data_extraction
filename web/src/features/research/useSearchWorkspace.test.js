import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { createSearchWorkspace } from './useSearchWorkspace'
import { createSearchAssistance } from './useSearchAssistance'
import { progressTarget, matchesPreview, retryable } from './searchState'
const deferred = () => { let resolve; const promise = new Promise(yes => { resolve = yes }); return { promise, resolve } }
const run = (id, status = 'completed', extra = {}) => ({ id, status, source:'pubmed', query:'asthma', limit:0, total:120, retrieved:100, provenance:{}, ...extra })
const page = (items = [], active_run = null) => ({ items, page:1, pages:1, total:items.length, active_run })
const detail = value => ({ ...value, records:page([{ id:10, title:'Article' }]) })
let storage
beforeEach(() => { storage = new Map(); vi.stubGlobal('sessionStorage', { getItem:key => storage.get(key), setItem:(key,value) => storage.set(key,value) }) })
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })
function api() { return { getResearch:vi.fn(async path => path === 'searches/' ? page() : detail(run(Number(path.split('/')[1])))), postResearch:vi.fn(), downloadResearch:vi.fn() } }

describe('search workspace state and lifecycle', () => {
  it('submits and restores publication dates with a historical preview',async()=>{
    const a=api(),ws=createSearchWorkspace(1,8,a)
    ws.state.form={source:'pubmed',query:'asthma',limit:50,date_range:{from:'2020-01-01'}}
    a.postResearch.mockResolvedValue(run(7,'pending'))
    await ws.startPreview()
    expect(a.postResearch).toHaveBeenCalledWith('searches/',expect.objectContaining({query:'asthma',date_range:{from:'2020-01-01'}}))
    const historical=run(9,'completed',{limit:50,provenance:{purpose:'preview'},strategy_snapshot:{input_query:'asthma',date_range:{from:'2020-01-01'}}})
    await ws.openPreview(historical)
    expect(ws.state.form.query).toBe('asthma')
    expect(ws.state.form.date_range).toEqual({from:'2020-01-01'})
    ws.dispose()
  })

  it('keeps download success and handoff failure inside the affected record', async () => {
    const a=api(), ws=createSearchWorkspace(1,8,a)
    await ws.download(7,'nbib')
    expect(ws.state.feedback[7].kind).toBe('success')
    expect(ws.state.feedback[7].text).toContain('NBIB')
    expect(ws.state.notice).toBe('')
    a.postResearch.mockRejectedValue(new Error('导入失败'))
    await ws.handoff(run(8))
    expect(ws.state.feedback[8]).toEqual({kind:'error',text:'导入失败'})
    expect(ws.state.error).toBe('')
    expect(ws.state.feedback[7].kind).toBe('success')
    ws.dismissFeedback(7); expect(ws.state.feedback[7]).toBeUndefined()
    ws.dispose()
  })
  it('fetches the selected historical preview rather than the current form query', async () => {
    const a=api(), ws=createSearchWorkspace(1,8,a)
    ws.state.form.query='different query'
    const preview=run(99,'completed',{limit:50,query:'selected query',provenance:{purpose:'preview'}})
    await ws.startFull(preview)
    expect(a.postResearch).toHaveBeenCalledWith('searches/',expect.objectContaining({preview_id:99,query:'selected query',limit:0}))
    ws.dispose()
  })
  it('switches same-name topics using identity and clears the previous results', async () => {
    const a=api(), ws=createSearchWorkspace(1,8,a)
    await ws.setTopic({topic:'same name',topic_id:'first'})
    ws.state.preview=run(9); ws.state.form.query='old query'
    await ws.setTopic({topic:'same name',topic_id:'second'})
    expect(a.getResearch).toHaveBeenLastCalledWith('searches/',expect.objectContaining({topic_id:'second'}))
    expect(ws.state.preview).toBeNull()
    expect(ws.state.form.query).toBe('')
    ws.dispose()
  })
  it('switches topic-local results without deleting history or cancelling another topic task', async () => {
    const a=api(), old=run(91,'running',{topic:'A',display_number:1})
    a.getResearch.mockImplementation(async (_path, params) => ({ ...page(params.topic === 'A' ? [old] : [], old), summary:{completed_full:false,running:params.topic === 'A'} }))
    const ws=createSearchWorkspace(1,8,a)
    await ws.setTopic('A')
    ws.state.preview=old; ws.state.detail=detail(old); ws.state.form.query='old query'
    ws.completeMigration('old-signature')
    await ws.setTopic('B')
    expect(a.getResearch).toHaveBeenLastCalledWith('searches/',expect.objectContaining({topic:'B',page:1}))
    expect(ws.state.searches).toEqual([])
    expect(ws.state.preview).toBeNull(); expect(ws.state.detail).toBeNull()
    expect(ws.state.form.query).toBe(''); expect(ws.state.migrationSignature).toBe('')
    expect(ws.state.activeRun.id).toBe(91)
    expect(a.postResearch).not.toHaveBeenCalled()
    await ws.setTopic('A')
    expect(ws.state.searches[0].id).toBe(91)
    ws.dispose()
  })
  it('persists topic and copied-migration completion with the existing workspace session', async () => {
    const a=api(), ws=createSearchWorkspace(1,8,a)
    await ws.setTopic('topic B'); ws.completeMigration('topic B/query')
    await nextTick(); ws.dispose()
    const restored=createSearchWorkspace(1,8,a)
    expect(restored.state.topic).toBe('topic B')
    expect(restored.state.migrationSignature).toBe('topic B/query')
    await restored.initialize()
    expect(a.getResearch).toHaveBeenLastCalledWith('searches/',expect.objectContaining({topic:'topic B'}))
    restored.dispose()
  })
  it('restores step, query and detail per account/project and re-fetches authorized results', async () => {
    const a=api(), ws=createSearchWorkspace(1,8,a)
    await ws.initialize(); ws.state.step=1; ws.state.form.query='a changed query'; await ws.view(9); await nextTick(); ws.dispose()
    const restored=createSearchWorkspace(1,8,a); await restored.initialize()
    expect(restored.state.form.query).toBe('a changed query'); expect(restored.state.step).toBe(1); expect(restored.state.detail.id).toBe(9)
    expect(createSearchWorkspace(2,8,a).state.form.query).toBe(''); expect(createSearchWorkspace(1,9,a).state.form.query).toBe('')
    restored.dispose()
  })
  it('recovers active runs even while looking at another history page', async () => {
    const a=api(); a.getResearch.mockResolvedValue({ ...page([run(1)],run(21,'running')), page:2, pages:3 })
    const ws=createSearchWorkspace(1,8,a); ws.state.page=2; await ws.initialize()
    expect(ws.state.activeRun.id).toBe(21); expect(ws.state.step).toBe(1)
    await ws.startPreview(); expect(a.postResearch).not.toHaveBeenCalled(); expect(ws.state.error).toContain('已有检索')
    ws.dispose()
  })
  it('keeps the designed strategy snapshot attached only while query and source match', async () => {
    const a=api(), ws=createSearchWorkspace(1,8,a); await ws.initialize()
    ws.state.form={source:'pubmed',query:'asthma',limit:50,strategy_id:12,strategy_query:'asthma'}
    a.postResearch.mockResolvedValue(run(1,'completed',{limit:50,provenance:{purpose:'preview'}}))
    await ws.startPreview()
    expect(a.postResearch.mock.calls[0][1].strategy_id).toBe(12)
    ws.state.form.query='cancer'; await ws.startPreview()
    expect(a.postResearch.mock.calls[1][1]).not.toHaveProperty('strategy_id')
    ws.state.form.source='europe_pmc'; ws.state.form.query='asthma'; await ws.startPreview()
    expect(a.postResearch.mock.calls[2][1]).not.toHaveProperty('strategy_id')
    ws.dispose()
  })
  it('blocks double submissions and preserves a failed request error without dropping records', async () => {
    const a=api(), slow=deferred(), ws=createSearchWorkspace(1,8,a); await ws.initialize()
    a.postResearch.mockReturnValue(slow.promise)
    const first=ws.startPreview(); await ws.startPreview(); expect(a.postResearch).toHaveBeenCalledTimes(1)
    slow.resolve(run(22,'pending',{limit:50,provenance:{purpose:'preview'}})); await first
    expect(ws.state.preview.id).toBe(22)
    a.postResearch.mockRejectedValue({response:{status:503,data:{error:'broker unavailable'}}})
    await ws.retry(22); expect(ws.state.feedback[22].text).toBe('broker unavailable'); expect(ws.state.preview.id).toBe(22)
    ws.dispose()
  })
  it('does not replace detail with late requests after close, a newer selection or unmount', async () => {
    const a=api(), slow=deferred(), ws=createSearchWorkspace(1,8,a)
    a.getResearch.mockReturnValue(slow.promise)
    const opening=ws.view(11); ws.closeDetail(); slow.resolve(detail(run(11))); await opening
    expect(ws.state.detail).toBeNull()
    const other=deferred(); a.getResearch.mockReturnValue(other.promise)
    const loading=ws.refresh(); ws.dispose(); other.resolve(page([run(3)])); await loading
    expect(ws.state.searches).toEqual([])
  })
  it('keeps partial handoff confirmation, duplicate-safe batch identity and failure link', async () => {
    const a=api(), ws=createSearchWorkspace(1,8,a), partial=run(4,'partial')
    ws.state.searches=[partial]
    await ws.handoff(partial,()=>false); expect(a.postResearch).not.toHaveBeenCalled()
    a.postResearch.mockRejectedValue({response:{status:503,data:{error:'parse failed',batch_id:32,batch_status:'failed'}}})
    await ws.handoff(partial,()=>true)
    expect(a.postResearch).toHaveBeenCalledWith('searches/4/export/',{acknowledge_partial:true})
    expect(ws.state.searches[0].screening_batch_id).toBe(32); expect(ws.state.feedback[4].text).toBe('parse failed')
    ws.dispose()
  })
  it('dismisses success messages, preserves errors and stops timers on disposal', async () => {
    vi.useFakeTimers(); const ws=createSearchWorkspace(1,8,api())
    ws.state.error='keep'; ws.notice('saved'); await vi.advanceTimersByTimeAsync(4500)
    expect(ws.state.notice).toBe(''); expect(ws.state.error).toBe('keep')
    ws.notice('next'); ws.dispose(); expect(vi.getTimerCount()).toBe(0)
  })
  it('distinguishes preview ranges, bounded progress and terminal retry states', () => {
    expect(progressTarget(run(1,'running',{total:50000,limits_snapshot:{max_records:10000}}))).toBe(10000)
    expect(progressTarget(run(1,'running',{total:5,limit:50}))).toBe(5)
    expect(matchesPreview(run(1,'completed',{limit:50,provenance:{purpose:'preview'}}),{source:'pubmed',query:'asthma ',limit:50})).toBe(true)
    expect(matchesPreview(run(1),{source:'pubmed',query:'asthma',limit:50})).toBe(false)
    expect(retryable(run(1,'running'))).toBe(false); expect(retryable(run(1,'expired'))).toBe(true)
  })
})

function aiApi() { return {loadSearchModels:vi.fn(async()=>[{id:'p',sub_models:[{id:'model-1',configured:true,is_default:true}]}]),loadSearchBalance:vi.fn(async()=>({balance:99})),postResearch:vi.fn()} }
describe('metered search assistance', () => {
  it('polls while waiting for a slot without resubmitting the AI operation', async () => {
    const a = aiApi(), ai = createSearchAssistance(1, 19, a)
    await ai.load()
    a.wait = vi.fn(async () => {})
    a.postResearch.mockResolvedValue({ call_id: 42, status: 'pending' })
    a.getResearch = vi.fn().mockResolvedValueOnce({ call_id: 42, status: 'pending' })
      .mockResolvedValueOnce({ annotations: {}, billing: {} })
    await ai.call('strategies/annotate/', { terms: ['exercise'] })
    expect(a.postResearch).toHaveBeenCalledOnce()
    expect(a.getResearch).toHaveBeenCalledTimes(2)
    ai.dispose()
  })
  it('polls the queued task and recovers by call ID without posting again', async () => {
    const a=aiApi(), ai=createSearchAssistance(1,8,a); await ai.load()
    a.wait=vi.fn(async()=>{})
    a.postResearch.mockResolvedValue({call_id:42,task_id:90,status:'pending'})
    a.getResearch=vi.fn().mockRejectedValueOnce(Error('network disconnected'))
      .mockResolvedValueOnce({call_id:42,task_id:90,status:'running'})
      .mockResolvedValueOnce({annotations:{exercise:'运动'},billing:{credits_consumed:3}})
    await expect(ai.call('strategies/annotate/',{terms:['exercise']})).rejects.toThrow('network disconnected')
    expect(ai.pending.value.callId).toBe(42)
    const returning=createSearchAssistance(1,8,a); await returning.load(); await returning.recover()
    expect(a.postResearch).toHaveBeenCalledTimes(1)
    expect(a.getResearch.mock.calls.every(([path])=>path==='ai-calls/42/')).toBe(true)
    expect(returning.pending.value).toBeNull()
    expect(returning.recovered.value.result.annotations).toEqual({exercise:'运动'})
    returning.dispose(); ai.dispose()
  })
  it('stops polling on navigation and retains the accepted task for recovery', async () => {
    vi.useFakeTimers()
    const a=aiApi(), ai=createSearchAssistance(1,8,a); await ai.load()
    a.getResearch=vi.fn()
    a.postResearch.mockResolvedValue({call_id:42,task_id:90,status:'pending'})
    const result=ai.call('strategies/annotate/',{}).catch(error=>error)
    await Promise.resolve(); ai.dispose(); await result
    expect(a.getResearch).not.toHaveBeenCalled()
    expect(ai.pending.value.callId).toBe(42)
    expect(vi.getTimerCount()).toBe(0)
  })
  it('persists uncertain requests and replays the exact idempotency key and model after returning', async () => {
    const a=aiApi(), ai=createSearchAssistance(1,8,a); await ai.load()
    a.postResearch.mockRejectedValueOnce(Error('timeout'))
    await expect(ai.call('strategies/suggest/',{topic:'asthma'})).rejects.toThrow('timeout')
    const original=a.postResearch.mock.calls[0]; expect(original[2].headers['Idempotency-Key']).toBeTruthy()
    const returning=createSearchAssistance(1,8,a); await returning.load()
    returning.select('other'); expect(returning.modelId.value).toBe('model-1')
    await expect(returning.call('strategies/annotate/',{terms:['x']})).rejects.toThrow('尚未确认')
    a.postResearch.mockResolvedValue({groups:[],billing:{credits_consumed:2}})
    await returning.recover(); expect(a.postResearch.mock.calls[1]).toEqual(original)
    expect(returning.pending.value).toBeNull(); expect(returning.billing.value.credits_consumed).toBe(2)
    expect(returning.recovered.value.result.groups).toEqual([])
  })
  it('retains settling/in-progress requests but clears terminal and insufficient-balance errors', async () => {
    const a=aiApi(), ai=createSearchAssistance(1,8,a); await ai.load()
    for(const code of ['search_settlement_pending','search_ai_in_progress']) {
      a.postResearch.mockRejectedValue({response:{status:503,data:{error:'pending',code}}})
      if(ai.pending.value) await ai.recover(); else await ai.call('strategies/suggest/',{}).catch(()=>{})
      expect(ai.pending.value).not.toBeNull()
    }
    a.postResearch.mockRejectedValue({response:{status:402,data:{error:'insufficient',code:'insufficient_credits'}}})
    await ai.recover(); expect(ai.pending.value).toBeNull()
  })
  it('does not discard the billing request key after an HTML gateway error', async () => {
    const a=aiApi(), ai=createSearchAssistance(1,8,a); await ai.load()
    a.postResearch.mockRejectedValue({response:{status:504,data:'<html>Gateway Timeout</html>'}})
    await ai.call('strategies/suggest/',{topic:'asthma'}).catch(()=>{})
    const first=a.postResearch.mock.calls[0]
    expect(ai.pending.value).not.toBeNull()
    a.postResearch.mockResolvedValue({groups:[],billing:{credits_consumed:2}})
    await ai.recover(); expect(a.postResearch.mock.calls[1]).toEqual(first)
  })
  it('serializes model calls and isolates replay state between users and projects', async () => {
    const a=aiApi(), ai=createSearchAssistance(1,8,a), slow=deferred(); await ai.load(); a.postResearch.mockReturnValue(slow.promise)
    const call=ai.call('strategies/suggest/',{})
    await expect(ai.call('strategies/suggest/',{})).rejects.toThrow('已有 AI')
    expect(createSearchAssistance(1,9,a).pending.value).toBeNull(); expect(createSearchAssistance(2,8,a).pending.value).toBeNull()
    slow.resolve({billing:{credits_consumed:1}}); await call; expect(a.postResearch).toHaveBeenCalledTimes(1)
  })
})
