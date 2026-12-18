<template>
  <div class="qa-upload rescreen-upload rs-step-surface">
    <div class="step-header">
      <div
        class="step-icon-wrap"
        style="background: linear-gradient(135deg, #8b5cf6, #6366f1)"
      >
        <i class="fas fa-upload"></i>
      </div>
      <div>
        <h3 class="step-title">上传/导入文献</h3>
        <p class="step-subtitle">
          从初筛导入、上传 PDF 全文或上传题录，建立复筛文献列表
        </p>
      </div>
      <div class="upload-tabs" aria-label="选择导入方式" title="可切换方式追加导入，已导入文献和审核记录会保留">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          class="upload-tab"
          :class="{ active: activeTab === tab.key }"
          :aria-pressed="activeTab === tab.key"
          :disabled="blocked"
          @click="selectMode(tab.key)"
        >
          <i :class="tab.icon"></i>{{ tab.label }}
        </button>
      </div>
      <button
        v-if="ws.state.info.import_mode || ws.state.info.counts.total"
        class="clear-corpus-button"
        :disabled="blocked || ws.state.info.poll_required"
        @click="resetOpen = true"
      >
        清空当前文献
      </button>
    </div>
    <div class="upload-panel">
      <template v-if="activeTab === 'screening'">
        <div class="dropzone dropzone--import">
          <i
            class="fas fa-database"
            style="font-size: 2rem; color: #6366f1; margin-bottom: 8px"
          ></i>
          <p>导入文献初筛阶段中最终标记为「纳入」的文献</p>
          <p class="upload-hint">
            保留完整题录和来源，重复导入不会重复创建；来源变化须先核对。
          </p>
          <div class="import-inline-actions">
            <button class="btn-primary" :disabled="blocked" @click="preview">
              <i :class="previewing || importPending ? 'fas fa-spinner fa-spin' : 'fas fa-download'"></i>
              {{ previewing ? '正在预览…' : importPending ? '正在导入…' : '预览导入' }}
            </button>
          </div>
          <progress v-if="importPending" class="upload-status-progress" aria-label="从初筛导入进度"></progress>
          <p v-if="importPending" class="upload-hint" role="status">
            {{ ws.state.screeningImport.status === 'uploaded' ? '已提交，等待后台导入。' : ws.state.screeningImport.status === 'cancelling' ? '正在停止导入…' : '正在从初筛导入文献…' }}
            完成后会自动更新下方文献列表。
          </p>
          <div v-if="ws.state.source && !importPending" class="import-result">
            <p>
              新增 {{ ws.state.source.new_count }} 篇 · 已导入
              {{ ws.state.source.existing_count }} 篇 · 来源变化
              {{ ws.state.source.changed_count }} 篇
            </p>
            <p v-if="ws.state.source.changed_count" class="rs-warning">
              存在来源变化，当前不会自动覆盖，请核对来源后再导入。
            </p>
            <button
              v-if="ws.state.source.new_count > 0"
              class="btn-primary"
              :disabled="
                blocked ||
                  !ws.state.source.new_count ||
                  !!ws.state.source.changed_count
              "
              @click="importSource"
            >
              确认导入
            </button>
          </div>
        </div>
      </template>
      <template v-else>
        <div
          class="dropzone"
          :class="{
            'dropzone--drag': dragging,
            'dropzone--uploading': ws.state.working,
          }"
          role="button"
          tabindex="0"
          :aria-label="activeTab === 'pdf' ? '选择 PDF 全文' : '选择题录文件'"
          :aria-disabled="blocked"
          @click="!blocked && fileInput?.click()"
          @keydown.enter.prevent="!blocked && fileInput?.click()"
          @keydown.space.prevent="!blocked && fileInput?.click()"
          @dragover.prevent="dragging = true"
          @dragleave.prevent="dragging = false"
          @drop.prevent="drop"
        >
          <i
            :class="activeTab === 'pdf' ? 'fas fa-file-pdf' : 'fas fa-file-alt'"
            style="font-size: 2rem; color: #6366f1; margin-bottom: 8px"
          ></i>
          <p>
            拖拽{{
              activeTab === "pdf" ? " PDF 全文" : "题录文件"
            }}到此处，或<span class="link-text">点击选择文件</span>
          </p>
          <p class="upload-hint">
            {{
              activeTab === "pdf"
                ? "批量上传 PDF 新增复筛文献；给已有题录补充 PDF，请到「全文查找绑定」。"
                : "支持 XML、RIS、NBIB、BibTeX 等现有解析格式，大小与数量由服务器校验。"
            }}
          </p>
          <input
            ref="fileInput"
            :key="activeTab"
            type="file"
            multiple
            :accept="
              activeTab === 'pdf'
                ? '.pdf'
                : '.xml,.ris,.nbib,.bib,.txt,.ciw,.enw,.doc'
            "
            hidden
            :disabled="blocked"
            @change="upload"
          />
        </div>
      </template>
    </div>
    <section v-if="ws.state.uploadSession" class="upload-status" :class="ws.state.uploadSession.phase" role="status" aria-live="polite">
      <div class="upload-status-heading"><span><i :class="ws.state.uploadSession.phase === 'completed' ? 'fas fa-check-circle' : ws.state.uploadSession.phase === 'failed' ? 'fas fa-exclamation-circle' : 'fas fa-spinner fa-spin'"></i>{{ uploadStatusTitle }}</span><b>{{ uploadStatusProgress === null ? '处理中' : `${uploadStatusProgress}%` }}</b></div>
      <progress class="upload-status-progress" :value="uploadStatusProgress === null ? undefined : uploadStatusProgress" max="100" aria-label="上传与处理进度"></progress>
      <p>{{ ws.state.uploadSession.files.length }} 个文件 · {{ formatSize(ws.state.uploadSession.bytes) }}<span v-if="ws.state.uploadSession.phase === 'transferring'"> · 正在上传至服务器</span><span v-else> · {{ ws.state.uploadSession.message }}</span></p>
      <ul class="upload-file-list"><li v-for="file in ws.state.uploadSession.files" :key="file.name"><i :class="ws.state.uploadSession.pdf ? 'fas fa-file-pdf' : 'fas fa-file-alt'"></i><span>{{ file.name }}</span><small>{{ formatSize(file.size) }}</small></li></ul>
    </section>
    <div v-if="ws.state.notice" class="upload-feedback success" role="status">{{ ws.state.notice }}<button aria-label="关闭提示" @click="ws.clearNotice()">×</button></div>
    <div v-if="ws.state.error" class="upload-feedback error" role="alert">{{ ws.state.error }}</div>
    <RescreenDialog
      :open="resetOpen"
      title="清空当前复筛文献"
      @close="!ws.state.working && (resetOpen = false)"
    >
      <p>
        将删除当前复筛的全部文献、导入记录、排除标准、全文绑定、AI
        结果、人工审核、导出和任务记录。切换导入方式无需清空。
      </p>
      <p>
        初筛数据不受影响。当前关联的
        {{ ws.state.info.qa_linked_count || 0 }}
        篇质量评价文献、全文及评价成果独立保留；重新导入时，会核对来源，避免重复创建。
      </p>
      <p>已消耗积分不退还，积分账单保留。此操作无法撤销。</p>
      <template #footer>
        <button :disabled="ws.state.working" @click="resetOpen = false">
          取消
        </button>
        <button
          class="clear-corpus-button"
          :disabled="blocked || ws.state.info.poll_required"
          @click="resetCorpus"
        >
          确认清空
        </button>
      </template>
    </RescreenDialog>
    <div class="ref-list-section">
      <div class="ref-list-header">
        <h4>复筛文献列表</h4>
        <span class="ref-stats">共 {{ ws.state.info.counts.total }} 篇</span>
      </div>
      <RescreenReferenceList
        variant="upload"
        selectable
        action-label="移除"
        @open="remove"
      >
        <template #selection-actions>
          <button
            type="button"
            :disabled="blocked || !ws.state.selected.length"
            @click="removeSelected"
          >
            移除所选
          </button>
        </template>
      </RescreenReferenceList>
    </div>
    <details class="import-history">
      <summary>导入记录与文件处理详情</summary>
      <section class="rs-card">
        <div class="rs-toolbar">
          <h3>导入记录</h3>
          <button
            :disabled="ws.state.working"
            @click="ws.read(() => ws.loadImports())"
          >
            刷新
          </button>
        </div>
        <div class="rs-table-scroll">
          <table class="rs-table">
            <thead>
              <tr>
                <th>批次</th>
                <th>来源</th>
                <th>状态</th>
                <th>成功条目</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="batch in ws.state.imports.items" :key="batch.id">
                <td>第 {{ batch.project_number ?? '—' }} 批</td>
                <td>{{ sources[batch.source_type] || batch.source_type }}</td>
                <td>
                  {{ label(batch.status)
                  }}<small v-if="batch.error" class="rs-warning">{{
                    batch.error
                  }}</small>
                </td>
                <td>{{ batch.accepted_count }}</td>
                <td class="rs-actions">
                  <button @click="details(batch.id)">查看详情</button><button
                    v-if="batch.retryable"
                    :disabled="blocked"
                    @click="batchAction(batch.id, 'retry')"
                  >
                    重试
                  </button><button
                    v-if="['uploaded', 'importing'].includes(batch.status)"
                    :disabled="ws.state.working"
                    @click="batchAction(batch.id, 'cancel')"
                  >
                    停止
                  </button>
                </td>
              </tr>
              <tr v-if="!ws.state.imports.items.length">
                <td colspan="5" class="rs-empty">暂无导入记录</td>
              </tr>
            </tbody>
          </table>
        </div>
        <RescreenPagination
          :page="ws.state.imports"
          @change="(p, s) => ws.read(() => ws.loadImports(p, s))"
        />
      </section>
    </details>
    <RescreenDialog
      :open="detailOpen"
      title="导入与文件处理详情"
      icon="fas fa-file-import"
      @close="detailOpen = false"
    >
      <p v-if="detailLoading" role="status">正在读取导入详情…</p>
      <div v-else-if="detailFailed" role="alert">
        <p>读取详情失败，请重试。</p>
        <button @click="details(detailId)">重新读取</button>
      </div>
      <template v-else-if="batchDetail">
        <div class="batch-heading">
          <strong>{{ sources[batchDetail.source_type] || '文献导入' }}</strong><span class="rs-badge">{{ label(batchDetail.status) }}</span><small>第 {{ batchDetail.project_number ?? '—' }} 批</small>
        </div>
        <dl class="batch-summary">
          <div>
            <dt>成功导入</dt>
            <dd>{{ batchDetail.accepted_count }} 篇</dd>
          </div>
          <div>
            <dt>当前保留</dt>
            <dd>{{ batchDetail.reference_count }} 篇</dd>
          </div>
          <div>
            <dt>提交时间</dt>
            <dd>{{ formatTime(batchDetail.created_at) }}</dd>
          </div>
          <div>
            <dt>结束时间</dt>
            <dd>{{ formatTime(batchDetail.finished_at) }}</dd>
          </div>
        </dl>
        <p v-if="batchDetail.error" class="rs-warning">
          {{ batchDetail.error }}
        </p>
        <p
          v-if="batchDetail.source_type === 'screening'"
          class="batch-description"
        >
          本批次从初筛结果导入，保留题录与来源信息，没有独立上传的题录文件。
        </p>
        <p v-if="batchDetail.source_type === 'pdf'" class="batch-description">
          PDF 直接导入：文件校验与全文提取完成后，可用于 AI 复筛。
        </p>
        <article
          v-for="asset in batchDetail.assets || []"
          :key="asset.id"
          class="batch-file"
        >
          <strong>{{ asset.filename }}</strong>
          <p>
            {{ label(asset.status) }} · {{ formatSize(asset.size_bytes)
            }}<template v-if="asset.page_count">
              · {{ asset.page_count }} 页
            </template>
          </p>
          <p v-if="asset.error" class="rs-warning">{{ asset.error }}</p>
          <a
            v-if="asset.status === 'ready'"
            :href="`/api/fulltext/assets/${asset.id}/download/`"
            target="_blank"
            rel="noopener"
          >查看 PDF</a>
        </article>
        <p v-if="batchDetail.assets_truncated" class="batch-description">
          本弹窗展示前 50 个 PDF 文件，可在全文绑定步骤查看各篇文献。
        </p>
        <article
          v-for="file in batchDetail.files || []"
          :key="file.id"
          class="batch-file"
        >
          <strong>{{ file.filename }}</strong>
          <p>
            {{ formatSize(file.size_bytes) }} · 已解析
            {{ file.report?.parsed_entries ?? 0 }} 条
          </p>
          <a
            :href="`/api/rescreening/imports/files/${file.id}/download/`"
            target="_blank"
            rel="noopener"
          >下载原始题录</a>
          <details v-if="ws.state.info.capabilities.diagnostics && file.report">
            <summary>解析诊断</summary>
            <pre>{{ JSON.stringify(file.report, null, 2) }}</pre>
          </details>
        </article>
        <p
          v-if="
            batchDetail.source_type === 'bibliography' &&
              !batchDetail.files?.length
          "
          class="batch-description"
        >
          原始题录文件已清理或不可用。
        </p>
        <p
          v-if="
            batchDetail.source_type === 'pdf' && !batchDetail.assets?.length
          "
          class="batch-description"
        >
          当前没有可展示的 PDF 文件记录。
        </p>
      </template>
    </RescreenDialog>
  </div>
</template>
<script setup>
import { computed, inject, ref, onMounted, onBeforeUnmount } from 'vue'
import RescreenPagination from './RescreenPagination.vue'
import RescreenReferenceList from './RescreenReferenceList.vue'
import RescreenDialog from './RescreenDialog.vue'
import { label } from '../state'
const ws = inject('rescreen')
const activeTab = ref(
  ws.state.info.import_mode === "bibliography"
    ? "index"
    : ws.state.info.import_mode === "pdf"
      ? "pdf"
      : "screening",
);
const resetOpen = ref(false);
function selectMode(mode) {
  if (blocked.value || !tabs.some((tab) => tab.key === mode)) return;
  activeTab.value = mode;
  dragging.value = false;
}
async function resetCorpus() {
  const result = await ws.action(
    () =>
      ws.api.resetCorpus(ws.state.projectId, {
        confirm: true,
        expected_revision: ws.state.info.revision,
        expected_mode: ws.state.info.import_mode,
        expected_fingerprint: ws.state.info.fingerprint,
      }),
    '',
    false,
  )
  if (result) {
    resetOpen.value = false
    await ws.initialize(ws.state.projectId, 1)
  }
}
const fileInput = ref(null)
const dragging = ref(false)
const previewing = ref(false)
const importPending = computed(() =>
  ['uploaded', 'importing', 'cancelling', 'ready'].includes(ws.state.screeningImport?.status),
)
const uploadStatusTitle = computed(() => ({ transferring: '正在上传文件', processing: '上传完成，正在处理', completed: '文件处理完成', failed: '本次处理未完成' })[ws.state.uploadSession?.phase] || '文件处理')
const uploadStatusProgress = computed(() => {
  const session = ws.state.uploadSession
  if (!session) return null
  if (session.phase === 'transferring') return ws.state.uploadProgress ?? 0
  if (session.phase === 'completed') return 100
  if (session.pdf && session.assets?.length) {
    const done = session.assets.filter(asset => ['ready', 'failed', 'rejected'].includes(asset.status)).length
    return Math.round(done / session.assets.length * 100)
  }
  return null
})
const tabs = [
  { key: 'screening', label: '从初筛导入', icon: 'fas fa-database' },
  { key: 'pdf', label: '上传 PDF 全文', icon: 'fas fa-file-pdf' },
  { key: 'index', label: '上传题录', icon: 'fas fa-file-alt' },
]
function drop(event) {
  dragging.value = false
  if (!blocked.value) sendFiles(Array.from(event.dataTransfer?.files || []))
}
function sendFiles(files) {
  if (files.length && !blocked.value)
    ws.upload(files, activeTab.value === 'pdf', true)
}
const batchDetail = ref(null)
const detailOpen = ref(false)
const detailLoading = ref(false)
const detailFailed = ref(false)
const detailId = ref(null)
let detailEpoch = 0
onBeforeUnmount(() => {
  detailEpoch++
})
function formatTime(value) {
  return value ? new Date(value).toLocaleString() : '—'
}
function formatSize(bytes) {
  return bytes >= 1048576
    ? `${(bytes / 1048576).toFixed(1)} MB`
    : `${Math.ceil((bytes || 0) / 1024)} KB`
}
const sources = {
  screening: '初筛导入',
  bibliography: '题录上传',
  pdf: 'PDF 上传',
}
const blocked = computed(() => ws.state.working || ws.state.info.busy || previewing.value || importPending.value)
onMounted(() => ws.read(() => ws.loadImports()))
async function preview() {
  if (blocked.value) return
  previewing.value = true
  try {
    await ws.previewScreeningImport()
  } finally {
    previewing.value = false
  }
}
function importSource() {
  if (!blocked.value) ws.importScreening()
}
function upload(event) {
  const files = Array.from(event.target.files || [])
  event.target.value = ''
  sendFiles(files)
}
function batchAction(id, action) {
  ws.importAction(id, action)
}
async function details(id) {
  const epoch = ++detailEpoch
  detailId.value = id
  detailOpen.value = true
  detailLoading.value = true
  detailFailed.value = false
  batchDetail.value = null
  const result = await ws.read(() => ws.api.importDetail(id))
  if (epoch !== detailEpoch) return
  batchDetail.value = result
  detailFailed.value = !result
  detailLoading.value = false
}
function remove(row) {
  if (window.confirm(`移除“${row.title}”？历史记录会保留。`))
    ws.action(
      () => ws.api.remove(ws.state.projectId, [row.id], ws.state.info.revision),
      '已移除文献。',
    )
}
async function removeSelected() {
  if (
    !window.confirm(
      `移除所选 ${ws.state.selected.length} 篇文献？原始题录及历史记录会保留，不会自动恢复到当前列表。`,
    )
  )
    return
  const result = await ws.action(
    () =>
      ws.api.remove(
        ws.state.projectId,
        [...ws.state.selected],
        ws.state.info.revision,
      ),
    '已移除所选文献。',
  )
  if (result) ws.state.selected = []
}
</script>
<style scoped>
.clear-corpus-button {
  margin-left: auto;
  border: 1px solid #fecaca;
  border-radius: 8px;
  background: #fff;
  color: #b91c1c;
  padding: 8px 12px;
  font-size: 0.8rem;
  white-space: nowrap;
  cursor: pointer;
}
.clear-corpus-button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.qa-upload {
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
.upload-tabs {
  display: flex;
  gap: 8px;
}
.upload-tab {
  padding: 8px 16px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fff;
  cursor: pointer;
  font-size: 0.82rem;
  color: #64748b;
  transition: all 0.15s;
  display: flex;
  align-items: center;
  gap: 6px;
}
.upload-tab:hover {
  border-color: #6366f1;
  color: #6366f1;
}
.upload-tab:disabled:not(.active) {
  border-color: #e2e8f0;
  color: #94a3b8;
  cursor: not-allowed;
}
.upload-tab.active {
  border-color: #6366f1;
  background: #eef2ff;
  color: #6366f1;
  font-weight: 500;
}
.upload-panel {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 20px;
}
.dropzone {
  border: 2px dashed #e2e8f0;
  border-radius: 12px;
  padding: 40px 32px;
  text-align: center;
  cursor: pointer;
  transition: all 0.2s;
}
.dropzone:hover,
.dropzone--drag {
  border-color: #6366f1;
  background: #f0f4ff;
}
.dropzone p {
  margin: 4px 0;
  font-size: 0.85rem;
  color: #64748b;
}
.dropzone--import {
  cursor: default;
}
.dropzone--import:hover {
  border-color: #6366f1;
  background: #f5f3ff;
}
.dropzone--uploading {
  cursor: default;
  border-color: #6366f1;
  background: #f0f4ff;
}
.link-text {
  color: #6366f1;
  font-weight: 600;
}
.import-inline-actions {
  display: flex;
  gap: 10px;
  align-items: center;
  justify-content: center;
  margin-top: 16px;
  flex-wrap: wrap;
}
.import-result {
  margin-top: 10px;
  font-size: 0.82rem;
}
.result-ok {
  color: #10b981;
  font-weight: 500;
}
.upload-result-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  border-radius: 8px;
  font-size: 0.82rem;
  font-weight: 500;
  margin-top: 10px;
}
.result-ok-bar {
  background: #d1fae5;
  color: #065f46;
}
.result-err-bar {
  background: #fee2e2;
  color: #991b1b;
}
.ref-list-section {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  overflow: hidden;
}
.ref-list-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14px 16px;
  border-bottom: 1px solid #f1f5f9;
}
.ref-list-header h4 {
  margin: 0;
  font-size: 0.88rem;
  font-weight: 600;
  color: #1e293b;
}
.ref-stats {
  font-size: 0.75rem;
  color: #64748b;
}
.ref-table-wrap {
  overflow-x: auto;
  max-height: 340px;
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
  padding: 8px 12px;
  border-bottom: 1px solid #f1f5f9;
  color: #334155;
  vertical-align: middle;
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
.tag-purple {
  background: #ede9fe;
  color: #5b21b6;
}
.tag-gray {
  background: #f1f5f9;
  color: #64748b;
}
.tag-red {
  background: #fee2e2;
  color: #991b1b;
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
.qa-select {
  padding: 7px 10px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  font-size: 0.82rem;
  background: #fff;
}
.bib-msg {
  font-size: 0.82rem !important;
  color: #10b981 !important;
  margin-top: 12px !important;
  font-weight: 500;
}

.upload-hint {
  font-size: 0.75rem;
  color: #64748b;
  line-height: 1.6;
}
.batch-heading {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.batch-heading small {
  margin-left: auto;
  color: #94a3b8;
}
.batch-summary {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin: 18px 0;
}
.batch-summary > div {
  padding: 12px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}
.batch-summary dt {
  color: #94a3b8;
  font-size: 0.76rem;
}
.batch-summary dd {
  margin: 4px 0 0;
  font-size: 0.84rem;
  overflow-wrap: anywhere;
}
.batch-description {
  color: #64748b;
  font-size: 0.8rem;
  line-height: 1.7;
}
.batch-file {
  margin-top: 12px;
  padding: 12px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}
.batch-file strong {
  display: block;
  overflow-wrap: anywhere;
}
.batch-file p {
  margin: 6px 0;
  color: #64748b;
  font-size: 0.8rem;
}
.batch-file a {
  color: #6366f1;
  font-size: 0.8rem;
}
.batch-file pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 0.72rem;
}
.import-history {
  background: white;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px 16px;
}
.import-result .btn-primary {
  margin: 12px auto 0;
}
.dropzone[aria-disabled='true'] {
  opacity: 0.55;
  cursor: not-allowed;
}

.step-header { flex-wrap: wrap; gap: 12px; }
.step-header > div:nth-child(2) { flex: 1; min-width: 220px; }
.step-header .upload-tabs { margin-left: auto; padding: 4px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; gap: 2px; flex-wrap: wrap; }
.step-header .upload-tab { padding: 7px 10px; font-size: .76rem; white-space: nowrap; border-color: transparent; background: transparent; }
.step-header .upload-tab.active { background: #fff; border-color: #c7d2fe; box-shadow: 0 2px 5px #6366f10a; }
.upload-status { border: 1px solid #c7d2fe; border-radius: 12px; padding: 16px 18px; background: #f8faff; }
.upload-status.completed { border-color: #a7f3d0; background: #f0fdf9; }
.upload-status.failed { border-color: #fecaca; background: #fff7f7; }
.upload-status-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size: .83rem; color: #475569; }
.upload-status-heading i { color: #6366f1; margin-right: 8px; }
.upload-status-progress { display: block; width: 100%; height: 7px; margin: 12px 0; accent-color: #6366f1; appearance: none; border: 0; border-radius: 999px; overflow: hidden; background: #e0e7ff; }
.upload-status-progress::-webkit-progress-bar { background: #e0e7ff; border-radius: 999px; }
.upload-status-progress::-webkit-progress-value { background: linear-gradient(90deg,#6366f1,#8b5cf6); border-radius: 999px; }
.upload-status-progress::-moz-progress-bar { background: #6366f1; }
.upload-status-progress:indeterminate { background: linear-gradient(90deg,#e0e7ff,#818cf8,#e0e7ff); background-size: 200% 100%; animation: processing-slide 1.4s linear infinite; }
.upload-status-progress:indeterminate::-webkit-progress-bar { background: transparent; }
@keyframes processing-slide { to { background-position: -200% 0; } }
@media(prefers-reduced-motion: reduce) { .upload-status-progress:indeterminate { animation: none; } }
.upload-status p { margin: 0; color: #64748b; font-size: .75rem; }
.upload-file-list { display: grid; gap: 6px; list-style: none; padding: 0; margin: 12px 0 0; max-height: 140px; overflow: auto; }
.upload-file-list li { display: flex; align-items: center; gap: 8px; font-size: .74rem; color: #64748b; }
.upload-file-list li span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.upload-file-list small { margin-left: auto; flex: none; }
.upload-feedback { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 12px 16px; border-radius: 10px; font-size: .8rem; }
.upload-feedback.success { color: #047857; background: #ecfdf5; }
.upload-feedback.error { color: #b91c1c; background: #fef2f2; }
.upload-feedback button { border: 0; background: none; color: inherit; cursor: pointer; }
@media(max-width: 700px) { .step-header .upload-tabs { margin-left: 0; width: 100%; } .upload-tab { flex: 1; justify-content: center; } }
</style>
