import {describe,it,expect,vi} from 'vitest'
import {createSSRApp} from 'vue'
import {renderToString} from '@vue/server-renderer'
import Builder from './SearchStrategyBuilder.vue'
vi.mock('../api',()=>({getResearch:vi.fn(),postResearch:vi.fn()}))
describe('search entry points',()=>{
 it('hides prompt configuration from ordinary users',async()=>{
  const html=await renderToString(createSSRApp(Builder,{projectId:1,canConfigurePrompt:false}))
  expect(html).not.toContain('提示词配置与调试')
  expect(html).not.toContain('prompt-dialog')
 })
 it('offers exactly one-click search and save in the execution area',async()=>{
  const html=await renderToString(createSSRApp(Builder,{projectId:1,canConfigurePrompt:true}))
  const actions=html.match(/<div class="query-actions"[^>]*>(.*?)<\/div>/s)[1]
  expect((actions.match(/<button/g)||[])).toHaveLength(2)
  expect(actions).toContain('一键检索');expect(actions).toContain('保存版本')
  expect(actions).not.toContain('试检索');expect(actions).not.toContain('获取全部文献')
  expect(html).toContain('提示词配置与调试')
 })
})
