import {afterEach,describe,it,expect,vi} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from '@vue/server-renderer'
import Builder from './SearchStrategyBuilder.vue'
import { postResearch } from '../api'
vi.mock('../api',()=>({getResearch:vi.fn(),postResearch:vi.fn()}))
afterEach(()=>vi.unstubAllGlobals())
describe('search entry points',()=>{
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
