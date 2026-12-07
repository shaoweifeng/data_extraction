<template>
  <section class="research-workspace">
    <header class="research-header">
      <div><p class="eyebrow">研究工作台</p><h1>{{ titles[stage] }}</h1>
        <p>{{ descriptions[stage] }}</p></div>
      <button :disabled="busy" @click="refresh">刷新</button>
    </header>
    <p v-if="error" role="alert" class="notice error">{{ error }}</p>
    <p v-if="message" role="status" class="notice success">{{ message }}</p>
    <p v-if="loading" class="notice">正在读取项目数据…</p>

    <template v-if="stage === 'SEARCH'">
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
    </template>

    <template v-if="stage === 'EXTRACT'">
      <div class="panel">
        <h2>批量导入研究级数据</h2>
        <p class="hint">按模板填写 UTF-8 CSV，每次最多 200 条、1 MB。每条需填写来源与原文证据；导入后全部为待审核状态。</p>
        <div class="actions"><button :disabled="busy" @click="downloadTemplate">下载 CSV 模板</button><label class="file-label">导入 CSV<input type="file" accept=".csv,text/csv" :disabled="busy" @change="importCsv" /></label></div>
      </div>
      <div class="panel">
        <h2>从项目全文定位候选</h2>
        <div class="grid">
          <label>全文<select v-model="assetId"><option value="">选择全文</option><option v-for="a in sources" :key="a.id" :value="a.id">#{{ a.id }} {{ a.filename }}</option></select></label>
          <label>PDF 实际页码<input v-model.number="sourcePage" type="number" min="1" /></label>
        </div>
        <div class="actions"><button :disabled="busy || !assetId" @click="scan">读取页面并识别候选</button>
          <label class="file-label">上传 PDF<input type="file" accept="application/pdf,.pdf" :disabled="busy" @change="upload" /></label></div>
        <p class="hint">可复用全文复筛中已就绪的 PDF。上传后由现有全文任务处理，完成后点击刷新。当前自动识别显式 RR/OR/HR 与 95% CI，其他数据可在下方手工提取。</p>
        <p v-if="sourcesTotal > sources.length" class="hint">共 {{ sourcesTotal }} 份全文；使用分页查看。</p>
        <div class="pager"><button :disabled="busy || sourceListPage <= 1" @click="sourceListPage--; refresh()">上一页</button><span>{{ sourceListPage }} / {{ sourcePages }}</span><button :disabled="busy || sourceListPage >= sourcePages" @click="sourceListPage++; refresh()">下一页</button></div>
        <template v-if="scanResult">
          <p class="notice">{{ scanResult.notice }}</p>
          <details open><summary>第 {{ scanResult.scanned_page }} 页原文</summary><pre class="source-text">{{ scanResult.text || '未提取到文字；扫描件需要 OCR。' }}</pre></details>
          <div v-for="(candidate, index) in scanResult.candidates" :key="index" class="run">
            <p>{{ candidate.effect_type }} {{ candidate.data.estimate }} [{{ candidate.data.ci_lower }}, {{ candidate.data.ci_upper }}]</p>
            <button :disabled="busy" @click="useCandidate(candidate)">填入待审核记录</button>
          </div>
          <p v-if="!scanResult.candidates.length" class="hint">未发现符合格式的候选，可根据本页原文手动填写。</p>
        </template>
      </div>
      <form class="panel" @submit.prevent="save">
        <h2>{{ editingId ? `编辑提取 #${editingId}（版本 ${editingVersion}）` : '新增研究级数据' }}</h2>
        <div class="grid">
          <label v-for="field in contextFields" :key="field.key">{{ field.label }}<input v-model="form[field.key]" required maxlength="100" /></label>
          <label>效应量<select v-model="form.effect_type"><option v-for="e in ['RR', 'OR', 'HR', 'MD', 'SMD']" :key="e">{{ e }}</option></select></label>
          <label>数据格式<select v-model="form.data.kind"><option value="estimate">效应量与 95% CI</option><option value="binary">两组事件数 / 总人数</option><option value="continuous">两组均值 / SD / 人数</option></select></label>
          <label v-for="field in dataFields" :key="field.key">{{ field.label }}<input v-model.number="form.data[field.key]" type="number" step="any" required /></label>
        </div>
        <p class="hint">两组数据固定按“干预组 / 对照组”计算。MD/SMD 为干预减对照；RR/OR 为干预相对对照。效应量输入仅支持正态近似的 95% CI。</p>
        <div class="grid"><label>原文来源文件名<input v-model="form.source.document" required /></label><label>原文位置<input v-model="form.source.location" required placeholder="page 3 Table 2" /></label></div>
        <p v-if="form.source.asset_id" class="hint">已绑定项目 PDF #{{ form.source.asset_id }} 第 {{ form.source.page }} 页，保存时校验引文文字。</p>
        <label>原文证据<textarea v-model="form.source.quote" minlength="8" maxlength="5000" rows="3" required /></label>
        <p class="hint">未绑定 PDF 时，来源属于人工声明，平台不能验证原文真实性。PDF 文字匹配也不代表语义和数值判断正确。</p>
        <label>状态<select v-model="form.status"><option value="draft">待审核</option><option value="confirmed">已核对，进入分析</option><option value="excluded">不用于分析</option></select></label>
        <label v-if="form.status === 'confirmed'" class="check"><input v-model="reviewConfirmed" type="checkbox" required />我已核对原文、数据、单位、效应方向、结局、时间点及研究归属</label>
        <div class="actions"><button class="primary" :disabled="busy">保存提取</button><button type="button" :disabled="busy" @click="resetForm">清空表单</button></div>
      </form>
    </template>

    <div v-if="stage !== 'SEARCH'" class="panel">
      <h2>{{ stage === 'META' ? '选择合并研究' : '已保存提取记录' }}</h2>
      <p v-if="!effects.length" class="empty">尚无提取记录，请先在“数据提取”中保存并审核数据。</p>
      <div class="table-scroll"><table v-if="effects.length"><thead><tr><th v-if="stage === 'META'">选择</th><th>研究 / 队列</th><th>结局与时间点</th><th>效应量</th><th>状态</th><th>来源</th><th v-if="stage === 'EXTRACT'">操作</th></tr></thead>
        <tbody><tr v-for="row in effects" :key="row.id"><td v-if="stage === 'META'"><input v-model="selected" type="checkbox" :value="row.id" :disabled="row.status !== 'confirmed' || busy" :aria-label="`选择 ${row.study_id}`" /></td><td>{{ row.study_id }}<small>{{ row.cohort_id }}</small></td><td>{{ row.outcome }}<small>{{ row.timepoint }}</small></td><td>{{ row.effect_type }}<small>{{ row.data.kind }}</small></td><td>{{ statusLabel(row.status) }}</td><td>{{ row.source.document }}<small>{{ row.source.location }}</small></td><td v-if="stage === 'EXTRACT'"><button :disabled="busy" @click="edit(row)">编辑</button></td></tr></tbody>
      </table></div>
      <div class="pager"><button :disabled="busy || effectPage <= 1" @click="effectPage--; refresh()">上一页</button><span>{{ effectPage }} / {{ effectPages }} 页 · 共 {{ effectsTotal }} 条</span><button :disabled="busy || effectPage >= effectPages" @click="effectPage++; refresh()">下一页</button></div>
    </div>

    <template v-if="stage === 'META'">
      <form class="panel" @submit.prevent="analyze">
        <h2>分析方案 · 已选择 {{ selected.length }} 条</h2>
        <div class="grid">
          <label>合成模型<select v-model="analysisForm.model"><option value="REML">随机效应 REML</option><option value="DL">随机效应 DL</option><option value="FE">固定效应（逆方差）</option></select></label>
          <label>推断方法<select v-model="analysisForm.test"><option value="knha" :disabled="analysisForm.model === 'FE'">Knapp–Hartung</option><option value="z">z</option></select></label>
          <label>二分类零单元格<select v-model="analysisForm.zero_policy"><option value="reject">拒绝，要求另行处理</option><option value="half_only0">含零研究的四格均加 0.5</option></select></label>
        </div>
        <p class="hint">需保持效应量、结局、时间点、比较方向和调整方式一致。重复研究或队列将阻止分析。双零事件及双全事件研究不在本入口合并。模型选择应有方法学依据。</p>
        <label class="check"><input v-model="planConfirmed" type="checkbox" required />我已确认合并集合、临床可比性、独立性及上述统计方案</label>
        <button class="primary" :disabled="busy || selected.length < 2 || analyses.some(r => active(r.status))">运行 Meta 分析</button>
      </form>
      <div class="panel">
        <h2>分析历史</h2><p v-if="!analyses.length" class="empty">运行后保存输入快照、配置、结果、程序及版本信息。</p>
        <article v-for="run in analyses" :key="run.id" class="run"><div class="row"><strong>分析 #{{ run.id }} · {{ run.config.model }} / {{ run.config.test }}</strong><span>{{ statusLabel(run.status) }}</span></div><p>{{ date(run.created_at) }}</p><p v-if="run.stale" class="warning">输入记录已修改；该结果仍对应旧快照，请重新分析。</p><p v-if="run.error" class="error-text">{{ run.error }}</p><button :disabled="busy" @click="viewAnalysis(run.id)">查看结果</button> <button v-if="retryable(run, 240)" :disabled="busy" @click="retryRun('analyses', run.id)">重试分析</button></article>
        <div class="pager"><button :disabled="busy || analysisPage <= 1" @click="analysisPage--; refresh()">上一页</button><span>{{ analysisPage }} / {{ analysisPages }}</span><button :disabled="busy || analysisPage >= analysisPages" @click="analysisPage++; refresh()">下一页</button></div>
      </div>
      <div v-if="analysisDetail?.status === 'completed'" class="panel">
        <h2>分析 #{{ analysisDetail.id }} 的结果</h2>
        <p v-if="analysisDetail.stale" class="notice warning">提取数据已变更，下面是历史版本结果。</p>
        <div class="metrics"><div><small>合并 {{ analysisDetail.config.effect_type }}</small><strong>{{ fmt(result.estimate) }}</strong><span>95% CI {{ fmt(result.ci_lower) }} – {{ fmt(result.ci_upper) }}</span></div><div><small>研究数量</small><strong>{{ result.k }}</strong></div><div><small>I²</small><strong>{{ fmt(result.I2) }}%</strong><span>τ² {{ fmt(result.tau2) }}</span></div><div><small>p 值</small><strong>{{ fmt(result.p_value) }}</strong></div></div>
        <p v-if="result.prediction_interval">预测区间：{{ fmt(result.prediction_interval.lower) }} – {{ fmt(result.prediction_interval.upper) }}</p>
        <p v-for="warning in result.warnings" :key="warning" class="notice warning">{{ warning }}</p>
        <img class="forest" :src="`data:image/png;base64,${result.forest_png_base64}`" alt="研究效应量及合并结果森林图" />
        <h3>逐一剔除分析</h3><div class="table-scroll"><table><thead><tr><th>剔除研究</th><th>合并效应</th><th>95% CI</th></tr></thead><tbody><tr v-for="row in result.leave_one_out" :key="row.omitted"><td>{{ row.omitted }}</td><td>{{ fmt(row.estimate) }}</td><td>{{ fmt(row.ci_lower) }} – {{ fmt(row.ci_upper) }}</td></tr></tbody></table></div>
        <p class="hint">{{ result.engine.R }} · metafor {{ result.engine.metafor }} · 输入 SHA-256：{{ analysisDetail.input_sha256 }}</p>
        <button class="primary" :disabled="busy" @click="downloadAnalysis">下载复现包（数据、结果、R 程序和森林图）</button>
      </div>
    </template>
  </section>
</template>

<script setup>
import { useRouter } from 'vue-router'
import { useScreeningStore } from '@/features/screening/store'
import SearchStrategyBuilder from './SearchStrategyBuilder.vue'
import SearchMigration from './SearchMigration.vue'
import SearchRecordList from './SearchRecordList.vue'
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { getResearch, postResearch, putEffect, uploadFulltext, downloadResearch, importExtractionCsv } from '../api'

const props = defineProps({ projectId: { type: Number, required: true }, stage: { type: String, required: true } })
const titles = { SEARCH: '文献检索', EXTRACT: '数据提取', META: 'Meta 分析' }
const descriptions = { SEARCH: '保存真实检索记录，并衔接已有初筛流程。', EXTRACT: '记录研究级数据，为每个效应量保留来源和审核历史。', META: '以已确认的数据运行可复现的两两 Meta 分析。' }
const error = ref(''), message = ref(''), busy = ref(false), loading = ref(false)
const searches = ref([]), searchPage = ref(1), searchPages = ref(1), searchDetail = ref(null), recordPage = ref(1)
const sources = ref([]), sourceListPage = ref(1), sourcePages = ref(1), sourcesTotal = ref(0)
const effects = ref([]), effectPage = ref(1), effectPages = ref(1), effectsTotal = ref(0)
const analyses = ref([]), analysisPage = ref(1), analysisPages = ref(1), analysisDetail = ref(null)
const selected = ref([]), assetId = ref(''), sourcePage = ref(1), scanResult = ref(null)
const editingId = ref(null), editingVersion = ref(null), reviewConfirmed = ref(false), planConfirmed = ref(false)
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
const analysisForm = ref({ model: 'REML', test: 'knha', zero_policy: 'reject' })
const blank = () => ({ study_id: '', cohort_id: '', outcome: '', timepoint: '', contrast: '', adjustment: 'unadjusted', effect_type: 'RR', data: { kind: 'estimate' }, source: { document: '', location: '', quote: '' }, status: 'draft' })
const form = ref(blank())
const contextFields = [{ key: 'study_id', label: '研究标识' }, { key: 'cohort_id', label: '独立队列标识' }, { key: 'outcome', label: '结局' }, { key: 'timepoint', label: '随访时间点' }, { key: 'contrast', label: '干预 / 对照定义' }, { key: 'adjustment', label: '调整方式' }]
const dataFields = computed(() => ({ estimate: [['estimate', '点估计'], ['ci_lower', '95% CI 下限'], ['ci_upper', '95% CI 上限']], binary: [['events_t', '干预组事件数'], ['total_t', '干预组总人数'], ['events_c', '对照组事件数'], ['total_c', '对照组总人数']], continuous: [['mean_t', '干预组均值'], ['sd_t', '干预组 SD'], ['n_t', '干预组人数'], ['mean_c', '对照组均值'], ['sd_c', '对照组 SD'], ['n_c', '对照组人数']] }[form.value.data.kind] || []).map(([key, label]) => ({ key, label })))
const result = computed(() => analysisDetail.value?.result || {})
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
    if (props.stage === 'SEARCH') {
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
    } else {
      const data = await getResearch('effects/', { project_id, page: effectPage.value, page_size: 100 })
      if (disposed) return
      effects.value = data.items; effectPages.value = data.pages; effectsTotal.value = data.total
      if (props.stage === 'EXTRACT') {
        const sourceData = await getResearch('sources/', { project_id, page: sourceListPage.value })
        if (disposed) return
        sources.value = sourceData.items; sourcePages.value = sourceData.pages; sourcesTotal.value = sourceData.total
      } else {
        const data = await getResearch('analyses/', { project_id, page: analysisPage.value, page_size: 20 })
        if (disposed) return
        analyses.value = data.items; analysisPages.value = data.pages
        if (analysisDetail.value) await viewAnalysis(analysisDetail.value.id)
      }
    }
  } catch (e) { if (!disposed) error.value = e.response?.data?.error || e.message }
  finally { refreshing = false; if (!disposed) loading.value = false }
}
async function viewSearch(id, page = 1) { await actionUnlessBusy(async () => { const data = await getResearch(`searches/${id}/`, { page, page_size: 20 }); if (!disposed) { searchDetail.value = data; recordPage.value = page } }) }
async function viewAnalysis(id) { await actionUnlessBusy(async () => { const data = await getResearch(`analyses/${id}/`); if (!disposed) analysisDetail.value = data }) }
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
const scan = () => action(async () => { scanResult.value = await postResearch('candidates/', { project_id: props.projectId, asset_id: assetId.value, page: sourcePage.value }) })
const upload = event => action(async () => { const file = event.target.files?.[0]; if (!file) return; await uploadFulltext(props.projectId, file); message.value = '已上传，全文处理完成后请刷新。'; event.target.value = ''; await refresh() })
function resetForm() { editingId.value = null; editingVersion.value = null; reviewConfirmed.value = false; form.value = blank() }
function useCandidate(row) { resetForm(); form.value.effect_type = row.effect_type; form.value.data = { ...row.data }; form.value.source = { ...row.source, location: `page ${row.source.page}` } }
function edit(row) { form.value = JSON.parse(JSON.stringify(row)); editingId.value = row.id; editingVersion.value = row.version; reviewConfirmed.value = false }
const save = () => action(async () => {
  const payload = { ...form.value, project_id: props.projectId, review_confirmed: reviewConfirmed.value, expected_version: editingVersion.value }
  if (editingId.value) await putEffect(editingId.value, payload); else await postResearch('effects/', payload)
  resetForm(); await refresh(); message.value = '提取记录已保存。'
})
const analyze = () => action(async () => {
  const data = await postResearch('analyses/', { project_id: props.projectId, effect_ids: selected.value, ...analysisForm.value, plan_confirmed: planConfirmed.value })
  analysisPage.value = 1; await refresh(); await viewAnalysis(data.id)
})
const downloadAnalysis = () => action(() => downloadResearch(`analyses/${analysisDetail.value.id}/download/`, `meta-analysis-${analysisDetail.value.id}.zip`))
const downloadTemplate = () => action(() => downloadResearch('effects/csv/', 'extraction-template.csv'))
const importCsv = event => action(async () => { const file = event.target.files?.[0]; if (!file) return; const data = await importExtractionCsv(props.projectId, file); effectPage.value = 1; event.target.value = ''; await refresh(); message.value = `${data.message} 共 ${data.count} 条。` })
watch(() => analysisForm.value.model, value => { if (value === 'FE') analysisForm.value.test = 'z'; planConfirmed.value = false })
watch(analysisForm, () => { planConfirmed.value = false }, { deep: true })
watch(selected, () => { planConfirmed.value = false }, { deep: true })
watch(form, () => { reviewConfirmed.value = false }, { deep: true })
onMounted(async () => { await refresh(); if (runningSearch.value) { searchStep.value = 1; if (runningSearch.value.provenance?.purpose === 'preview') await openPreviewRun(runningSearch.value) }; if (disposed) return; timer = setInterval(() => { if (!busy.value && (runningSearch.value || active(currentPreview.value?.status) || analyses.value.some(r => active(r.status)))) refresh(true) }, 2500) })
onBeforeUnmount(() => { disposed = true; clearInterval(timer) })
</script>

<style scoped>
.research-workspace{padding:28px;overflow:auto;width:100%;font-size:16px;color:#1e293b;background:#f8fafc}.research-header{display:flex;justify-content:space-between;align-items:center;gap:20px;margin-bottom:22px}.research-header h1{font-size:1.6rem;margin:5px 0}.research-header p{color:#64748b;margin:6px 0}.eyebrow{font-size:.875rem;font-weight:600;color:#6366f1!important}.panel{background:white;border:1px solid #e2e8f0;border-radius:12px;padding:24px;margin-bottom:20px}.panel h2{font-size:1.1rem;margin:0 0 18px}.panel h3{font-size:1rem}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:16px}.panel label{display:flex;flex-direction:column;gap:7px;margin-bottom:14px;font-size:.9rem}.panel input,.panel select,.panel textarea{border:1px solid #cbd5e1;border-radius:7px;padding:10px;font:inherit;max-width:100%;background:white}.panel textarea{width:100%;resize:vertical}.check{flex-direction:row!important;align-items:center}.check input{width:auto}button,.file-label{border:1px solid #cbd5e1;border-radius:7px;background:white;padding:9px 15px;cursor:pointer;font:inherit;font-size:.9rem}button:hover{background:#f1f5f9}button:disabled{opacity:.5;cursor:not-allowed}.primary{background:#4f46e5;color:white;border-color:#4f46e5}.primary:hover{background:#4338ca}.actions,.pager,.row{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.row{justify-content:space-between}.actions{margin-top:15px}.pager{margin-top:18px;justify-content:center;font-size:.875rem}.run{padding:16px 0;border-bottom:1px solid #e2e8f0}.run p{margin:9px 0;overflow-wrap:anywhere}.badge{background:#eef2ff;color:#4338ca;padding:5px 9px;border-radius:5px;font-size:.875rem}.hint{font-size:.875rem;line-height:1.7;color:#64748b;overflow-wrap:anywhere}.notice{padding:12px 16px;border-radius:7px;background:#eef2ff;line-height:1.7}.error{background:#fef2f2;color:#b91c1c}.success{background:#ecfdf5;color:#047857}.warning{color:#92400e;background:#fffbeb;padding:10px;border-radius:6px}.error-text{color:#b91c1c}.empty{padding:24px;color:#64748b;text-align:center}.source-text{white-space:pre-wrap;max-height:350px;overflow:auto;font:inherit;font-size:.875rem;background:#f8fafc;padding:16px}.abstract{white-space:pre-wrap;line-height:1.7}.table-scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}th,td{text-align:left;padding:12px;border-bottom:1px solid #e2e8f0;min-width:90px}td small{display:block;color:#64748b;margin-top:5px}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:16px}.metrics>div{background:#f8fafc;padding:18px;border-radius:8px}.metrics small,.metrics span{display:block;color:#64748b;font-size:.875rem}.metrics strong{display:block;font-size:1.7rem;margin:8px 0}.forest{max-width:100%;height:auto}.file-label{margin-bottom:0!important}.file-label input{max-width:220px;padding:0;border:0}@media(max-width:700px){.research-workspace{padding:14px}.panel{padding:16px}.research-header{align-items:flex-start}}
</style>
<style scoped>
.search-step-nav{display:flex;gap:0;background:#fff;border:1px solid #e4e7f0;border-radius:12px;padding:10px;margin:0 0 20px}.search-step-nav button{flex:1;display:flex;align-items:center;justify-content:center;gap:10px;border:0;background:none;padding:10px;color:#64748b;font-size:.875rem}.search-step-nav span{display:grid;place-items:center;width:28px;height:28px;border-radius:50%;background:#f1f5f9;color:#64748b}.search-step-nav .current{background:#eef2ff;color:#4f46e5;border-radius:8px;font-weight:600}.search-step-nav .current span{background:#6366f1;color:white}.search-design-panel{border:1px solid #e4e7f0;border-radius:14px;padding:24px;background:white}.search-title{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:18px}.search-title h2{margin:0;font-size:1.05rem}.search-title span{font-size:.875rem;color:#64748b}.search-execute textarea{font-family:ui-monospace,monospace;font-size:.875rem}.research-workspace:has(.search-step-nav){background:#f7f8fc;padding:24px;max-width:1480px;margin:auto}.research-workspace:has(.search-step-nav) .research-header h1{font-size:1.4rem;color:#1e293b}.research-workspace:has(.search-step-nav) .panel{border-color:#e4e7f0;border-radius:12px;box-shadow:none}.research-workspace:has(.search-step-nav) .primary{background:#6366f1;border-color:#6366f1}.research-workspace:has(.search-step-nav) button{font-size:.875rem}.research-workspace:has(.search-step-nav) label{font-size:.875rem}.research-workspace:has(.search-step-nav) .run{padding:16px;border:1px solid #e5e7f1;border-radius:10px;margin:12px 0;background:#fdfdff}.research-workspace:has(.search-step-nav) .run p{font-size:.875rem}.research-workspace:has(.search-step-nav) progress{width:100%;height:7px;accent-color:#6366f1}.research-workspace:has(.search-step-nav) summary{font-size:.875rem;color:#6366f1;cursor:pointer}@media(max-width:650px){.research-workspace:has(.search-step-nav){padding:10px}.search-design-panel{padding:14px}.search-step-nav button{gap:5px;padding:8px 4px}.search-step-nav span{width:23px;height:23px}}
</style>
