import {afterEach,describe,it,expect,vi} from 'vitest'
import {createSSRApp,ref} from 'vue'
import {renderToString} from '@vue/server-renderer'
import Builder from './SearchStrategyBuilder.vue'
import { getResearch, postResearch } from '../api'
vi.mock('../api',()=>({getResearch:vi.fn(),postResearch:vi.fn()}))
afterEach(()=>vi.unstubAllGlobals())
describe('search entry points',()=>{
 it('loads the server topic over an empty cached draft while preserving a real local draft', async()=>{
  const server = {id: 10, snapshot: {topic_id:'owner-topic',topic:'Owner topic',groups:[],operator:'AND',study_types:[],query:'asthma'}}
  for (const [localTopic, expectedTopic] of [['', 'Owner topic'], ['Unsaved topic', 'Unsaved topic']]) {
   vi.stubGlobal('sessionStorage', {getItem:()=>JSON.stringify({topic:localTopic,topic_id:'local',groups:[],operator:'AND',study_types:[]}),setItem:vi.fn()})
   vi.mocked(getResearch).mockResolvedValue({versions:[server],filters:[],next_before:null})
   let b
   const component={...Builder,setup(props,context){b=Builder.setup(props,context);return b}}
   await renderToString(createSSRApp(component,{projectId:1,userId:99}))
   await b.initializeStrategy()
   expect(b.draft.value.topic).toBe(expectedTopic)
   expect(b.draft.value.topic_id).toBe(localTopic ? 'local' : 'owner-topic')
   expect(b.versions.value[0].id).toBe(10)
  }
 })
 it('pages older topics and versions independently without duplicating a head', async()=>{
  let b
  const component = {...Builder, setup(props, context) {
   b = Builder.setup(props, context)
   b.draft.value.topic_id = 'one'
   b.versions.value = [{id:40, display_number:2, snapshot:{topic_id:'one'}}]
   b.topicCursor.value = 40
   return b
  }}
  await renderToString(createSSRApp(component,{projectId:1}))
  const head = {id:35,display_number:1,snapshot:{topic_id:'two'}}
  vi.mocked(getResearch).mockResolvedValueOnce({versions:[head],next_before:null})
    .mockResolvedValueOnce({versions:[{id:30,display_number:1,snapshot:{topic_id:'one'}}]})
  await b.loadOlder(true)
  expect(getResearch).toHaveBeenLastCalledWith('strategies/',{project_id:1,view:'topics',before:40})
  await b.loadOlder(false)
  expect(getResearch).toHaveBeenLastCalledWith('strategies/',{project_id:1,topic_id:'one',before:40})
  b.mergeHistory([head])
  expect(b.currentVersions.value.map(v=>v.id)).toEqual([40,30])
  expect(b.otherVersions.value.map(v=>v.id)).toEqual([35])
  expect(b.topicCursor.value).toBeNull()
 })
 it('presents phrase guidance and opens the matching field-specific term editor without changing the query',async()=>{
  let b
  const component={...Builder,setup(props,context){
   b=Builder.setup(props,context)
   b.draft.value.topic='每日步数'
   b.draft.value.groups=[b.group({name:'标题词',enabled:true,terms:[{text:'step count per day',field:'ti'}]}),b.group({name:'结局',enabled:true,terms:[{text:'step count per day',field:'tiab'}]})]
   b.preflight.value={sourceQuery:b.localQuery.value,count:100,checked_at:'2026-12-28T12:00:00Z',errors:{},warnings:{quotedphrasesnotfound:['"step count per day"[tiab]']}}
   return b
  }}
  const html=await renderToString(createSSRApp(component,{projectId:1}))
  expect(html).toContain('检索词优化建议')
  expect(html).toContain('核对表达方式')
  expect(html).toContain('aria-label="修改检索词 step count per day"')
  expect(html).toContain('aria-label="删除检索词 step count per day"')
  expect(html).toContain('进入题录预览')
  expect(html).not.toContain('PubMed 返回的警告')
  expect(html).not.toContain('quotedphrasesnotfound:')
  const originalQuery=b.localQuery.value
  const showModal=vi.fn();b.termDialog.value={showModal}
  b.editHintTerm(b.preflightHints.value[0].terms[0])
  expect(showModal).toHaveBeenCalledOnce()
  expect(b.termEntry.value.groupKey).toBe(b.draft.value.groups[1].key)
  expect(b.termEntry.value.text).toBe('step count per day')
  expect(b.groupIsOpen(b.draft.value.groups[1])).toBe(true)
  expect(b.localQuery.value).toBe(originalQuery)
 })
 it('deletes the linked free term and updates the query while preserving other fields and MeSH terms',async()=>{
  let b
  const component={...Builder,setup(props,context){
   b=Builder.setup(props,context)
   b.draft.value.groups=[b.group({name:'标题',enabled:true,terms:[{text:'step count per day',field:'ti'}]}),
    b.group({name:'步数',enabled:true,terms:[{text:'daily steps',field:'tiab'},{text:'step count per day',field:'tiab'},{text:'step count per day',field:'Mesh'}]})]
   b.preflight.value={sourceQuery:b.localQuery.value,count:100,checked_at:'2026-12-28T12:00:00Z',errors:{},warnings:{quotedphrasesnotfound:['"step count per day"[tiab]']}}
   return b
  }}
  await renderToString(createSSRApp(component,{projectId:1}))
  const hint=b.preflightHints.value[0].terms[0]
  const oldQuery=b.localQuery.value
  b.deleteHintTerm(hint)
  expect(b.draft.value.groups[0].terms).toEqual([{text:'step count per day',field:'ti'}])
  expect(b.draft.value.groups[1].terms).toEqual([{text:'daily steps',field:'tiab'},{text:'step count per day',field:'Mesh'}])
  expect(b.localQuery.value).not.toContain('"step count per day"[tiab]')
  expect(b.localQuery.value).toContain('"daily steps"[tiab]')
  expect(b.localQuery.value).toContain('"step count per day"[ti]')
  expect(b.localQuery.value).not.toBe(oldQuery)
  expect(b.preflight.value.sourceQuery).not.toBe(b.localQuery.value)
  b.deleteHintTerm(hint)
  expect(b.draft.value.groups[1].terms).toHaveLength(2)
 })
 it('escapes unlinked phrases and retains generic guidance without exposing upstream messages',async()=>{
  const phrase='<img src=x onerror=alert(1)> '+ 'very long phrase '.repeat(12)
  const component={...Builder,setup(props,context){
   const b=Builder.setup(props,context)
   b.draft.value.groups=[b.group({name:'主题',enabled:true,terms:[{text:'daily steps',field:'tiab'}]})]
   b.preflight.value={sourceQuery:b.localQuery.value,count:1,checked_at:'2026-12-28T12:00:00Z',errors:{},warnings:{quotedphrasesnotfound:[`"${phrase}"[tiab]`],outputmessages:['unknown-code-from-provider']}}
   return b
  }}
  const html=await renderToString(createSSRApp(component,{projectId:1}))
  expect(html).toContain('&lt;img')
  expect(html).not.toContain('<img src=x')
  expect(html).not.toContain('aria-label="修改检索词')
  expect(html).toContain('检索条件检查提示')
  expect(html).not.toContain('unknown-code-from-provider')
 })
 it('shows quantity adjustments inside the confirmation dialog and preserves specific failures',async()=>{
  const warning='第 1 组「成年人」返回 16 个自由词，已按返回顺序保留前 15 个。'
  const call=vi.fn().mockResolvedValue({groups:[{name:'成年人',definition:'成年人群',terms:[{text:'adult',field:'tiab'}]}],warnings:[warning]})
  const ai={call,ready:ref(true),pending:ref(null),busy:ref(false),loading:ref(false),providers:ref([]),modelId:ref('mock')}
  let b
  const component={...Builder,async setup(props,context){
   b=Builder.setup(props,context)
   b.draft.value.topic='成年人研究'
   await b.loadDecomposition()
   return b
  }}
  const html=await renderToString(createSSRApp(component,{projectId:1}).provide('researchAssistance',ai))
  expect(b.reviewRows.value).toHaveLength(1)
  expect(b.suggestionWarnings.value).toEqual([warning])
  const dialog=html.match(/<dialog[^>]*group-wizard[\s\S]*?<\/dialog>/)[0]
  expect(dialog).toContain(warning)
  call.mockRejectedValueOnce({response:{data:{error:'AI 概念建议解析失败：第 1 组的 free_terms 必须是非空数组。'}}})
  b.wizardStep.value='mode'
  await b.advanceWizard()
  expect(b.wizardError.value).toContain('free_terms 必须是非空数组')
  expect(b.reviewRows.value).toHaveLength(1)
  b.restore({snapshot:{topic:'其他主题',groups:[]}},true)
  expect(b.suggestionWarnings.value).toEqual([])
 })
 it('deletes the selected topic history after confirmation and clears its current draft',async()=>{
  vi.stubGlobal('window',{confirm:vi.fn(()=>true)})
  let b
  const component={...Builder,setup(props,context){b=Builder.setup(props,context);return b}}
  await renderToString(createSSRApp(component,{projectId:1}))
  const version={id:10,snapshot:{topic:'A',groups:[],operator:'AND',expression:'',study_types:[]}}
  b.versions.value=[version]
  b.restore(version,true)
  vi.mocked(postResearch).mockResolvedValueOnce({versions:[],topic_id:'legacy:10',message:'已删除历史主题'})
  await b.deleteTopic(version)
  expect(postResearch).toHaveBeenCalledWith('strategies/10/delete-topic/',{project_id:1})
  expect(b.versions.value).toEqual([])
  expect(b.draft.value.topic).toBe('')
  expect(b.notice.value).toBe('已删除历史主题')
 })

 it('supports multiple study types and preserves custom definitions across history load',async()=>{
  let b
  const component={...Builder,setup(props,context){b=Builder.setup(props,context);return b}}
  const html=await renderToString(createSSRApp(component,{projectId:1}))
  expect(html.replace(/<[^>]+>/g, '')).toContain('研究类型 可多选')
  b.toggleStudyType('cohort',true);b.toggleStudyType('case_control',true)
  expect(b.draft.value.study_types).toEqual(['cohort','case_control'])
  b.addStudyType()
  const key=Object.keys(b.draft.value.custom_study_types)[0]
  b.draft.value.custom_study_types[key].label='回顾性研究'
  b.changeStudyTerms(key,'retrospective\nretrospectively')
  const saved=JSON.parse(JSON.stringify(b.draft.value))
  b.restore({id:1,snapshot:saved},true)
  expect(b.draft.value.custom_study_types[key].terms).toHaveLength(2)
  b.toggleStudyType('cohort',false)
  expect(b.draft.value.study_types).toContain('case_control')
  b.removeStudyType(key)
  expect(b.draft.value.custom_study_types[key]).toBeUndefined()
 })

 it('uses project history numbers across topics and keeps the preview action alongside its summary', async()=>{
  let b
  const component={...Builder,setup(props,context){
   b=Builder.setup(props,context)
   b.draft.value.topic='current'
   b.draft.value.groups=[b.group({name:'asthma',enabled:true,terms:[{text:'asthma',field:'tiab'}]})]
   b.versions.value=[{id:100,display_number:1,history_number:3,snapshot:{topic:'new'}},{id:80,display_number:2,history_number:2,snapshot:{topic:'old'}}]
   b.preflight.value={sourceQuery:b.localQuery.value,count:5931,checked_at:'2026-12-21T11:05:32Z',translation:'hidden translation'}
   return b
  }}
  const html=await renderToString(createSSRApp(component,{projectId:1}))
  expect(html).toContain('#3 new');expect(html).toContain('#2 old')
  expect(b.versionNumber(b.versions.value[0])).toBe(1)
  expect(html).not.toContain('实际解释');expect(html).not.toContain('hidden translation')
  const summary=html.match(/<div class="preflight-summary"[^>]*>(.*?)<\/button>/s)[1]
  expect(summary).toContain('5,931');expect(summary).toContain('进入题录预览')
 })
 it('removes connector bars while retaining group relation controls inside editing', async()=>{
  let bindings
  const component = {...Builder, setup(props, context) {
   bindings = Builder.setup(props, context)
   bindings.draft.value.groups = ['第一组','第二组'].map(name => bindings.group({name, enabled:true, terms:[], definition:''}))
   bindings.expanded.value = bindings.draft.value.groups[1].key
   return bindings
  }}
  const html = await renderToString(createSSRApp(component,{projectId:1}))
  expect(html).not.toContain('group-connector')
  expect(html).toContain('与上一组的关系')
  expect(html.match(/class="concept"/g)).toHaveLength(2)
 })
 it('collapses long concept lists without changing query contents or participation', async()=>{
  let bindings
  const component = {...Builder, setup(props, context) {
   bindings = Builder.setup(props, context)
   bindings.draft.value.groups = Array.from({length:12},(_,i)=>bindings.group({name:`概念 ${i+1}`, enabled:true, terms:[{text:`term${i+1}`,field:'tiab'}], definition:''}))
   return bindings
  }}
  const html = await renderToString(createSSRApp(component,{projectId:1}))
  const groups = bindings.draft.value.groups
  const query = bindings.localQuery.value
  expect(groups.filter(bindings.groupIsOpen)).toHaveLength(1)
  expect(html).toContain('全部展开')
  expect(html).toContain('全部收起')
  expect(html).toContain('MeSH 0 · 自由词 1')
  bindings.setAllGroupsOpen(true)
  expect(groups.every(bindings.groupIsOpen)).toBe(true)
  bindings.setAllGroupsOpen(false)
  expect(groups.some(bindings.groupIsOpen)).toBe(false)
  bindings.toggleGroupBody(groups[4])
  expect(bindings.groupIsOpen(groups[4])).toBe(true)
  bindings.toggleGroup(groups[8])
  expect(bindings.groupIsOpen(groups[8])).toBe(true)
  expect(bindings.expanded.value).toBe(groups[8].key)
  expect(bindings.localQuery.value).toBe(query)
  expect(groups.every(g=>g.enabled)).toBe(true)
 })
 it('uses complete labeled concept cards in the AI confirmation dialog', async()=>{
  const component = {...Builder, setup(props, context) {
   const b=Builder.setup(props,context)
   b.wizardStep.value='review'
   b.reviewRows.value=[b.reviewRow({name:'运动干预',definition:'检索范围包含有氧运动和力量训练。'}),b.reviewRow({name:'老年人',definition:'包含社区及养老机构中的老年人群。'})]
   return b
  }}
  const html=await renderToString(createSSRApp(component,{projectId:1}))
  expect(html.match(/class="review-concept-card"/g)).toHaveLength(2)
  expect(html).toContain('检索范围与含义')
  expect(html).toContain('输入概念名称')
  expect(html).toContain('检索范围包含有氧运动和力量训练。')
  expect(html).not.toContain('class="review-row"')
 })
 it('resets new-topic concept numbers while keeping other-topic versions and the unsaved draft recoverable', async()=>{
  const storage=new Map()
  vi.stubGlobal('sessionStorage',{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value)})
  let b
  const component={...Builder,setup(props,context){b=Builder.setup(props,context);return b}}
  await renderToString(createSSRApp(component,{projectId:5}))
  b.restore({id:78,snapshot:{topic:'A',operator:'AND',expression:'',study_types:[],groups:[{group_id:'G9',name:'旧概念',enabled:true,terms:[{text:'old',field:'tiab'}]}]}},true)
  b.versions.value=[{id:78,display_number:1,snapshot:{topic:'A'},records:{retrieved:1234,preview:false,status:'completed'}}]
  b.draft.value.topic='B'; b.commitTopic()
  expect(b.draft.value.groups).toEqual([])
  expect(b.group({name:'新概念',terms:[]}).group_id).toBe('G1')
  expect(b.currentVersions.value).toHaveLength(0)
  expect(b.otherVersions.value).toHaveLength(1)
  expect(b.versionRecordLabel(b.versions.value[0])).toContain('1,234')
  expect(b.versions.value[0].id).toBe(78)
  expect([...storage.keys()].some(key=>key.endsWith(':topic:legacy:78'))).toBe(true)
 })
 it('keeps independently created same-name topics separate when loading history', async()=>{
  let b
  const component={...Builder,setup(props,context){b=Builder.setup(props,context);return b}}
  await renderToString(createSSRApp(component,{projectId:9}))
  const snapshot={topic:'同名主题',groups:[],operator:'AND',expression:'',study_types:[]}
  b.versions.value=[{id:10,snapshot},{id:11,snapshot}]
  b.restore(b.versions.value[0],true)
  expect(b.draft.value.topic_id).toBe('legacy:10')
  expect(b.currentVersions.value.map(v=>v.id)).toEqual([10])
  expect(b.otherVersions.value.map(v=>v.id)).toEqual([11])
  b.versions.value.push({id:12,snapshot:{...snapshot,topic_id:'legacy:10'}})
  expect(b.currentVersions.value.map(v=>v.id)).toEqual([10,12])
 })
 it('hides prompt configuration from ordinary users',async()=>{
  const html=await renderToString(createSSRApp(Builder,{projectId:1,canConfigurePrompt:false}))
  expect(html).not.toContain('自定义提示词')
  expect(html).not.toContain('prompt-dialog')
 })
 it('offers exactly one-click search and save in the execution area',async()=>{
  const html=await renderToString(createSSRApp(Builder,{projectId:1,canConfigurePrompt:true}))
  const actions=html.match(/<div class="query-actions"[^>]*>(.*?)<\/div>/s)[1]
  expect((actions.match(/<button/g)||[])).toHaveLength(2)
  expect(actions).toContain('一键检索');expect(actions).toContain('保存版本')
  expect(actions).not.toContain('试检索');expect(actions).not.toContain('获取全部文献')
  expect(html).toContain('自定义提示词')
 })
})
