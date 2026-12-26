<template>
  <div class="rs-page rs-step-surface rescreen-export">
    <div class="export-heading">
      <span class="export-heading-icon"><i
        class="fas fa-file-export"
        aria-hidden="true"
      /></span>
      <div class="export-heading-copy">
        <h3>结果导出</h3><p>选择文件内容与文献范围，生成后直接下载。</p>
      </div>
      <span
        v-if="ws.state.info.export_completed_id"
        class="rs-badge rs-badge--success"
      >{{ ws.state.info.export_completion_kind === 'skipped' ? '本版本已跳过导出' : '本版本已完成导出' }}</span>
    </div>
    <div class="summary-grid">
      <div>
        <b>{{ counts.total }}</b><span>全部文献</span>
      </div>
      <div>
        <b>{{ exportCounts.included }}</b><span>纳入文献</span>
      </div>
      <div>
        <b>{{ exportCounts.excluded }}</b><span>排除文献</span>
      </div>
      <div>
        <b>{{ counts.missing ?? counts.not_retrieved }}</b><span>未绑定 PDF</span>
      </div>
    </div>
    <div class="export-policy">
      <span>人工决定优先，未审阅文献使用当前有效的 AI 结果。</span>
      <span v-if="counts.remaining" class="export-warning"><i class="fas fa-info-circle" />还有 {{ counts.remaining }} 篇未人工确认，当前仅可导出草稿，AI 结果可直接导出。</span>
    </div>
    <div class="export-selection">
      <label>文件内容<select
        v-model="format"
        aria-label="导出文件格式"
      >
        <option value="xlsx">Excel 筛选结果</option>
        <option value="xml">XML 题录与筛选结果</option>
        <option value="ris">EndNote / RIS 题录</option>
        <option value="pdf">全文 PDF 包（ZIP）</option>
        <option value="metadata">完整原始记录（JSONL）</option>
      </select></label>
      <label>文献范围<select
        v-model="scope"
        aria-label="导出文献范围"
      >
        <option value="all">全部文献</option>
        <option value="included">纳入文献</option>
        <option value="excluded">排除文献</option>
        <option value="not_retrieved">全文未获取</option>
        <option
          v-if="mode === 'draft'"
          value="pending"
        >待定 / 分歧 / 未审阅</option>
      </select></label>
      <label>结果版本<select
        v-model="mode"
        aria-label="导出结果类型"
      >
        <option
          value="final"
          :disabled="!!counts.remaining"
        >最终结果</option>
        <option value="draft">草稿</option>
      </select></label>
      <button
        class="generate-export"
        :disabled="exportDisabled || invalidBatch"
        @click="generate()"
      >
        <i class="fas fa-file-export" />{{ ws.state.info.export_busy ? '正在生成…' : '生成文件' }}
      </button>
    </div>
    <p class="export-size-hint">
      单次导出上限 {{ sizeLabel(exportLimit) }}，超限请分批导出。
      <span v-if="format === 'pdf' && sizeChecking">正在核算 PDF 大小…</span>
      <span v-else-if="format === 'pdf' && sizeCheck">当前范围 PDF 合计 {{ sizeLabel(sizeCheck.pdf_bytes) }}。</span>
    </p>
    <p v-if="sizeExceeded || exportIssue" class="export-size-error" role="alert">{{ sizeExceeded ? `当前范围 PDF 超过 ${sizeLabel(exportLimit)} 上限，请减少篇数或勾选分批导出。` : exportIssue }}</p>
    <div class="export-batch">
      <label class="rs-checkbox"><input
        v-model="batched"
        type="checkbox"
      >按文献序号分批导出</label>
      <template v-if="batched">
        <label>从第 <input
          v-model.number="first"
          type="number"
          min="1"
        > 篇开始</label>
        <label>导出 <input
          v-model.number="size"
          type="number"
          min="1"
          max="100000"
        > 篇</label>
      </template>
    </div>
    <div class="export-history">
      <div class="rs-section-title">
        <h3>生成记录</h3>
        <button
          class="rs-btn"
          :disabled="ws.state.working"
          @click="ws.read(() => ws.loadExports())"
        >
          刷新
        </button>
      </div>
      <div
        v-if="exportPage.total"
        class="export-table-scroll"
      >
        <table class="export-record-table">
          <thead>
            <tr>
              <th>导出内容</th><th>状态 / 篇数</th><th>版本</th><th>生成时间</th><th class="export-actions-heading">
                操作
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in exportPage.items"
              :key="row.id"
            >
              <td>
                <span class="export-record-title">{{ row.format === 'skip' ? '跳过导出' : `${scopeLabels[row.scope]} · ${formatLabels[row.format] || row.format.toUpperCase()} · ${row.mode === 'final' ? '最终结果' : '草稿'}` }}</span><span
                  v-if="row.selection?.limit"
                  class="record-range"
                >第 {{ row.selection.offset + 1 }}～{{ row.selection.offset + row.total_count }} 篇</span>
              </td>
              <td>
                <span
                  :class="['record-status', row.status]"
                  :title="row.error_code ? errorLabels[row.error_code] || '文件生成失败，请重试' : ''"
                >{{ statusLabels[row.status] || row.status }}</span><span
                  v-if="row.status === 'failed' && row.error_code === 'export_too_large'"
                  class="export-size-error record-size-error"
                >超过 {{ sizeLabel(exportLimit) }}，请分批导出</span><span
                  v-if="row.format !== 'skip'"
                  class="record-count"
                >{{ row.processed_count }} / {{ row.total_count }}</span><progress
                  v-if="['pending','running','cancelling'].includes(row.status)"
                  :value="row.processed_count"
                  :max="row.total_count || 1"
                  aria-label="文件生成进度"
                />
              </td>
              <td>
                <span
                  class="record-version"
                  :class="{ current: row.current }"
                >{{ row.current ? '当前版本' : '历史版本' }}</span>
              </td>
              <td class="record-time">
                {{ formatTime(row.created_at) }}
              </td>
              <td>
                <div class="record-actions">
                  <a
                    v-if="downloadUrl(row)"
                    :href="downloadUrl(row)"
                    class="record-download"
                  ><i class="fas fa-download" />下载</a>
                  <span
                    v-if="row.expired"
                    class="rs-muted"
                  >文件已清理，请重新生成。</span>
                  <button
                    v-if="row.retained_bytes && ['completed','failed','cancelled'].includes(row.status)"
                    :disabled="ws.state.working"
                    @click="purge(row)"
                  >
                    清理
                  </button>
                  <button
                    v-if="['pending','running'].includes(row.status)"
                    :disabled="ws.state.working"
                    @click="ws.action(() => ws.api.cancelExport(row.id), '已请求停止导出。')"
                  >
                    停止
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p
        v-if="!exportPage.total"
        class="rs-muted"
      >
        尚未生成导出文件。
      </p>
      <RescreenPagination
        :page="exportPage"
        :disabled="ws.state.working"
        @change="(page, size) => ws.read(() => ws.loadExports(page, size))"
      />
    </div>
    <div
      v-if="!counts.remaining && !ws.state.info.export_completed_id"
      class="export-skip"
    >
      <button
        :disabled="blocked || ws.state.info.export_busy"
        @click="skip"
      >
        暂不导出，标记本步完成
      </button><span>只记录跳过，不生成文件。</span>
    </div>
  </div>
</template>
<script setup>
import { computed, inject, onMounted, ref, watch } from 'vue'
import RescreenPagination from './RescreenPagination.vue'
import { emptyPage } from '../state'
const ws = inject('rescreen')
const counts = computed(() => ws.state.info.counts)
const exportLimit = computed(() => ws.state.info.capabilities?.max_export_bytes || 512 * 1024 * 1024)
const sizeCheck = ref(null), sizeChecking = ref(false), exportIssue = ref('')
const sizeExceeded = computed(() => format.value === 'pdf' && !!sizeCheck.value?.exceeds_limit)
const exportCounts = computed(() => ws.state.info.export_counts || ws.state.info.review_counts || counts.value)
const blocked = computed(() => ws.state.working || ws.state.info.busy)
const exportDisabled = computed(() => blocked.value || ws.state.info.export_busy || sizeChecking.value || sizeExceeded.value || (mode.value === 'final' && !!counts.value.remaining))
const invalidBatch = computed(() => batched.value && (!Number.isInteger(first.value) || first.value < 1 || !Number.isInteger(size.value) || size.value < 1 || size.value > 100000))
const exportPage = computed(() => ws.state.exports || emptyPage())
const scope = ref('all'),
  format = ref('xlsx'),
  mode = ref(counts.value.remaining ? 'draft' : 'final')
const batched = ref(false),
  first = ref(1),
  size = ref(100)
const sizeParams = computed(() => ({ scope: scope.value, ...(batched.value ? { offset: first.value - 1, limit: size.value } : {}) }))
const sizeSignature = computed(() => JSON.stringify([ws.state.projectId, format.value, sizeParams.value, ws.state.info.fingerprint]))
let sizeEpoch = 0, checkedSignature = ''
function sizeLabel(bytes) { return `${(Number(bytes || 0) / 1048576).toLocaleString('zh-CN', { maximumFractionDigits: 1 })}MiB` }
async function checkExportSize() {
  const epoch = ++sizeEpoch, signature = sizeSignature.value
  sizeCheck.value = null
  exportIssue.value = ''
  if (format.value !== 'pdf' || invalidBatch.value || !ws.api.exportPreflight) { sizeChecking.value = false; return true }
  sizeChecking.value = true
  try {
    const result = await ws.api.exportPreflight(ws.state.projectId, sizeParams.value)
    if (epoch !== sizeEpoch || signature !== sizeSignature.value) return false
    sizeCheck.value = result
    checkedSignature = signature
    return !result.exceeds_limit
  } catch {
    if (epoch === sizeEpoch) exportIssue.value = '暂时无法核算 PDF 大小，请稍后重试。'
    return false
  } finally {
    if (epoch === sizeEpoch) sizeChecking.value = false
  }
}
onMounted(() => watch(sizeSignature, (_value, _old, onCleanup) => {
  sizeEpoch++
  sizeCheck.value = null
  sizeChecking.value = false
  exportIssue.value = ''
  if (format.value !== 'pdf' || invalidBatch.value || !ws.api.exportPreflight) return
  sizeChecking.value = true
  const timer = setTimeout(checkExportSize, 250)
  onCleanup(() => { clearTimeout(timer); sizeEpoch++ })
}, { immediate: true }))
const scopeLabels = {
  all: '所有文献',
  included: '纳入文献',
  excluded: '排除文献',
  not_retrieved: '全文未获取文献',
  pending: '待定 / 分歧 / 未审阅',
}
const statusLabels = {
  pending: '等待后台处理',
  running: '生成中',
  cancelling: '正在停止',
  cancelled: '已停止',
  failed: '生成失败',
  completed: '已生成',
}
const errorLabels = {
  export_too_large: '文件超过导出上限，请缩小范围。',
  no_fulltext_files: '所选范围没有可打包的 PDF，请先获取全文或调整范围。',
  storage_quota_exceeded: '账户存储空间不足，请清理后重试。',
  asset_checksum_mismatch: 'PDF 完整性校验失败，请联系管理员。',
  dispatch_failed: '后台任务未成功派发，请重试。',
}
watch(
  () => counts.value.remaining,
  (value) => {
    if (value) mode.value = 'draft'
  },
)
onMounted(() => ws.read(() => ws.loadExports(1)))
const formatLabels = { xlsx: 'Excel', xml: 'XML', ris: 'RIS', pdf: 'PDF 全文包', metadata: '原始记录', skip: '跳过' }
function formatTime(value) { return value ? new Date(value).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }) : '—' }
function downloadUrl(row) {
  return row.download_url === `/api/rescreening/exports/${row.id}/download/`
    ? row.download_url
    : null
}
async function generate() {
  if (exportDisabled.value || invalidBatch.value) return
  if (format.value === 'pdf' && checkedSignature !== sizeSignature.value && !await checkExportSize()) return
  exportIssue.value = ''
  const payload = {
    format: format.value,
    scope: scope.value,
    mode: mode.value,
    fingerprint: ws.state.info.fingerprint,
    ...(batched.value ? { offset: first.value - 1, limit: size.value } : {}),
  }
  const result = await ws.action(
    () =>
      ws.keyed('export', payload, (key) =>
        ws.api.startExport(ws.state.projectId, payload, key),
      ),
    '导出任务已创建，完成后可在生成记录中下载。',
  )
  if (!result && ws.state.error) exportIssue.value = ws.state.error
}
async function purge(row) {
  if (
    !window.confirm(
      '将删除此记录的生成文件及导出快照，释放配额；完成凭据和原始文献不受影响。确认清理？',
    )
  )
    return
  await ws.action(
    () => ws.api.purgeExport(row.id),
    '生成文件已清理，需要时可重新生成。',
  )
}
async function skip() {
  if (
    !window.confirm(
      '确认明确跳过本版本导出？将记录完成凭据但不生成文件；文献或审核变化后仍需重新确认。',
    )
  )
    return
  const payload = { fingerprint: ws.state.info.fingerprint }
  await ws.action(
    () =>
      ws.keyed('skip-export', payload, (key) =>
        ws.api.skipExport(ws.state.projectId, payload, key),
      ),
    '已记录本版本跳过导出。',
  )
}

watch(mode, value => { if (value === 'final' && scope.value === 'pending') scope.value = 'all' })
</script>
<style scoped>
.rescreen-export { display: flex; flex-direction: column; gap: 18px; padding: 24px; }
.export-heading { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
.export-heading h3 { margin: 0; font-size: 1.05rem; color: #1e293b; }
.export-heading p { margin: 5px 0 0; color: #94a3b8; font-size: .78rem; }
.summary-grid { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); padding: 16px 0; border-block: 1px solid #eef2f7; gap: 16px; }
.summary-grid > div { display: flex; align-items: baseline; gap: 8px; }
.summary-grid b { color: #334155; font-size: 1.3rem; }
.summary-grid span { color: #64748b; font-size: .76rem; }
.export-warning { margin: 0; color: #b45309; font-size: .78rem; }
.export-size-hint { margin: 0; font-size: .75rem; line-height: 1.6; color: #64748b; }
.export-size-hint span { margin-left: 8px; }
.export-size-error { margin: 0; color: #b91c1c; font-size: .75rem; line-height: 1.6; overflow-wrap: anywhere; }
.record-size-error { display: block; white-space: normal; }
.export-policy { display: flex; flex-wrap: wrap; gap: 4px 16px; color: #64748b; font-size: .78rem; line-height: 1.6; }
.export-selection { display: grid; grid-template-columns: 1.4fr 1fr 1fr auto; align-items: end; gap: 14px; }
.export-selection label { display: flex; flex-direction: column; gap: 7px; color: #64748b; font-size: .76rem; }
.export-selection select { width: 100%; min-width: 0; }
.generate-export { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 10px 18px; min-height: 38px; border: none; border-radius: 9px; background: #6366f1; color: #fff; font-size: .8rem; cursor: pointer; }
.generate-export:disabled { opacity: .45; cursor: not-allowed; }
.export-batch { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; font-size: .75rem; color: #64748b; }
.export-batch label { display: inline-flex; align-items: center; gap: 6px; }
.export-batch input[type=number] { width: 76px; }
.export-history { border-top: 1px solid #e2e8f0; padding-top: 18px; }
.export-history h3 { margin: 0; color: #475569; font-size: .88rem; }
.export-record { display: grid; gap: 8px; padding: 14px 0; border-bottom: 1px solid #f1f5f9; font-size: .78rem; }
.export-record strong { font-size: .8rem; }
.export-record p, .export-history > p { color: #94a3b8; font-size: .75rem; margin: 10px 0; }
.export-skip { display: flex; align-items: center; gap: 12px; color: #94a3b8; font-size: .73rem; }
.export-skip button { border: 0; padding: 0; background: none; color: #64748b; text-decoration: underline; cursor: pointer; }
@media(max-width: 800px) { .export-selection { grid-template-columns: repeat(2,minmax(0,1fr)); } .summary-grid { grid-template-columns: repeat(2,minmax(0,1fr)); } }
@media(max-width: 480px) { .rescreen-export { padding: 16px; } .export-selection { grid-template-columns: 1fr; } }
.export-heading-icon { display: grid; place-items: center; width: 44px; height: 44px; flex: none; border-radius: 12px; background: linear-gradient(135deg,#6366f1,#8b5cf6); color: #fff; box-shadow: 0 5px 12px #6366f11a; }
.export-heading-copy { flex: 1; min-width: 0; }
.export-selection { padding: 16px; border-radius: 12px; background: #f8faff; }
.export-selection select { min-height: 40px; padding: 9px 32px 9px 12px; border: 1px solid #dbe2f0; border-radius: 9px; background-color: #fff; color: #334155; font-size: .8rem; box-shadow: 0 1px 2px #0f172a03; }
.export-selection select:focus-visible { outline: 3px solid #e0e7ff; border-color: #818cf8; }
.generate-export { min-height: 40px; font-weight: 600; box-shadow: 0 4px 10px #6366f11a; }
.generate-export:hover:not(:disabled) { background: #4f46e5; }
.export-table-scroll { margin-top: 10px; overflow-x: auto; }
.export-record-table { width: 100%; min-width: 740px; border-collapse: collapse; table-layout: auto; text-align: left; font-size: .76rem; }
.export-record-table th { padding: 9px 12px; color: #94a3b8; background: #f8fafc; font-size: .72rem; font-weight: 500; white-space: nowrap; }
.export-record-table td { padding: 11px 12px; border-bottom: 1px solid #eef2f7; vertical-align: middle; white-space: nowrap; color: #64748b; }
.export-record-table tbody tr:hover { background: #fbfcff; }
.export-record-title { color: #334155; font-weight: 600; }
.record-range { margin-left: 8px; font-size: .7rem; color: #94a3b8; }
.record-count { margin-left: 8px; color: #94a3b8; font-variant-numeric: tabular-nums; }
.record-status.completed { color: #059669; }.record-status.failed { color: #dc2626; }.record-status.running { color: #6366f1; }
.export-record-table progress { width: 55px; height: 4px; margin-left: 8px; accent-color: #6366f1; vertical-align: middle; }
.record-version { padding: 4px 7px; background: #f1f5f9; border-radius: 6px; color: #94a3b8; font-size: .7rem; }.record-version.current { color: #6366f1; background: #eef2ff; }
.record-time { font-size: .72rem; color: #94a3b8; }
.export-actions-heading { text-align: center; }
.record-actions { display: flex; align-items: center; justify-content: center; gap: 14px; }
.record-actions a, .record-actions button { display: inline-flex; align-items: center; gap: 5px; padding: 0; border: 0; background: none; color: #64748b; font-size: .75rem; cursor: pointer; text-decoration: none; }
.record-actions .record-download { color: #6366f1; font-weight: 600; }
.record-actions :is(a,button):hover { color: #4f46e5; }
.record-actions button:disabled { opacity: .4; cursor: not-allowed; }
</style>
