<template>
  <div class="rs-page rs-step-surface rescreen-export">
    <section class="rs-head">
      <div class="rs-head-icon"><i class="fas fa-file-export"></i></div>
      <div>
        <h3>结果导出</h3>
        <p>导出复筛结果、纳入全文或缺失清单，保留人工判断及完整题录。</p>
      </div>
      <span
        v-if="ws.state.info.export_completed_id"
        class="rs-badge rs-badge--success"
      >{{
        ws.state.info.export_completion_kind === 'skipped'
          ? '当前版本已明确跳过导出'
          : '当前版本已完成导出'
      }}</span>
    </section>
    <div class="summary-grid">
      <div>
        <b>{{ counts.total }}</b><span>全部文献</span>
      </div>
      <div>
        <b>{{ counts.included }}</b><span>人工纳入</span>
      </div>
      <div>
        <b>{{ counts.excluded }}</b><span>人工排除</span>
      </div>
      <div>
        <b>{{ counts.missing ?? counts.not_retrieved }}</b><span>未绑定 PDF</span>
      </div>
    </div>
    <section v-if="counts.remaining" class="block-card">
      <h4><i class="fas fa-exclamation-circle"></i>导出前需要处理</h4>
      <p>还有 {{ counts.remaining }} 篇待审核或重新确认，当前仅可导出草稿。</p>
    </section>
    <section class="export-main" aria-labelledby="export-main-heading">
      <div class="export-main-header">
        <h4 id="export-main-heading">导出筛选结果</h4>
        <label class="format-control">文件格式<select v-model="format" aria-label="导出文件格式">
          <option value="xlsx">Excel</option>
          <option value="xml">XML</option>
          <option value="ris">EndNote / RIS</option>
        </select></label>
      </div>
      <div class="export-actions">
        <button v-for="item in exportCards" :key="item.key" :class="item.key" :disabled="exportDisabled" @click="generateCard(item)">
          <i :class="item.icon"></i>{{ item.title }}
        </button>
      </div>
      <p class="export-main-note">{{ mode === 'draft' ? '当前导出为草稿，保留人工审阅状态，不标记本阶段完成。' : '最终结果生成成功后，本阶段标记为已完成。' }}</p>
    </section>
    <details class="export-options">
      <summary>更多选项：全文附件、元数据与分批导出</summary>
      <div class="extra-exports">
        <button :disabled="exportDisabled" @click="generate({ scope: 'included', format: 'pdf' })"><i class="fas fa-file-archive"></i>纳入文献 PDF 包</button>
        <button :disabled="exportDisabled" @click="generate({ scope: 'not_retrieved' })"><i class="fas fa-list-ul"></i>全文未获取清单</button>
        <button :disabled="exportDisabled" @click="generate({ scope: 'all', format: 'metadata' })"><i class="fas fa-database"></i>原始元数据 JSONL</button>
      </div>
      <p class="rs-muted">PDF 包附缺失文件清单；PDF 和元数据附件不标记本阶段完成。</p>
      <div class="advanced-selection">
        <label>结果类型<select v-model="mode" aria-label="导出结果类型">
          <option value="final" :disabled="!!counts.remaining">最终结果</option>
          <option value="draft">草稿</option>
        </select></label>
        <label>导出范围<select v-model="scope">
          <option value="all">所有文献</option>
          <option value="included">纳入文献</option>
          <option value="excluded">排除文献</option>
          <option value="not_retrieved">全文未获取文献</option>
          <option value="pending">待定 / 未审阅草稿</option>
        </select></label>
      </div>
      <div class="batch-controls">
        <label class="rs-checkbox"><input v-model="batched" type="checkbox" />分批导出所选范围</label>
        <template v-if="batched">
          <label>起始序号<input v-model.number="first" type="number" min="1" /></label>
          <label>文献条数<input v-model.number="size" type="number" min="1" max="100000" /></label>
        </template>
        <button class="rs-btn" :disabled="exportDisabled || invalidBatch" @click="generate({}, true)">生成所选范围</button>
      </div>
      <p class="rs-muted">分批设置仅作用于“生成所选范围”；修改文献或审核结果后，已有文件将标记为历史版本。</p>
      <div class="skip-export">
        <button :disabled="blocked || !!counts.remaining || ws.state.info.export_busy" @click="skip">跳过本版本导出</button>
        <span class="rs-muted">全部文献确认后可跳过，不生成文件，保留操作记录。</span>
      </div>
    </details>
    <section class="history-card rs-stack">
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
        v-for="row in exportPage.items"
        :key="row.id"
        class="export-record"
      >
        <div class="rs-section-title">
          <strong>{{
            row.format === 'skip'
              ? '明确跳过导出'
              : `${scopeLabels[row.scope]} · ${row.format.toUpperCase()} · ${row.mode === 'final' ? '最终结果' : '草稿'}`
          }}</strong><span class="rs-badge">{{
            row.current ? '当前版本' : '历史版本'
          }}</span>
        </div>
        <p v-if="row.format === 'skip'">已明确跳过本版本导出，未生成文件。</p>
        <p v-else>
          {{ statusLabels[row.status] || row.status }} ·
          {{ row.processed_count }} / {{ row.total_count }} 篇<span
            v-if="row.selection?.limit"
          >
            · 范围内第 {{ row.selection.offset + 1 }}～{{
              row.selection.offset + row.total_count
            }}
            篇</span>
        </p>
        <progress
          v-if="['pending', 'running', 'cancelling'].includes(row.status)"
          class="rs-progress"
          :value="row.processed_count"
          :max="row.total_count || 1"
        ></progress>
        <div class="rs-toolbar">
          <a
            v-if="downloadUrl(row)"
            class="rs-btn rs-btn--primary"
            :href="downloadUrl(row)"
          >下载文件</a>
          <span v-if="row.expired" class="rs-muted">文件已清理，请重新生成。</span>
          <button
            v-if="
              row.retained_bytes &&
                ['completed', 'failed', 'cancelled'].includes(row.status)
            "
            class="rs-btn"
            :disabled="ws.state.working"
            @click="purge(row)"
          >
            清理生成文件
          </button>
          <button
            v-if="['pending', 'running'].includes(row.status)"
            class="rs-btn"
            :disabled="ws.state.working"
            @click="
              ws.action(() => ws.api.cancelExport(row.id), '已请求停止导出。')
            "
          >
            停止导出
          </button>
          <span v-if="row.error_code" class="rs-warning">{{
            errorLabels[row.error_code] ||
              '文件未生成，请重试；持续失败请联系管理员。'
          }}</span>
        </div>
      </div>
      <p v-if="!exportPage.total" class="rs-muted">尚未生成导出文件。</p>
      <RescreenPagination
        :page="exportPage"
        :disabled="ws.state.working"
        @change="(page, size) => ws.read(() => ws.loadExports(page, size))"
      />
    </section>
  </div>
</template>
<script setup>
import { computed, inject, onMounted, ref, watch } from 'vue'
import RescreenPagination from './RescreenPagination.vue'
import { emptyPage } from '../state'
const ws = inject('rescreen')
const counts = computed(() => ws.state.info.counts)
const blocked = computed(() => ws.state.working || ws.state.info.busy)
const exportDisabled = computed(() => blocked.value || ws.state.info.export_busy || (mode.value === 'final' && !!counts.value.remaining))
const invalidBatch = computed(() => batched.value && (!Number.isInteger(first.value) || first.value < 1 || !Number.isInteger(size.value) || size.value < 1 || size.value > 100000))
const exportPage = computed(() => ws.state.exports || emptyPage())
const scope = ref('all'),
  format = ref('xlsx'),
  mode = ref(counts.value.remaining ? 'draft' : 'final')
const batched = ref(false),
  first = ref(1),
  size = ref(100)
const scopeLabels = {
  all: '所有文献',
  included: '纳入文献',
  excluded: '排除文献',
  not_retrieved: '全文未获取文献',
  pending: '待定 / 未审阅草稿',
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
function downloadUrl(row) {
  return row.download_url === `/api/rescreening/exports/${row.id}/download/`
    ? row.download_url
    : null
}
async function generate(overrides = {}, useBatch = false) {
  if (exportDisabled.value || (useBatch && invalidBatch.value)) return
  const payload = {
    format: format.value,
    scope: scope.value,
    mode: mode.value,
    fingerprint: ws.state.info.fingerprint,
    ...overrides,
    ...(useBatch && batched.value ? { offset: first.value - 1, limit: size.value } : {}),
  }
  await ws.action(
    () =>
      ws.keyed('export', payload, (key) =>
        ws.api.startExport(ws.state.projectId, payload, key),
      ),
    '导出任务已创建，完成后可在生成记录中下载。',
  )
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

const exportCards = [
  { key: 'all', title: '导出所有文献', icon: 'fas fa-layer-group' },
  { key: 'included', title: '导出纳入文献', icon: 'fas fa-check-circle' },
  { key: 'excluded', title: '导出排除文献', icon: 'fas fa-times-circle' },
]
function generateCard(item) {
  return generate({ scope: item.key, format: item.format || format.value })
}
</script>
<style scoped>
.rs-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.rs-head {
  display: flex;
  align-items: center;
  gap: 14px;
  background: #fff;
  border: 1px solid #eef2f7;
  border-radius: 14px;
  padding: 18px 20px;
  box-shadow: 0 8px 20px rgba(15, 23, 42, 0.04);
}
.rs-head-icon {
  width: 42px;
  height: 42px;
  border-radius: 12px;
  background: linear-gradient(135deg, #f59e0b, #fb923c);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
}
h3,
h4,
p {
  margin: 0;
}
h3 {
  font-size: 1.05rem;
  color: #1e293b;
}
.rs-head p {
  font-size: 0.8rem;
  color: #64748b;
  margin-top: 4px;
}
.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
}
.summary-grid div {
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 14px;
  padding: 15px 16px;
}
.summary-grid b {
  font-size: 1.4rem;
  color: #1e293b;
  margin-right: 8px;
}
.summary-grid span {
  font-size: 0.78rem;
  color: #64748b;
}
.block-card {
  background: #fff7ed;
  border: 1px solid #fed7aa;
  border-radius: 14px;
  padding: 14px 16px;
  color: #9a3412;
}
.block-card h4 {
  display: flex;
  gap: 8px;
  align-items: center;
}
.block-card ul {
  margin: 8px 0 0;
  padding-left: 22px;
  font-size: 0.82rem;
}
.history-card {
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 14px;
  padding: 16px;
}
@media (max-width: 700px) {
  .summary-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .export-main-header { align-items: flex-start; flex-direction: column; }
  .rs-head { flex-wrap: wrap; }
}
.export-main, .export-options { padding: 20px; border: 1px solid #e2e8f0; border-radius: 14px; background: #fff; }
.export-main-header { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 20px; }
.export-main h4 { color: #334155; font-size: .9rem; }
.format-control, .advanced-selection label, .batch-controls label { display: flex; align-items: center; gap: 8px; color: #64748b; font-size: .78rem; }
.export-actions, .extra-exports { display: flex; flex-wrap: wrap; justify-content: center; gap: 12px; }
.export-actions button { display: inline-flex; align-items: center; gap: 8px; padding: 11px 20px; border: none; border-radius: 9px; color: #fff; background: #0d9488; font-size: .85rem; font-weight: 600; cursor: pointer; }
.export-actions button.included { background: #16a34a; }
.export-actions button.excluded { background: #ef4444; }
.export-actions button:disabled { opacity: .45; cursor: not-allowed; }
.export-main-note { margin-top: 15px; color: #94a3b8; font-size: .74rem; text-align: center; line-height: 1.6; }
.export-options summary { color: #64748b; font-size: .8rem; cursor: pointer; }
.extra-exports { justify-content: flex-start; margin: 18px 0 10px; }
.extra-exports button, .skip-export button { padding: 8px 12px; border: 1px solid #e2e8f0; border-radius: 8px; color: #475569; background: #fff; cursor: pointer; font-size: .77rem; }
.extra-exports i { margin-right: 6px; color: #818cf8; }
.advanced-selection, .batch-controls, .skip-export { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; margin-top: 16px; }
.advanced-selection { border-top: 1px solid #f1f5f9; padding-top: 16px; }
.batch-controls input[type=number] { width: 90px; }
.skip-export { border-top: 1px solid #f1f5f9; padding-top: 16px; }
.export-options .rs-muted { margin-top: 10px; font-size: .73rem; line-height: 1.7; }
.export-record { display: grid; gap: 7px; padding: 14px 0; border-top: 1px solid #f1f5f9; font-size: .78rem; }
.export-record .rs-section-title strong { color: #475569; font-size: .8rem; }
.export-record p { color: #94a3b8; font-size: .73rem; }
.export-record .rs-toolbar { gap: 10px; }
.rs-head > span { margin-left: auto; }
.block-card p { margin: 8px 0 0; font-size: .8rem; }
</style>
