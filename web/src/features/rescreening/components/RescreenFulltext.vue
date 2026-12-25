<template>
  <div class="fulltext-step rs-step-surface">
    <div class="step-header">
      <div
        class="step-icon-wrap"
        style="background: linear-gradient(135deg, #6366f1, #8b5cf6)"
      >
        <i class="fas fa-link"></i>
      </div>
      <div>
        <h3 class="step-title">全文查找绑定</h3>
        <p class="step-subtitle">
          自动查找已有或开放全文，查看、更改或手动上传文献对应的 PDF
        </p>
      </div>
      <div class="status-cards">
        <div class="status-card">
          <span class="status-num">{{ ws.state.info.counts.total }}</span><span class="status-label">全部</span>
        </div>
        <div class="status-card status-card--bound">
          <span class="status-num">{{
            ws.state.info.counts.bound ?? ws.state.info.counts.ready
          }}</span><span class="status-label">已绑定全文</span>
        </div>
        <div class="status-card status-card--unbound">
          <span class="status-num">{{ ws.state.info.counts.missing ?? '—' }}</span><span class="status-label">未绑定全文</span>
        </div>
      </div>
    </div>
    <input
      ref="uploadInput"
      type="file"
      accept=".pdf"
      hidden
      :disabled="blocked"
      @change="uploadForReference"
    />
    <div class="ref-list-section">
      <div class="ref-list-header">
        <h4>全文绑定列表</h4>
        <div class="rs-actions"><span class="ref-stats">共 {{ ws.state.info.counts.total }} 篇</span><button class="btn-link" @click="showResults()">查看结果</button></div>
      </div>
      <RescreenReferenceList
        variant="fulltext"
        selectable
        @open="open"
        @replace="replace"
        @lookup="row => lookup('online', row)"
        @choose="chooseExisting"
      >
        <template #selection-actions>
          <button type="button" class="primary" :disabled="blocked || !canBatchLookup" :title="batchLimitHint" @click="batchLookup()">批量在线查找</button>
          <label class="batch-download" title="单篇和批量在线查找共用此设置；勾选后尝试下载许可允许的开放全文"><input v-model="autoDownload" type="checkbox" :disabled="blocked" /><span>自动下载</span></label>
          <span v-if="ws.state.selected.length > ws.state.info.capabilities.max_lookup" class="rs-warning">单次查找最多 {{ ws.state.info.capabilities.max_lookup }} 篇，请分批选择并执行</span>
        </template>
      </RescreenReferenceList>
    </div>
    <div v-if="ws.state.detail" class="preview-drawer">
      <div class="drawer-head">
        <div>
          <h4>全文详情</h4>
          <p>{{ ws.state.detail.title }}</p>
        </div>
        <div class="rs-actions">
          <span
            class="tag"
            :class="ws.state.detail.pdf_url ? 'tag-green' : 'tag-gray'"
          >{{ fulltextLabel(ws.state.detail.fulltext_status) }}</span><button class="btn-link" @click="ws.clearReference()">
            关闭
          </button>
        </div>
      </div>
      <div class="drawer-body">
        <template v-if="safePdfUrl(ws.state.detail.pdf_url)">
          <div class="pdf-toolbar">
            <span><i class="fas fa-file-pdf"></i>已绑定全文</span><button :disabled="blocked" @click="replace(ws.state.detail)">
              更改全文
            </button>
          </div>
          <div class="pdf-preview-real">
            <RescreenPdf :url="ws.state.detail.pdf_url" fit-page />
          </div>
        </template>
        <div v-else class="manual-upload-box">
          <i class="fas fa-cloud-upload-alt"></i><strong>当前文献尚无可读全文</strong>
          <p>仅为当前文献上传一个 PDF，校验与提取完成后确认绑定。</p>
          <button
            class="btn-primary"
            :disabled="blocked"
            @click="replace(ws.state.detail)"
          >
            上传 PDF
          </button>
        </div>
        <div v-if="assetId" class="rs-inset rs-toolbar">
          <span>待绑定全文：{{ selectedAsset?.original_filename || '所选 PDF' }} ·
            {{ label(selectedAsset?.status || 'pending') }}</span><button
            class="primary"
            :disabled="blocked || selectedAsset?.status !== 'ready'"
            @click="bind"
          >
            确认绑定
          </button>
        </div>
        <div class="rs-toolbar binding-tools">
          <button
            :disabled="blocked || !ws.state.detail.asset_id"
            @click="unbind"
          >
            解除当前绑定
          </button><button @click="chooseExisting(ws.state.detail)">选择已有 PDF</button>
        </div>
        <form class="rs-toolbar rs-inset" @submit.prevent="manual">
          <input
            v-model="manualUrl"
            type="url"
            maxlength="2000"
            placeholder="记录全文页面链接（不会自动访问）"
            required
          /><button :disabled="blocked">记录外链</button>
        </form>
      </div>
    </div>
    <RescreenDialog
      :open="advancedOpen"
      :class="{ 'lookup-results-dialog': dialogMode === 'results' }"
      :title="dialogMode === 'assets' ? '选择已有 PDF' : '全文查找结果'"
      :subtitle="''"
      :icon="dialogMode === 'assets' ? 'fas fa-file-pdf' : 'fas fa-search'"
      wide
      @close="advancedOpen = false"
    >
      <div class="fulltext-dialog-content">
        <section v-if="dialogMode === 'assets'" class="pdf-picker">
          <p v-if="ws.state.error" class="rs-warning" role="alert">{{ ws.state.error }}</p>
          <div class="rs-section-title"><span class="rs-muted">选择当前项目已上传的 PDF，绑定到上方文献</span><button :disabled="blocked" @click="ws.read(() => ws.loadAssets())">刷新</button></div>
          <div v-if="!ws.state.assets.items.length" class="picker-empty">
            <i class="far fa-file-pdf"></i><strong>暂无已上传的 PDF</strong>
            <p>可关闭弹窗，使用该文献右侧的“上传”添加 PDF。</p>
          </div>
          <article v-for="asset in ws.state.assets.items" :key="asset.id" class="pdf-choice">
            <i class="fas fa-file-pdf"></i>
            <div class="pdf-choice-info"><strong>{{ asset.original_filename }}</strong><small>{{ asset.page_count || '—' }} 页 · {{ (asset.size_bytes / 1048576).toFixed(1) }} MB · {{ label(asset.status) }}</small><small v-if="asset.error_message" class="rs-warning">{{ asset.error_message }}</small></div>
            <a v-if="asset.download_url" :href="asset.download_url" target="_blank" rel="noopener">预览</a>
            <button class="primary" :disabled="blocked || asset.status !== 'ready'" @click="chooseAsset(asset)">绑定此 PDF</button>
          </article>
          <RescreenPagination :page="ws.state.assets" :disabled="blocked" @change="(p, s) => ws.read(() => ws.loadAssets(p, s))" />
        </section>
        <section v-if="dialogMode === 'results'" class="lookup-results">
          <p v-if="ws.state.error" class="rs-warning" role="alert">{{ ws.state.error }}</p>
          <div class="lookup-toolbar">
            <label class="lookup-selector">批次
              <select :value="ws.state.lookupId || ''" :disabled="lookupLoading || !ws.state.lookups.items.length" aria-label="选择查找批次" @change="selectLookup(Number($event.target.value))">
                <option v-for="job in ws.state.lookups.items" :key="job.id" :value="job.id">#{{ job.project_number ?? '—' }} · {{ label(job.status) }} · {{ job.total }} 篇</option>
              </select>
            </label>
            <div v-if="ws.state.lookups.pages > 1" class="lookup-history-links">
              <button :disabled="lookupLoading || ws.state.lookups.page <= 1" @click="historyPage(-1)">较新批次</button>
              <button :disabled="lookupLoading || ws.state.lookups.page >= ws.state.lookups.pages" @click="historyPage(1)">更早批次</button>
            </div>
            <span class="lookup-toolbar-spacer"></span>
            <button :disabled="ws.state.working || lookupLoading" @click="ws.read(() => ws.refresh())">刷新</button>
            <template v-if="selectedLookup">
              <button v-if="['pending', 'running'].includes(selectedLookup.status)" :disabled="ws.state.working" @click="ws.action(() => ws.api.lookupAction(selectedLookup.id, 'cancel'))">停止查找</button>
              <button v-else-if="selectedLookup.mode !== 'manual' && ['failed', 'cancelled', 'completed'].includes(selectedLookup.status) && ((selectedLookup.counts.failed || 0) + (selectedLookup.counts.not_found || 0) + (selectedLookup.counts.cancelled || 0) > 0)" :disabled="blocked" @click="ws.action(() => ws.api.lookupAction(selectedLookup.id, 'retry'))">重试未完成项</button>
            </template>
          </div>
          <div v-if="selectedLookup" class="lookup-overview">
            <div class="lookup-progress-line">
              <span class="lookup-status" :class="'lookup-status--' + selectedLookup.status">{{ label(selectedLookup.status) }}</span>
              <progress class="lookup-progress" :value="selectedLookup.processed" :max="selectedLookup.total || 1" :aria-label="`批次 ${selectedLookup.project_number ?? '—'} 查找进度`"></progress>
              <span>{{ selectedLookup.processed }} / {{ selectedLookup.total }} 篇 · {{ lookupPercent(selectedLookup) }}%</span>
            </div>
            <div class="lookup-totals">
              <span v-for="(name, status) in outcomeLabels" :key="status">
                {{ name }} <b>{{ selectedLookup.counts[status] || 0 }}</b>
              </span>
              <span class="lookup-expand-hint">点击文献展开详情</span>
            </div>
            <p v-if="selectedLookup.error_message" class="rs-warning">{{ selectedLookup.error_message }}</p>
          </div>
          <p v-if="!ws.state.lookups.items.length" class="rs-empty">暂无查找记录，请先选择文献进行在线查找。</p>
          <template v-if="ws.state.lookupId">
            <div class="lookup-column-head"><span>文献</span><span>原文入口</span><span>状态</span><span>候选数</span></div>
            <div class="lookup-document-list" :aria-busy="lookupLoading">
              <details
                v-for="item in ws.state.lookupItems.items"
                :key="item.id"
                class="lookup-item"
              >
                <summary class="lookup-item-summary">
                  <i class="fas fa-chevron-right lookup-chevron" aria-hidden="true"></i>
                  <strong :title="item.title">{{ item.title || '未命名文献' }}</strong>
                  <a
                    v-if="firstLink(item)" class="lookup-link" :href="safeLink(firstLink(item)[1])"
                    target="_blank" rel="noopener noreferrer" @click.stop
                  >
                    {{ item.resolver_notes?.title === 'title_match' ? '题名匹配' : firstLink(item)[0] }}
                    <i class="fas fa-external-link-alt" aria-hidden="true"></i>
                  </a>
                  <span v-else class="lookup-no-link">—</span>
                  <span class="lookup-status" :class="'lookup-status--' + item.status">{{ lookupOutcome(item) }}</span>
                  <span class="lookup-candidate-count">{{ item.candidates.length }}</span>
                </summary>
                <div class="lookup-item-body">
                  <p v-if="item.resolver_notes?.title === 'title_match'" class="rs-warning">题名匹配，请核对作者、年份及来源。</p>
                  <div v-if="firstLink(item)" class="lookup-links">
                    <a
                      v-for="(url, name) in item.article_links" :key="name" :href="safeLink(url)"
                      target="_blank" rel="noopener noreferrer"
                    >{{ name }} ↗</a>
                  </div>
                  <p v-if="item.error_message" class="rs-warning">{{ item.error_message }}</p>
                  <details v-if="Object.keys(item.resolver_messages || {}).length">
                    <summary>查看来源查找情况</summary>
                    <p v-for="(message, source) in item.resolver_messages" :key="source" class="rs-muted">
                      {{ sourceName(source) }}：{{ message }}
                    </p>
                  </details>
                  <p v-if="!item.candidates.length" class="rs-muted">
                    {{ firstLink(item) ? '暂无 PDF 候选，可打开上方链接查看并手动上传。' : '暂无候选，可手工上传全文。' }}
                  </p>
                  <div
                    v-for="candidate in item.candidates"
                    :key="candidate.id"
                    class="rs-candidate"
                  >
                    <div class="lookup-candidate-info">
                      <strong :title="candidate.title || candidate.source">{{ candidate.title || candidate.source }}</strong>
                      <div class="lookup-candidate-meta">
                        <small :title="candidate.acquisition_route">{{ sourceName(candidate.source) }} · {{ candidate.license || '未标注许可' }} ·
                          {{ candidate.document_kind === 'preprint' ? '预印本 · 待核对版本' : candidate.downloading ? '下载中' : candidate.error_code === 'license_not_allowed' ? '仅供查看' : label(candidate.status) }}</small>
                        <a v-if="candidate.url" :href="safeLink(candidate.url)" target="_blank" rel="noopener noreferrer">查看来源页面</a>
                        <span v-if="candidate.error_message" class="rs-warning lookup-candidate-warning" :title="candidate.error_message">{{ candidate.error_message }}</span>
                      </div>
                    </div>
                    <div class="lookup-candidate-actions">
                      <div v-if="candidate.asset_id && candidate.status !== 'bound'" class="lookup-bind-action" :title="bindingDisabledReason">
                        <button :disabled="blocked" @click="confirm(candidate, item)">确认绑定</button>
                        <p v-if="bindingDisabledReason" class="lookup-confirm-hint" role="status">{{ bindingDisabledReason }}</p>
                      </div>
                      <button
                        v-if="
                          !candidate.asset_id && candidate.can_download
                        "
                        :disabled="blocked"
                        @click="download(candidate, item)"
                      >
                        下载 PDF
                      </button>
                    </div>
                  </div>
                </div>
              </details>
            </div>
            <RescreenPagination
              :page="ws.state.lookupItems"
              @change="
                (p, s) => ws.read(() => ws.loadLookup(ws.state.lookupId, p, s))
              "
            />
          </template>
        </section>
      </div>
    </RescreenDialog>
  </div>
</template>
<script setup>
import { computed, inject, onMounted, ref } from 'vue'
import { label, fulltextLabel, safePdfUrl } from '../state'
import RescreenPdf from './RescreenPdf.vue'
import RescreenReferenceList from './RescreenReferenceList.vue'
import RescreenPagination from './RescreenPagination.vue'
import RescreenDialog from './RescreenDialog.vue'
const ws = inject('rescreen')
function lookupPercent(job) {
  return job.total ? Math.min(100, Math.round((job.processed || 0) * 100 / job.total)) : 0
}
const assetId = ref('')
const uploadInput = ref(null)
const pendingReference = ref(null)
const advancedOpen = ref(false)
const dialogMode = ref('results')
const lookupLoading = ref(false)
const selectedLookup = computed(() => ws.state.lookups.items.find(job => job.id === ws.state.lookupId))
async function selectLookup(id) {
  if (lookupLoading.value) return
  const previousId = ws.state.lookupId
  lookupLoading.value = true
  try {
    const result = await ws.read(() => ws.loadLookup(id, 1))
    if (!result) ws.state.lookupId = previousId
  } finally { lookupLoading.value = false }
}
async function historyPage(direction) {
  if (lookupLoading.value) return
  lookupLoading.value = true
  try {
    await ws.read(async () => {
      const page = await ws.loadLookups(ws.state.lookups.page + direction)
      if (page?.items.length) await ws.loadLookup(page.items[0].id, 1)
    })
  } finally { lookupLoading.value = false }
}
const selectedAsset = computed(() =>
  ws.state.assets.items.find((asset) => asset.id === Number(assetId.value)),
)
async function replace(row) {
  if (blocked.value) return
  if (ws.state.detail?.id !== row.id) {
    const detail = await ws.read(() => ws.selectReference(row.id))
    if (!detail || detail.id !== row.id) return
  }
  pendingReference.value = {
    id: row.id,
    input_version: ws.state.detail.input_version,
  }
  uploadInput.value?.click()
}
async function uploadForReference(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  const reference = pendingReference.value
  pendingReference.value = null
  if (!file || !reference || blocked.value) return
  const result = await ws.upload([file], true, false)
  if (!result || ws.state.detail?.id !== reference.id) return
  assetId.value = result.assets?.[0]?.id || ''
  await ws.read(() => ws.loadAssets(1))
  ws.state.notice =
    'PDF 已上传，校验与提取完成后点击“确认绑定”。原全文在确认前保持不变。'
}
const outcomeLabels = computed(() => {
  const manual = selectedLookup.value?.mode === 'manual'
  return {
    bound: '已绑定',
    found: manual ? '已记录外链' : '有 PDF 候选',
    not_found: manual ? '无外链' : '无 PDF 候选',
    failed: '失败',
  }
})
function lookupOutcome(item) {
  if (item.candidates.some(c => c.downloading)) return '下载中'
  return outcomeLabels.value[item.status] || label(item.status)
}
function firstLink(item) {
  return Object.entries(item.article_links || {})[0]
}
function sourceName(source) { return ({v12: '全文查找 v1.2', title: '题名核对', local: '项目已有全文', europe_pmc: 'Europe PMC', unpaywall: 'Unpaywall', semantic_scholar: 'Semantic Scholar', crossref: 'Crossref', manual_link: '手工链接'})[source] || source }
const manualUrl = ref('')
const blocked = computed(() => ws.state.working || ws.state.info.busy)
const bindingDisabledReason = computed(() => {
  if (ws.state.working) return '正在处理操作，请稍候再绑定。'
  if (!ws.state.info.busy) return ''
  if (ws.state.lookups.items.some(job => ['pending', 'running', 'cancelling'].includes(job.status))) {
    return '全文查找正在进行，任务结束后即可确认绑定。'
  }
  return '当前项目有任务正在运行，结束后即可确认绑定。'
})
const autoDownload = ref(true)
const batchLimitHint = computed(() => `选择会跨页保留，每批最多 ${ws.state.info.capabilities.max_lookup} 篇`)
const canBatchLookup = computed(() => ws.state.selected.length > 0 && ws.state.selected.length <= ws.state.info.capabilities.max_lookup)
function batchLookup() {
  if (blocked.value || !canBatchLookup.value) return
  return submitLookup('online', [...ws.state.selected], autoDownload.value, null)
}
onMounted(() => ws.read(() => Promise.all([ws.loadAssets(), ws.loadLookups()])))
async function showResults(row) {
  dialogMode.value = 'results'
  ws.state.lookupReferenceId = row?.id || null
  ws.state.lookupId = null
  await ws.read(async () => {
    const jobs = await ws.loadLookups(1)
    if (jobs?.items?.length) await ws.loadLookup(jobs.items[0].id)
    advancedOpen.value = true
  })
}
async function chooseExisting(row) {
  assetId.value = ''
  ws.state.lookupReferenceId = null
  dialogMode.value = 'assets'
  const detail = await ws.read(() => ws.selectReference(row.id))
  if (!detail) return
  await ws.read(() => ws.loadAssets(1))
  advancedOpen.value = true
}
function open(row) {
  assetId.value = ''
  ws.read(() => ws.selectReference(row.id))
}
async function lookup(mode, row) {
  return submitLookup(mode, [row.id], mode === 'online' && autoDownload.value, row.id)
}
async function submitLookup(mode, ids, download, referenceId) {
  const payload = {
    ids,
    mode,
    download,
    auto_bind: true,
  }
  await ws.action(
    async () => {
      const job = await ws.keyed('lookup', payload, (key) =>
        ws.api.lookupStart(ws.state.projectId, payload, key),
      )
      dialogMode.value = 'results'
      ws.state.lookupReferenceId = referenceId
      await ws.loadLookups(1)
      await ws.loadLookup(job.id)
      advancedOpen.value = true
    },
    '查找任务已提交，可在结果中查看每篇文献的进度。',
  )
}
async function chooseAsset(asset) {
  assetId.value = asset.id
  await bind()
  if (!ws.state.error) advancedOpen.value = false
}
function bind() {
  const detail = ws.state.detail
  return ws.action(async () => {
    await ws.api.binding(detail.id, {
      asset_id: Number(assetId.value),
      expected_version: detail.input_version,
      expected_revision: ws.state.info.revision,
    })
    await ws.selectReference(detail.id)
  }, '已绑定全文；旧建议及审核保留为历史。')
}
function unbind() {
  if (!window.confirm('解除当前全文绑定？已有结果将需要重新确认。')) return
  assetId.value = ''
  const detail = ws.state.detail
  ws.action(async () => {
    await ws.api.binding(detail.id, {
      asset_id: null,
      expected_version: detail.input_version,
      expected_revision: ws.state.info.revision,
    })
    await ws.selectReference(detail.id)
  })
}
function manual() {
  const payload = {
    ids: [ws.state.detail.id],
    mode: 'manual',
    manual_url: manualUrl.value,
  }
  ws.action(
    () =>
      ws.keyed('manual', payload, (key) =>
        ws.api.lookupStart(ws.state.projectId, payload, key),
      ),
    '外链已记录，不会自动访问该页面。',
  )
}
function confirm(candidate, item) {
  if (blocked.value) return
  ws.action(
    () => ws.api.confirmCandidate(candidate.id, item.input_version),
    '候选已绑定。',
  )
}
function download(candidate, item) {
  if (blocked.value || !candidate.can_download || candidate.asset_id) return
  const payload = {
    ids: [item.reference_id],
    mode: 'download',
    candidate_id: candidate.id,
  }
  ws.action(() =>
    ws.keyed('download', payload, (key) =>
      ws.api.lookupStart(ws.state.projectId, payload, key),
    ), '已提交下载，校验完成后可在当前文献下确认绑定。',
  )
}
function safeLink(url) {
  return /^https?:\/\//i.test(url) ? url : undefined
}
</script>
<style scoped>
.fulltext-step {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.step-header {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 16px;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
}
.step-icon-wrap {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  flex-shrink: 0;
}
.step-title {
  font-size: 1rem;
  font-weight: 600;
  color: #1e293b;
  margin: 0;
}
.step-subtitle {
  font-size: 0.75rem;
  color: #64748b;
  margin: 0;
}
.status-cards {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
}
.status-card {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 12px 14px;
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.status-num {
  font-size: 1.35rem;
  font-weight: 800;
  color: #1e293b;
}
.status-label {
  font-size: 0.76rem;
  color: #64748b;
}
.status-card--bound {
  border-color: #bbf7d0;
  background: #f0fdf4;
}
.status-card--failed {
  border-color: #fecaca;
  background: #fff7f7;
}
.ref-list-section,
.preview-drawer {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  overflow: hidden;
}
.ref-list-header,
.drawer-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14px 16px;
  border-bottom: 1px solid #f1f5f9;
  gap: 12px;
}
.empty-ref-list {
  min-height: 132px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  color: #94a3b8;
  border-top: 1px solid #f1f5f9;
}
.empty-ref-list i {
  font-size: 1.8rem;
  color: #cbd5e1;
}
.empty-ref-list p {
  margin: 0;
  color: #64748b;
  font-weight: 600;
}
.empty-ref-list span {
  font-size: 0.76rem;
}
.ref-list-header h4,
.drawer-head h4 {
  margin: 0;
  font-size: 0.88rem;
  font-weight: 600;
  color: #1e293b;
}
.ref-stats,
.drawer-head p {
  font-size: 0.75rem;
  color: #64748b;
  margin: 3px 0 0;
}
.ref-table-wrap {
  overflow-x: auto;
  max-height: 360px;
  overflow-y: auto;
}
.ref-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.8rem;
}
.ref-table th {
  padding: 8px 12px;
  background: #f8fafc;
  color: #64748b;
  font-weight: 500;
  text-align: left;
  border-bottom: 1px solid #e2e8f0;
  position: sticky;
  top: 0;
}
.ref-table td {
  padding: 9px 12px;
  border-bottom: 1px solid #f1f5f9;
  color: #334155;
  vertical-align: middle;
}
.ref-table tr.selected td {
  background: #f8f7ff;
}
.center {
  text-align: center !important;
}
.ref-title-text {
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-weight: 600;
  color: #334155;
}
.ref-meta {
  font-size: 0.72rem;
  color: #94a3b8;
  margin-top: 3px;
}
.source-meta {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 4px;
  font-size: 0.72rem;
  color: #64748b;
}
.source-meta i {
  color: #10b981;
}
.lookup-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 4px;
  font-size: 0.72rem;
  color: #2563eb;
  text-decoration: none;
}
.lookup-link:hover {
  text-decoration: underline;
}
.error-text {
  font-size: 0.72rem;
  color: #dc2626;
  margin-top: 4px;
}
.tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 0.72rem;
  font-weight: 500;
}
.tag-green {
  background: #d1fae5;
  color: #065f46;
}
.tag-gray {
  background: #f1f5f9;
  color: #64748b;
}
.tag-red {
  background: #fee2e2;
  color: #991b1b;
}
.op-cell {
  white-space: nowrap;
}
.btn-primary {
  padding: 8px 18px;
  background: #6366f1;
  color: #fff;
  border: none;
  border-radius: 8px;
  cursor: pointer;
  font-size: 0.85rem;
  display: flex;
  align-items: center;
  gap: 6px;
  transition: background 0.15s;
  font-weight: 600;
}
.btn-primary:hover:not(:disabled) {
  background: #4f46e5;
}
.btn-primary:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.btn-link {
  background: none;
  border: none;
  color: #6366f1;
  cursor: pointer;
  font-size: 0.78rem;
  padding: 0 4px;
  text-decoration: underline;
}
.drawer-body {
  padding: 14px;
}
.pdf-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  background: #2d2d44;
  color: #c4c4d4;
  border-radius: 10px 10px 0 0;
  font-size: 0.78rem;
}
.pdf-toolbar i {
  color: #ef4444;
}
.pdf-toolbar button {
  border: 0;
  border-radius: 6px;
  background: #3d3d5c;
  color: #fff;
  padding: 5px 10px;
  cursor: pointer;
}
.pdf-preview-real {
  height: 320px;
  background: #1e1e2e;
  border-radius: 0 0 10px 10px;
  overflow: hidden;
}
.manual-upload-box {
  height: 220px;
  border: 1px dashed #cbd5e1;
  background: #f8fafc;
  border-radius: 10px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 9px;
  text-align: center;
  color: #64748b;
}
.manual-upload-box i {
  font-size: 2rem;
  color: #94a3b8;
}
.manual-upload-box p {
  margin: 0;
  font-size: 0.8rem;
}
.manual-actions {
  display: flex;
  gap: 10px;
  align-items: center;
  justify-content: center;
}
.btn-secondary {
  padding: 8px 14px;
  background: #fff;
  color: #4f46e5;
  border: 1px solid #c7d2fe;
  border-radius: 8px;
  cursor: pointer;
  font-size: 0.85rem;
  text-decoration: none;
  font-weight: 600;
}
@media (max-width: 1100px) {
  .status-cards {
    grid-template-columns: 1fr;
  }
}

.fulltext-dialog-content { display: flex; flex-direction: column; gap: 16px; }
.binding-tools {
  margin-top: 14px;
}
.batch-download { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
.batch-download input { margin: 0; }
.drawer-head p {
  overflow-wrap: anywhere;
}
.pdf-preview-real {
  height: 420px;
}
.pdf-preview-real :deep(.rs-pdf-viewer),
.pdf-preview-real :deep(iframe) {
  height: 100%;
  width: 100%;
  border: 0;
}
.fulltext-dialog-content > .rs-card {
  box-shadow: none;
}
</style>

<style scoped>
.pdf-picker { display: flex; flex-direction: column; gap: 12px; }
.pdf-choice { display: flex; align-items: center; gap: 14px; padding: 14px; border: 1px solid #e2e8f0; border-radius: 12px; }
.pdf-choice > i { color: #818cf8; font-size: 24px; }
.pdf-choice-info { flex: 1; min-width: 0; }
.pdf-choice-info strong { display: block; overflow-wrap: anywhere; font-size: 13px; }
.pdf-choice-info small { display: block; color: #94a3b8; font-size: 12px; margin-top: 4px; }
.picker-empty { text-align: center; padding: 32px 16px; background: #f8fafc; border-radius: 12px; color: #64748b; }
.picker-empty i { display: block; font-size: 32px; color: #a5b4fc; margin-bottom: 10px; }
.picker-empty p { margin: 6px 0 0; font-size: 12px; }
.manual-upload-box { height: auto; min-height: 0; padding: 24px; }
.manual-upload-box > i { font-size: 28px; }
@media (max-width: 600px) { .pdf-choice { flex-wrap: wrap; } .pdf-choice-info { flex-basis: 70%; } }
</style>

<style scoped>
.lookup-results-dialog :deep(header) { padding: 12px 16px; }
.lookup-results-dialog :deep(.dialog-icon) { width: 30px; height: 30px; border-radius: 8px; }
.lookup-results-dialog :deep(.dialog-heading h3) { font-size: 15px; }
.lookup-results-dialog :deep(.dialog-body) { padding: 14px 16px; }
.lookup-results { min-width: 0; }
.lookup-toolbar { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
.lookup-selector { display: flex; align-items: center; gap: 8px; color: #64748b; font-size: 12px; }
.lookup-selector select { max-width: 300px; height: 32px; min-height: 32px; padding-top: 0; padding-bottom: 0; font-size: 12px; }
.lookup-toolbar button { padding: 5px 9px; min-height: 30px; font-size: 12px; }
.lookup-toolbar-spacer { flex: 1; }
.lookup-history-links { display: flex; gap: 4px; }
.lookup-history-links button { border: 0; background: none; color: #6366f1; padding: 4px; }
.lookup-overview { background: #f8fafc; border-radius: 8px; padding: 10px 12px; margin-bottom: 12px; }
.lookup-progress-line { display: flex; align-items: center; gap: 12px; font-size: 12px; color: #64748b; }
.lookup-progress-line > span:last-child { white-space: nowrap; font-variant-numeric: tabular-nums; }
.lookup-progress { display: block; flex: 1; min-width: 40px; height: 5px; appearance: none; border: 0; border-radius: 999px; overflow: hidden; background: #e2e8f0; accent-color: #6366f1; }
.lookup-progress::-webkit-progress-bar { background: #e2e8f0; }
.lookup-progress::-webkit-progress-value { background: #818cf8; border-radius: 999px; }
.lookup-progress::-moz-progress-bar { background: #818cf8; }
.lookup-totals { display: flex; flex-wrap: wrap; gap: 14px; font-size: 11px; color: #64748b; margin-top: 7px; }
.lookup-totals b { color: #475569; }
.lookup-expand-hint { margin-left: auto; color: #94a3b8; }
.lookup-column-head { display: grid; grid-template-columns: minmax(0,1fr) 110px 80px 70px; gap: 10px; padding: 7px 10px; background: #f8fafc; color: #94a3b8; font-size: 11px; border-bottom: 1px solid #e2e8f0; }
.lookup-column-head > span:not(:first-child) { text-align: center; }
.lookup-document-list { max-height: 52vh; overflow-y: auto; }
.lookup-document-list[aria-busy='true'] { opacity: .45; pointer-events: none; }
.lookup-item { border-bottom: 1px solid #edf0f5; }
.lookup-item-summary { display: grid; grid-template-columns: 10px minmax(0,1fr) 110px 80px 70px; align-items: center; gap: 10px; padding: 10px; cursor: pointer; list-style: none; }
.lookup-link, .lookup-no-link { justify-self: center; font-size: 11px; color: #94a3b8; }
.lookup-link, .lookup-links a { color: #4f46e5; text-decoration: none; }
.lookup-link:hover, .lookup-links a:hover { text-decoration: underline; }
.lookup-link i { font-size: 9px; }
.lookup-links { display: flex; flex-wrap: wrap; gap: 6px 16px; padding: 6px 0; }
.lookup-item-summary:hover { background: #fafbff; }
.lookup-item-summary::-webkit-details-marker { display: none; }
.lookup-item-summary strong { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; font-weight: 500; }
.lookup-chevron { color: #94a3b8; font-size: 9px; transition: transform .15s; }
.lookup-item[open] > summary .lookup-chevron { transform: rotate(90deg); }
.lookup-item[open] > summary strong { white-space: normal; }
.lookup-status { justify-self: center; padding: 2px 7px; background: #f1f5f9; color: #64748b; border-radius: 5px; font-size: 11px; white-space: nowrap; }
.lookup-status--bound, .lookup-status--completed { background: #dcfce7; color: #15803d; }
.lookup-status--running, .lookup-status--processing, .lookup-status--found { background: #eef2ff; color: #6366f1; }
.lookup-status--failed { background: #fef2f2; color: #dc2626; }
.lookup-candidate-count { color: #94a3b8; font-size: 11px; text-align: center; white-space: nowrap; }
.lookup-bind-action { display: flex; flex-direction: column; align-items: flex-end; gap: 4px; min-width: 0; max-width: 100%; }
.lookup-confirm-hint { margin: 0; max-width: 100%; overflow: hidden; color: #64748b; font-size: 11px; line-height: 1.5; text-align: right; text-overflow: ellipsis; white-space: nowrap; }
.lookup-item-body { padding: 4px 14px 12px 30px; background: #f8fafc; font-size: 12px; }
.lookup-item-body .rs-candidate { display: grid; grid-template-columns: minmax(0, 1fr) max-content; align-items: center; gap: 8px 16px; padding: 9px 0; border-bottom: 1px solid #e8edf4; }
.lookup-item-body .rs-candidate:last-child { border-bottom: 0; }
.lookup-candidate-info { display: grid; gap: 4px; min-width: 0; }
.lookup-item-body .rs-candidate strong { display: block; overflow: hidden; font-size: 12px; line-height: 1.5; text-overflow: ellipsis; white-space: nowrap; }
.lookup-candidate-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 3px 12px; min-width: 0; line-height: 1.5; }
.lookup-candidate-meta small, .lookup-candidate-meta a { flex: none; margin: 0; white-space: nowrap; }
.lookup-candidate-warning { min-width: 0; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 11px; }
.lookup-candidate-actions { display: flex; align-items: center; justify-content: flex-end; min-width: 0; max-width: 100%; }
.lookup-candidate-actions button { flex: none; min-width: 88px; min-height: 32px; padding: 6px 12px; white-space: nowrap; line-height: 18px; }
.lookup-candidate-actions button:disabled { cursor: not-allowed; }
@media (max-width: 600px) { .lookup-item-body .rs-candidate { grid-template-columns: minmax(0, 1fr); gap: 6px; } .lookup-candidate-actions { justify-self: end; } }
.lookup-results :deep(.rs-pagination) { padding-top: 10px; }
@media (max-width: 600px) {
  .lookup-toolbar { flex-wrap: wrap; }
  .lookup-selector { flex-basis: 100%; }
  .lookup-selector select { flex: 1; max-width: none; }
  .lookup-expand-hint { display: none; }
  .lookup-column-head { grid-template-columns: minmax(0,1fr) 78px 76px 38px; }
  .lookup-column-head > span:first-child { grid-column: 1 / 3; }
  .lookup-column-head > span:nth-child(2) { display: none; }
  .lookup-item-summary { grid-template-columns: 8px minmax(0,1fr) 76px 38px; gap: 6px; }
  .lookup-item-summary > .lookup-chevron { grid-column: 1; grid-row: 1; }
  .lookup-item-summary > strong { grid-column: 2 / -1; grid-row: 1; }
  .lookup-item-summary > .lookup-link, .lookup-item-summary > .lookup-no-link { grid-column: 2; grid-row: 2; justify-self: start; }
  .lookup-item-summary > .lookup-status { grid-column: 3; grid-row: 2; }
  .lookup-item-summary > .lookup-candidate-count { grid-column: 4; grid-row: 2; }
}

.pdf-preview-real { height: max(900px, 100vh); }
.pdf-preview-real :deep(.rs-pdf-viewer), .pdf-preview-real :deep(iframe) { height: 100%; }
@media(max-width:700px) { .pdf-preview-real { height: 80vh; min-height: 560px; } }
</style>
