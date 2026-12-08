<template>
  <section class="research-workspace">
    <header class="research-header">
      <div><p class="eyebrow">研究工作台</p><h1>文献检索</h1>
        <p>保存真实检索记录，并衔接已有初筛流程。</p></div>
      <button :disabled="busy" @click="refresh">刷新</button>
    </header>
    <p v-if="error" role="alert" class="notice error">{{ error }}</p>
    <p v-if="message" role="status" class="notice success">{{ message }}</p>
    <p v-if="loading" class="notice">正在读取项目数据…</p>

      <nav class="search-step-nav" aria-label="检索流程">
        <button v-for="(label, index) in ['设计检索式', '执行检索', '更多数据库检索式迁移']" :key="label" :class="{ current: searchStep === index }" @click="searchStep = index"><span>{{ index + 1 }}</span>{{ label }}</button>
      </nav>
      <div v-show="searchStep === 0" class="search-design-panel">
        <SearchStrategyBuilder :key="projectId" :project-id="projectId" :disabled="busy" @apply="startDesignedSearch" @strategy-change="migrationDraft = $event" />
      </div>
      <div v-show="searchStep === 1">
        <form class="panel search-execute" @submit.prevent="startPreview">
          <div class="search-title"><h2>预览数据库题录</h2><span>先查看题录，再选择全量获取</span></div>
          <div class="grid">
            <label for="search-source">数据库<select id="search-source" aria-label="数据库" v-model="searchForm.source"><option value="pubmed">PubMed</option><option value="europe_pmc">Europe PMC</option></select></label>
            <label for="search-preview-limit">预览范围<select id="search-preview-limit" aria-label="预览范围" v-model.number="searchForm.limit"><option :value="50">前 50 条（默认）</option><option :value="100">前 100 条</option><option :value="200">前 200 条</option></select></label>
          </div>
          <label>检索式<textarea v-model="searchForm.query" rows="5" minlength="2" maxlength="5000" required placeholder="粘贴数据库原生检索式，也可返回第一步设计" /></label>
          <button class="primary" :disabled="busy || !!runningSearch">{{ busy ? '正在提交…' : '获取预览' }}</button>
        </form>
        <section v-if="currentPreview" class="panel">
          <h2>题录预览</h2>
          <p>已获取 {{ currentPreview.retrieved.toLocaleString() }} 条 · 命中 {{ currentPreview.total.toLocaleString() }} 条</p>
          <p v-if="active(currentPreview.status)" role="status">正在获取预览题录…</p>
          <p v-else-if="currentPreview.error" class="error-text">{{ currentPreview.error }}</p>
          <p v-else-if="!currentPreview.total" role="status">本次检索未命中文献。</p>
          <p v-if="!previewMatchesForm" class="warning">数据库、预览范围或检索式已修改，请重新获取预览。</p>
          <div v-if="previewMatchesForm && currentPreview.status === 'completed' && currentPreview.retrieved" class="actions">
            <button class="primary" :disabled="busy || !!runningSearch" @click="startFullSearch">全量获取</button>
          </div>
        </section>
        <section class="panel">
          <div class="search-title"><h2>获取进度与明细下载</h2><span class="hint">全量获取完成后可下载题录。中断时会标记部分结果。</span></div>
          <p v-if="!searches.length" class="empty">尚未执行检索。</p>
          <article v-for="run in searches" :key="run.id" class="run">
            <div class="row"><strong>{{ run.source === 'pubmed' ? 'PubMed' : 'Europe PMC' }} · #{{ run.id }} · {{ run.provenance?.purpose === 'preview' ? '预览' : run.limit ? '抽样获取' : '全量获取' }}</strong><span class="badge">{{ statusLabel(run.status) }}</span></div>
            <details><summary>查看检索式</summary><p class="query">{{ run.query }}</p></details>
            <p>已保存 {{ run.retrieved.toLocaleString() }} / 命中 {{ run.total.toLocaleString() }} 条 · {{ date(run.created_at) }}</p>
            <progress v-if="(active(run.status) || (!run.limit && run.status === 'completed')) && progressTarget(run)" :value="run.retrieved" :max="progressTarget(run)" aria-label="文献获取进度" />
            <progress v-else-if="active(run.status)" aria-label="正在查询命中数量" />
            <p v-if="run.status === 'partial'" class="warning">这是部分结果，请核对实际保存数量。</p>
            <p v-if="run.error" class="error-text">{{ run.error }}</p>
            <details v-if="run.provenance?.database_diagnostics"><summary>PubMed 返回信息</summary><pre class="source-text">{{ JSON.stringify(run.provenance.database_diagnostics, null, 2) }}</pre></details>
            <div class="actions">
              <button v-if="run.retrieved && run.provenance?.purpose === 'preview'" :disabled="busy" @click="openPreviewRun(run)">查看预览</button>
              <button v-if="run.retrieved && run.provenance?.purpose !== 'preview'" :disabled="busy" @click="viewSearch(run.id)">查看记录</button>
              <button v-if="active(run.status)" :disabled="busy" @click="cancelSearch(run.id)">停止获取</button>
              <button v-if="['partial','cancelled'].includes(run.status) || retryable(run, 90000)" :disabled="busy" @click="retryRun('searches', run.id)">重试检索</button>
              <template v-if="run.provenance?.purpose !== 'preview' && ['completed', 'partial'].includes(run.status) && run.retrieved">
                <button :disabled="busy" @click="downloadNbib(run.id)">下载明细（NBIB）</button>
                <button :disabled="busy" @click="handoff(run)">转入初筛并继续</button>
              </template>
            </div>
          </article>
          <div v-if="searchPages > 1" class="pager"><button :disabled="busy || searchPage <= 1" @click="searchPage--; refresh()">上一页</button><span>第 {{ searchPage }} / {{ searchPages }} 页</span><button :disabled="busy || searchPage >= searchPages" @click="searchPage++; refresh()">下一页</button></div>
        </section>
        <section v-if="currentPreview && searchDetail?.id === currentPreview.id" class="panel">
          <h2>预览题录明细</h2>
          <SearchRecordList :records="searchDetail.records" :page="recordPage" :busy="busy" @page="viewSearch(currentPreview.id, $event)" />
        </section>
        <section v-if="searchDetail && searchDetail.id !== currentPreview?.id" class="panel">
          <h2>检索 #{{ searchDetail.id }} 的题录</h2>
          <SearchRecordList :records="searchDetail.records" :page="recordPage" :busy="busy" @page="viewSearch(searchDetail.id, $event)" />
        </section>
      </div>
      <SearchMigration v-if="searchStep === 2" :draft="migrationDraft" :project-id="projectId" @edit="searchStep = 0" />

  </section>
</template>

<script setup>
import { useRouter } from 'vue-router'
import { useScreeningStore } from '@/features/screening/store'
import SearchStrategyBuilder from './SearchStrategyBuilder.vue'
import SearchMigration from './SearchMigration.vue'
import SearchRecordList from './SearchRecordList.vue'
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { getResearch, postResearch, downloadResearch } from '../api'

const props = defineProps({ projectId: { type: Number, required: true } })
const error = ref(''), message = ref(''), busy = ref(false), loading = ref(false)
const searches = ref([]), searchPage = ref(1), searchPages = ref(1), searchDetail = ref(null), recordPage = ref(1)
const searchStep = ref(0)
const router = useRouter()
const searchForm = ref({ source: 'pubmed', query: '', limit: 50 })
const migrationDraft = ref(null), currentPreview = ref(null)
const runningSearch = computed(() => searches.value.find(run => active(run.status)))
const previewMatchesForm = computed(() => {
  const run = currentPreview.value
  const form = searchForm.value
  return run && run.source === form.source && run.query === form.query.trim() && run.limit === form.limit
})
const progressTarget = run => run.limit ? Math.min(run.limit, run.total) : run.total
const retryable = (run, seconds) => run.status === 'failed' || (active(run.status) && Date.now() - new Date(run.created_at).getTime() > seconds * 1000)
const retryRun = (kind, id) => action(async () => {
  const run = await postResearch(`${kind}/${id}/retry/`, {})
  if (kind === 'searches' && run.provenance?.purpose === 'preview') {
    currentPreview.value = run
    searchDetail.value = null
  }
  if (kind === 'searches') searchPage.value = 1
  await refresh()
  message.value = '已创建新的重试任务。'
})
const active = status => ['pending', 'running'].includes(status)
const statusLabel = value => ({ pending: '排队中', running: '运行中', completed: '已完成', partial: '部分结果', failed: '失败', cancelled: '已停止', draft: '待审核', confirmed: '已确认', excluded: '不分析' }[value] || value)
const date = value => new Date(value).toLocaleString('zh-CN')
const fmt = value => value == null ? '—' : Number(value).toPrecision(5)
let disposed = false, timer = null, refreshing = false

async function action(fn) {
  if (busy.value) return
  busy.value = true; error.value = ''; message.value = ''
  try { await fn() } catch (e) { if (!disposed) error.value = e.response?.data?.error || e.message || '操作失败，请重试。' }
  finally { if (!disposed) busy.value = false }
}
async function refresh(silent = false) {
  if (refreshing || disposed) return
  refreshing = true
  if (!silent) loading.value = true
  try {
    const project_id = props.projectId
    {
      const data = await getResearch('searches/', { project_id, page: searchPage.value, page_size: 20 })
      if (disposed) return
      searches.value = data.items; searchPages.value = data.pages
      const previous = currentPreview.value
      const latest = previous && (data.items.find(run => run.id === previous.id) ||
        (active(previous.status) ? await getResearch(`searches/${previous.id}/`, { page: recordPage.value, page_size: 20 }) : null))
      if (latest) {
        currentPreview.value = latest
        if (latest.retrieved && (active(previous.status) || !searchDetail.value)) await viewSearch(latest.id, 1)
      }
      if (searchDetail.value && searchDetail.value.id !== currentPreview.value?.id && active(searchDetail.value.status)) {
        await viewSearch(searchDetail.value.id, recordPage.value)
      }
    }
  } catch (e) { if (!disposed) error.value = e.response?.data?.error || e.message }
  finally { refreshing = false; if (!disposed) loading.value = false }
}
async function viewSearch(id, page = 1) { await actionUnlessBusy(async () => { const data = await getResearch(`searches/${id}/`, { page, page_size: 20 }); if (!disposed) { searchDetail.value = data; recordPage.value = page } }) }
async function actionUnlessBusy(fn) { if (refreshing || busy.value) await fn(); else await action(fn) }
const cancelSearch = id => action(async () => { await postResearch(`searches/${id}/cancel/`, {}); await refresh() })
const startPreview = () => action(async () => {
  const run = await postResearch('searches/', { project_id: props.projectId, ...searchForm.value, preview: true })
  currentPreview.value = run
  searchDetail.value = null
  searchPage.value = 1
  await refresh()
})
const startFullSearch = () => action(async () => {
  if (!previewMatchesForm.value || currentPreview.value.status !== 'completed' || !currentPreview.value.retrieved) return
  const { id, source, query } = currentPreview.value
  await postResearch('searches/', { project_id: props.projectId, source, query, limit: 0, preview_id: id })
  searchPage.value = 1
  await refresh()
  message.value = '已开始全量获取，可在当前页面查看进度。'
})
function startDesignedSearch(query) {
  searchForm.value = { source: 'pubmed', query, limit: 50 }
  searchStep.value = 1
}
function openPreviewRun(run) {
  currentPreview.value = run
  searchForm.value = { source: run.source, query: run.query, limit: run.limit }
  return viewSearch(run.id)
}
const downloadNbib = id => action(() => downloadResearch(`searches/${id}/export/?export_format=nbib`, `search-${id}.nbib`))
const handoff = run => action(async () => {
  if (run.status === 'partial' && !window.confirm('当前仅获取部分命中记录。确认只将这些记录转入初筛？')) return
  const data = await postResearch(`searches/${run.id}/export/`, { acknowledge_partial: run.status === 'partial' })
  message.value = `${data.message} 导入批次 #${data.batch_id}`
  useScreeningStore().currentStep = 1
  await router.push({path:`/workspace/${props.projectId}`,query:{stage:'SCREEN_1'}})
})
onMounted(async () => { await refresh(); if (runningSearch.value) { searchStep.value = 1; if (runningSearch.value.provenance?.purpose === 'preview') await openPreviewRun(runningSearch.value) }; if (disposed) return; timer = setInterval(() => { if (!busy.value && (runningSearch.value || active(currentPreview.value?.status))) refresh(true) }, 2500) })
onBeforeUnmount(() => { disposed = true; clearInterval(timer) })
</script>

<style scoped>
.research-workspace{padding:28px;overflow:auto;width:100%;font-size:16px;color:#1e293b;background:#f8fafc}.research-header{display:flex;justify-content:space-between;align-items:center;gap:20px;margin-bottom:22px}.research-header h1{font-size:1.6rem;margin:5px 0}.research-header p{color:#64748b;margin:6px 0}.eyebrow{font-size:.875rem;font-weight:600;color:#6366f1!important}.panel{background:white;border:1px solid #e2e8f0;border-radius:12px;padding:24px;margin-bottom:20px}.panel h2{font-size:1.1rem;margin:0 0 18px}.panel h3{font-size:1rem}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:16px}.panel label{display:flex;flex-direction:column;gap:7px;margin-bottom:14px;font-size:.9rem}.panel input,.panel select,.panel textarea{border:1px solid #cbd5e1;border-radius:7px;padding:10px;font:inherit;max-width:100%;background:white}.panel textarea{width:100%;resize:vertical}.check{flex-direction:row!important;align-items:center}.check input{width:auto}button,.file-label{border:1px solid #cbd5e1;border-radius:7px;background:white;padding:9px 15px;cursor:pointer;font:inherit;font-size:.9rem}button:hover{background:#f1f5f9}button:disabled{opacity:.5;cursor:not-allowed}.primary{background:#4f46e5;color:white;border-color:#4f46e5}.primary:hover{background:#4338ca}.actions,.pager,.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.row{justify-content:space-between}.actions{margin-top:15px}.pager{margin-top:18px;justify-content:center;font-size:.875rem}.run{padding:16px 0;border-bottom:1px solid #e2e8f0}.run p{margin:9px 0;overflow-wrap:anywhere}.badge{background:#eef2ff;color:#4338ca;padding:5px 9px;border-radius:5px;font-size:.875rem}.hint{font-size:.875rem;line-height:1.7;color:#64748b;overflow-wrap:anywhere}.notice{padding:12px 16px;border-radius:7px;background:#eef2ff;line-height:1.7}.error{background:#fef2f2;color:#b91c1c}.success{background:#ecfdf5;color:#047857}.warning{color:#92400e;background:#fffbeb;padding:10px;border-radius:6px}.error-text{color:#b91c1c}.empty{padding:24px;color:#64748b;text-align:center}.source-text{white-space:pre-wrap;max-height:350px;overflow:auto;font:inherit;font-size:.875rem;background:#f8fafc;padding:16px}.abstract{white-space:pre-wrap;line-height:1.7}.table-scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}th,td{text-align:left;padding:12px;border-bottom:1px solid #e2e8f0;min-width:90px}td small{display:block;color:#64748b;margin-top:5px}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px}.metrics>div{background:#f8fafc;padding:18px;border-radius:8px}.metrics small,.metrics span{display:block;color:#64748b;font-size:.875rem}.metrics strong{display:block;font-size:1.7rem;margin:8px 0}.forest{max-width:100%;height:auto}.file-label{margin-bottom:0!important}.file-label input{max-width:220px;padding:0;border:0}@media(max-width:700px){.research-workspace{padding:14px}.panel{padding:16px}.research-header{align-items:flex-start}}
</style>
<style scoped>
.search-step-nav{display:flex;gap:0;background:#fff;border:1px solid #e4e7f0;border-radius:12px;padding:10px;margin:0 0 20px}.search-step-nav button{flex:1;display:flex;align-items:center;justify-content:center;gap:10px;border:0;background:none;padding:10px;color:#64748b;font-size:.875rem}.search-step-nav span{display:grid;place-items:center;width:28px;height:28px;border-radius:50%;background:#f1f5f9;color:#64748b}.search-step-nav .current{background:#eef2ff;color:#4f46e5;border-radius:8px;font-weight:600}.search-step-nav .current span{background:#6366f1;color:white}.search-design-panel{border:1px solid #e4e7f0;border-radius:14px;padding:24px;background:white}.search-title{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:18px}.search-title h2{margin:0;font-size:1.05rem}.search-title span{font-size:.875rem;color:#64748b}.search-execute textarea{font-family:ui-monospace,monospace;font-size:.875rem}.research-workspace:has(.search-step-nav){background:#f7f8fc;padding:24px;max-width:1480px;margin:auto}.research-workspace:has(.search-step-nav) .research-header h1{font-size:1.4rem;color:#1e293b}.research-workspace:has(.search-step-nav) .panel{border-color:#e4e7f0;border-radius:12px;box-shadow:none}.research-workspace:has(.search-step-nav) .primary{background:#6366f1;border-color:#6366f1}.research-workspace:has(.search-step-nav) button{font-size:.875rem}.research-workspace:has(.search-step-nav) label{font-size:.875rem}.research-workspace:has(.search-step-nav) .run{padding:16px;border:1px solid #e5e7f1;border-radius:10px;margin:12px 0;background:#fdfdff}.research-workspace:has(.search-step-nav) .run p{font-size:.875rem}.research-workspace:has(.search-step-nav) progress{width:100%;height:7px;accent-color:#6366f1}.research-workspace:has(.search-step-nav) summary{font-size:.875rem;color:#6366f1;cursor:pointer}@media(max-width:650px){.research-workspace:has(.search-step-nav){padding:10px}.search-design-panel{padding:14px}.search-step-nav button{gap:5px;padding:8px 4px}.search-step-nav span{width:23px;height:23px}}
</style>
