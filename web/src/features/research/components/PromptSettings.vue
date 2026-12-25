<template>
  <dialog ref="dialog" class="prompt-dialog" aria-label="自定义提示词" @cancel.prevent="close">
    <header><div><h2>自定义提示词</h2><p>仅作用于当前项目 · {{ activeId ? `当前生效版本 #${activeNumber ?? '—'}` : '使用系统默认' }} <b v-if="dirty">· 有未保存修改</b></p></div><button aria-label="关闭提示词配置" @click="close">关闭</button></header>
    <div class="dialog-body"><p v-if="error" role="alert" class="notice error">{{ error }}</p><p v-if="message" role="status" class="notice">{{ message }}</p>
      <fieldset :disabled="busy || loading || !loaded"><div class="settings-actions"><label>载入历史配置<select v-model="historyId" @change="loadHistory"><option value="">选择版本</option><option v-for="v in versions" :key="v.id" :value="v.id">#{{ v.project_number ?? '—' }} · {{ new Date(v.created_at).toLocaleString() }}</option></select></label><button @click="defaultsToDraft">载入系统默认</button></div>
        <label class="block">主题拆解提示词<textarea v-model="config.topic_prompt" rows="6" maxlength="12000" /></label><label class="block">单个概念扩展提示词<textarea v-model="config.concept_prompt" rows="6" maxlength="12000" /></label>
        <div class="limits"><label>每组自由词上限<input v-model.number="config.free_limit" type="number" min="1" max="40" /></label><label>每组 MeSH 候选上限<input v-model.number="config.mesh_limit" type="number" min="0" max="10" /></label></div>
        <p class="hint">系统自动附加主题、概念和 JSON 输出约束，无需填写占位符。数量是上限，不要求生成满额。</p>
        <div class="save-row"><button class="primary" @click="save">保存并用于后续生成</button><span>保存会创建新版本，旧版本保留。</span></div>
        <section class="debug"><h3>试运行当前草稿</h3><p class="hint">可直接测试未保存的提示词。试运行按当前所选模型实际用量扣除积分，不会修改概念组或检索策略。</p><label class="block">测试方式<select v-model="mode"><option value="topic">从主题拆解概念</option><option value="concept">扩展单个概念</option></select></label><label class="block">测试主题<input v-model="topic" maxlength="2000" placeholder="例如：运动干预对老年人认知功能的影响" /></label><label v-if="mode==='concept'" class="block">测试概念<input v-model="concept" maxlength="200" placeholder="例如：认知功能" /></label><div class="test-actions"><button @click="render">预览完整提示词</button><button class="primary" :disabled="!assistance?.ready.value || !!assistance?.pending.value || assistance?.busy.value" @click="test">{{ busy ? '正在调用模型…' : '调用模型试运行' }}</button></div>
          <p v-if="stale && result" class="hint">输入已修改，下方保留的是上一次试运行结果。</p><details v-if="rendered"><summary>发送给模型的完整提示词</summary><pre>{{ rendered }}</pre></details><div v-if="result" class="debug-result"><p>模型：{{ result.model }} · 耗时 {{ result.elapsed_seconds }} 秒 · {{ result.groups.length }} 个概念组 · {{ result.billing?.is_unlimited ? '管理员免费审计' : `${result.billing?.credits_consumed ?? '—'} 积分` }}</p><p v-if="result.parse_error" role="alert" class="notice error">{{ result.parse_error }}</p><div v-for="(g,i) in result.groups" :key="i" class="result-group"><strong>{{ g.name }}</strong><p>自由词（{{ g.terms.length }}）：{{ g.terms.map(t=>t.text).join('；') }}</p><p>MeSH 候选（尚未核验）：{{ g.mesh_candidates.join('；') || '无' }}</p></div><details open><summary>模型原始输出</summary><pre>{{ result.raw_output || '模型未返回内容' }}</pre></details><details v-if="result.usage"><summary>调用用量</summary><pre>{{ JSON.stringify(result.usage,null,2) }}</pre></details></div>
        </section>
      </fieldset>
    </div>
  </dialog>
</template>
<script setup>
import {computed,inject,nextTick,onBeforeUnmount,ref,watch} from 'vue'
import {getResearch,postResearch} from '../api'
const props=defineProps({projectId:{type:Number,required:true},open:Boolean})
const emit=defineEmits(['close','saved'])
const assistance=inject('researchAssistance',null)
let disposed=false,noticeTimer
onBeforeUnmount(()=>{disposed=true;clearTimeout(noticeTimer)})
const dialog=ref(null),loading=ref(false),busy=ref(false),loaded=ref(false),error=ref(''),message=ref(''),config=ref({topic_prompt:'',concept_prompt:'',free_limit:15,mesh_limit:5}),defaults=ref(null),activeConfig=ref(null),versions=ref([]),activeId=ref(null),historyId=ref(''),mode=ref('concept'),topic=ref(''),concept=ref(''),result=ref(null),rendered=ref(''),stale=ref(false)
const activeNumber=computed(()=>versions.value.find(v=>v.id===activeId.value)?.project_number)
const dirty=computed(()=>activeConfig.value && ['topic_prompt','concept_prompt','free_limit','mesh_limit'].some(k=>config.value[k]!==activeConfig.value[k]))
const clone=v=>JSON.parse(JSON.stringify(v))
const close=()=>emit('close')
async function run(fn){if(busy.value || disposed)return;busy.value=true;error.value='';message.value='';try{await fn()}catch(e){error.value=e.response?.data?.error || '操作失败，请检查连接后重试'}finally{busy.value=false}}
watch(()=>props.open,async open=>{await nextTick();if(!dialog.value)return;if(open){if(!dialog.value.open)dialog.value.showModal();if(!loaded.value){loading.value=true;await run(async()=>{const r=await getResearch('prompts/',{project_id:props.projectId});if(disposed)return;defaults.value=r.defaults;versions.value=r.versions;activeId.value=r.versions[0]?.id || null;activeConfig.value=clone(r.versions[0]?.config || r.defaults);config.value=clone(activeConfig.value);loaded.value=true});loading.value=false}}else if(dialog.value.open)dialog.value.close()})
watch(message,value=>{clearTimeout(noticeTimer);if(value)noticeTimer=setTimeout(()=>{message.value=''},4500)})
watch([config,mode,topic,concept],()=>{stale.value=true},{deep:true})
function defaultsToDraft(){config.value=clone(defaults.value);message.value='已载入系统默认到草稿；保存后才会生效。'}
function loadHistory(){const v=versions.value.find(v=>v.id===Number(historyId.value));if(v){config.value=clone(v.config);message.value=`已载入版本 #${v.project_number ?? '—'} 到草稿；保存后才会重新生效。`}}
const data=()=>({project_id:props.projectId,config:config.value,mode:mode.value,topic:topic.value,concept:concept.value})
function save(){return run(async()=>{const r=await postResearch('prompts/',data());versions.value.unshift(r);activeId.value=r.id;activeConfig.value=clone(r.config);config.value=clone(r.config);message.value=`提示词版本 #${r.project_number ?? '—'} 已生效；下一次生成将使用此配置。`;emit('saved',r.project_number)})}
function render(){return run(async()=>{const r=await postResearch('prompts/render/',data());rendered.value=r.rendered_prompt})}
function test(){return run(async()=>{if(!assistance)throw Error('AI 设置尚未就绪');const response=await assistance.call('prompts/test/',data());if(disposed)return;result.value=response;rendered.value=result.value.rendered_prompt;stale.value=false})}
</script>
<style scoped>
.prompt-dialog{margin:auto;width:min(780px,94vw);max-height:90vh;padding:0;border:1px solid #dce1ee;border-radius:14px;color:#334155;box-shadow:0 20px 80px #0f172a44}.prompt-dialog::backdrop{background:#0f172a66}header{display:flex;justify-content:space-between;align-items:center;gap:14px;padding:18px 22px;border-bottom:1px solid #e5e7ef;background:#fafbff}h2{font-size:1.1rem;margin:0}header p{font-size:.8125rem;color:#64748b;margin:5px 0 0}header b{color:#a16207}.dialog-body{padding:20px;max-height:calc(90vh - 100px);overflow:auto}fieldset{padding:0;margin:0;border:0;min-width:0}label{font-size:.875rem}.block{display:flex;flex-direction:column;gap:7px;margin-bottom:16px}input,select,textarea{font-size:.875rem;border:1px solid #dce1ee;border-radius:7px;padding:9px;box-sizing:border-box;color:#334155;background:white;min-width:0}textarea{resize:vertical;width:100%;line-height:1.6}input:focus,textarea:focus,select:focus{outline:2px solid #c7d2fe}button{font-size:.875rem;padding:8px 12px;border-radius:7px;border:1px solid #dce1ee;color:#475569;background:white;cursor:pointer}button:disabled{opacity:.5;cursor:default}.primary{background:#6366f1;color:white;border-color:#6366f1}.settings-actions{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:18px}.settings-actions label{display:flex;align-items:center;gap:8px}.limits{display:flex;gap:16px}.limits label{display:flex;align-items:center;gap:8px}.limits input{width:75px}.hint,.save-row span{font-size:.875rem;color:#64748b;line-height:1.6}.save-row,.test-actions{display:flex;align-items:center;gap:12px;margin:14px 0}.debug{border-top:1px solid #e2e8f0;padding-top:12px;margin-top:20px}h3{font-size:1rem}.debug-result{font-size:.875rem}.result-group{border:1px solid #e5e7ef;padding:10px;border-radius:8px;margin-top:10px}pre{font-size:.8125rem;white-space:pre-wrap;overflow-wrap:anywhere;background:#f8fafc;border-radius:7px;padding:12px;max-height:300px;overflow:auto}details{margin-top:12px;font-size:.875rem}summary{cursor:pointer;color:#6366f1}.notice{padding:10px;background:#eef2ff;color:#4338ca;border-radius:7px;font-size:.875rem}.error{background:#fff1f2;color:#be123c}@media(max-width:600px){.settings-actions,.limits,.save-row{flex-wrap:wrap}.dialog-body{padding:14px}}
.prompt-dialog[open] { display:flex; flex-direction:column; box-sizing:border-box; width:min(780px,calc(100vw - 24px)); max-height:calc(100dvh - 24px); overflow:hidden; }
.prompt-dialog header { flex-shrink:0; }
.prompt-dialog header > div { min-width:0; overflow-wrap:anywhere; }
.prompt-dialog header > button { flex-shrink:0; }
.prompt-dialog .dialog-body { min-height:0; max-height:none; overflow:auto; overscroll-behavior:contain; }
.settings-actions, .limits, .save-row, .test-actions { flex-wrap:wrap; }
.settings-actions label { min-width:0; max-width:100%; flex-wrap:wrap; }
.settings-actions select { max-width:100%; }
.prompt-dialog .block > input, .prompt-dialog .block > select { width:100%; max-width:100%; }
.limits label { flex-wrap:wrap; }
.debug-result, .notice { overflow-wrap:anywhere; }
.save-row > button, .test-actions > button { max-width:100%; white-space:normal; }
</style>
