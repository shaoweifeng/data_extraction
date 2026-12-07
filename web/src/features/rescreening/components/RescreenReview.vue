<template>
  <div class="step-review rescreen-review">
    <div class="review-body">
      <div class="list-panel">
        <form class="search-box" @submit.prevent="search">
          <i class="fas fa-search"></i
          ><input
            v-model="query"
            type="search"
            maxlength="200"
            placeholder="搜索标题或 DOI…"
            aria-label="搜索待审文献"
          /><button type="submit" aria-label="搜索">
            <i class="fas fa-arrow-right"></i>
          </button>
        </form>
        <div class="tab-bar">
          <button
            v-for="tab in tabs"
            :key="tab.key"
            class="tab-btn"
            :class="{ active: status === tab.key }"
            :disabled="ws.state.working || advancing"
            @click="switchTab(tab.key)"
          >
            <span class="tab-label">{{ tab.label }}</span
            ><span class="tab-count-num">{{ tabCount(tab.key) }}</span>
          </button>
        </div>
        <div class="ref-list">
          <button
            v-for="(row, index) in ws.state.refs.items"
            :key="row.id"
            class="ref-item"
            :class="{
              selected: ws.state.detail?.id === row.id,
              override: row.review_valid,
            }"
            :disabled="ws.state.working || advancing"
            @click="open(row)"
          >
            <span class="ref-num">{{
              (ws.state.refs.page - 1) * ws.state.refs.page_size + index + 1
            }}</span>
            <span class="ref-main"
              ><span class="ref-title" :title="row.title">{{ row.title }}</span
              ><span class="ref-sub"
                ><span>{{ row.publication_year || '未知年份' }}</span
                ><span class="ref-journal">{{
                  row.journal || '未知期刊'
                }}</span></span
              ></span
            >
            <span class="ref-status"
              ><span v-if="row.needs_reconfirmation" class="badge conflict"
                >重确认</span
              ><span
                v-else-if="row.decision"
                class="badge human"
                :class="row.decision"
                >{{ decisionLabel(row.decision) }}</span
              ><span
                v-else-if="row.suggestion === 'conflict'"
                class="badge conflict"
                >分歧</span
              ><span
                v-else-if="row.suggestion"
                class="badge ai"
                :class="row.suggestion"
                >AI · {{ decisionLabel(row.suggestion) }}</span
              ><span v-else class="badge pending">待审</span></span
            >
          </button>
          <p v-if="!ws.state.refs.items.length" class="list-empty">
            没有符合条件的文献
          </p>
        </div>
        <div class="review-list-footer">
          <RescreenPagination
            :page="ws.state.refs"
            :disabled="ws.state.working || advancing"
            @change="changePage"
          />
          <p>
            已最终确认 {{ ws.state.info.counts.finalized }} /
            {{ ws.state.info.counts.total }} 篇
          </p>
          <button
            v-if="ws.state.info.counts.needs_reconfirmation"
            class="reconfirm-btn"
            @click="switchTab('reconfirm')"
          >
            查看
            {{ ws.state.info.counts.needs_reconfirmation }} 篇需重新确认文献
          </button>
        </div>
      </div>
      <div v-if="ws.state.detail" class="detail-panel">
        <div class="detail-meta">
          <div class="title-row">
            <h3 class="detail-title">{{ ws.state.detail.title }}</h3>
            <span
              class="fulltext-badge"
              :class="pdfUrl ? 'bound' : 'unbound'"
              >{{ fulltextLabel(ws.state.detail.fulltext_status) }}</span
            >
          </div>
          <div class="detail-info-row">
            <span class="info-chip"
              ><i class="fas fa-user"></i
              >{{
                ws.state.detail.bibliography.authors?.join('，') || '作者未提供'
              }}</span
            ><span class="info-chip"
              ><i class="fas fa-calendar"></i
              >{{ ws.state.detail.publication_year || '年份未提供' }}</span
            ><span class="info-chip"
              ><i class="fas fa-book"></i
              >{{ ws.state.detail.bibliography.journal || '期刊未提供' }}</span
            ><span v-if="ws.state.detail.doi" class="info-chip"
              ><i class="fas fa-fingerprint"></i>{{ ws.state.detail.doi }}</span
            >
          </div>
        </div>
        <div class="review-reading-grid">
          <div class="abstract-box">
            <div class="abstract-box-header">
              <span class="section-label"
                ><i class="fas fa-file-pdf"></i>PDF 全文</span
              >
              <div class="pdf-actions">
                <button
                  :disabled="ws.state.working || advancing"
                  @click="reload"
                >
                  <i class="fas fa-sync-alt"></i>刷新</button
                ><a
                  :href="`/workspace/${ws.state.projectId}?stage=SCREEN_2&rescreen_step=2`"
                  >查看 / 更改全文</a
                ><a v-if="pdfUrl" :href="pdfUrl" target="_blank" rel="noopener"
                  >新窗口打开</a
                >
              </div>
            </div>
            <div v-if="pdfUrl" class="abstract-box-body pdf-body">
              <RescreenPdf :url="ws.state.detail.pdf_url" :page="page" />
            </div>
            <div v-else class="fulltext-empty">
              <i class="fas fa-file-pdf"></i
              ><strong>{{
                ws.state.detail.asset_id ? '全文暂不可读' : '没有绑定全文'
              }}</strong
              ><span
                >返回“全文查找绑定”上传或绑定
                PDF；确实无法获取时，可标记“全文未获取”。</span
              >
              <a
                class="fulltext-upload-link"
                :href="`/workspace/${ws.state.projectId}?stage=SCREEN_2&rescreen_step=2`"
                >上传 / 绑定全文</a
              >
            </div>
          </div>
          <section class="detail-ai" aria-label="AI 判断与审核历史">
            <div class="ai-review-content">
              <h4 class="ai-section-heading">AI 判断结果</h4>
              <div
                v-if="ws.state.detail.needs_reconfirmation"
                class="conflict-banner"
              >
                <i class="fas fa-exclamation-triangle"></i>输入、标准或 AI
                建议已更新，原决定保留，需要重新确认。
              </div>
              <div class="ai-result-row">
                <span class="badge ai" :class="ws.state.aiDetail?.consensus"
                  >AI：{{ decisionLabel(ws.state.aiDetail?.consensus) }}</span
                >
              </div>
              <RescreenEvidence
                :key="ws.state.detail.id"
                :detail="ws.state.aiDetail"
                compact
                @page="showEvidence"
              />
              <details @toggle="historyToggle">
                <summary>人工审核历史</summary>
                <article
                  v-for="event in ws.state.history.items"
                  :key="event.id"
                  class="rs-inset"
                >
                  <strong
                    >{{ decisionLabel(event.payload.decision) }} ·
                    {{ event.author || '原用户已删除' }}</strong
                  ><small>{{
                    new Date(event.created_at).toLocaleString()
                  }}</small>
                  <p v-if="event.payload.exclusion_reason">
                    {{ event.payload.exclusion_reason }}
                  </p>
                  <p v-if="event.payload.note" class="rs-wrap">
                    {{ event.payload.note }}
                  </p>
                </article>
                <RescreenPagination
                  :page="ws.state.history"
                  @change="(p, s) => ws.read(() => ws.loadHistory(p, s))"
                />
              </details>
            </div>
            <div class="detail-action">
              <div class="review-action-heading">
                <strong>人工决定</strong>
                <span v-if="dirty" class="rs-warning">未保存</span>
                <span v-else-if="decision" class="saved-hint">已保存</span>
              </div>
              <div class="action-btns">
                <button
                  v-for="choice in decisions"
                  :key="choice.value"
                  class="action-btn"
                  :class="[choice.value, { active: decision === choice.value }]"
                  :aria-pressed="decision === choice.value"
                  :disabled="
                    blocked ||
                    (choice.value === 'not_retrieved' &&
                      !!ws.state.detail.asset_id &&
                      !['failed', 'rejected'].includes(
                        ws.state.detail.fulltext_status,
                      ))
                  "
                  @click="chooseDecision(choice.value)"
                >
                  <i :class="choice.icon"></i>{{ choice.text }}
                </button>
              </div>
              <div v-if="decision === 'excluded'" class="inline-reason">
                <label for="rescreen-reason-choice" class="reason-wrap-label"
                  >排除理由 <span class="rs-warning">必填</span></label
                >
                <select
                  id="rescreen-reason-choice"
                  :disabled="blocked"
                  aria-label="快速选择排除标准"
                  @change="reason = $event.target.value"
                  :value="
                    ws.state.info.configuration.criteria.some(
                      (c) => c.text === reason,
                    )
                      ? reason
                      : ''
                  "
                >
                  <option value="">选择标准，或在下方填写理由</option>
                  <option
                    v-for="criterion in ws.state.info.configuration.criteria"
                    :key="criterion.id"
                    :value="criterion.text"
                  >
                    {{ criterion.text }}
                  </option>
                </select>
                <textarea
                  id="rescreen-review-reason"
                  v-model="reason"
                  rows="2"
                  maxlength="2000"
                  placeholder="填写或补充排除理由…"
                  aria-label="排除理由"
                  :disabled="blocked"
                />
              </div>
              <label
                class="reason-wrap-label note-label"
                for="rescreen-review-note"
                >备注（可选）</label
              >
              <textarea
                id="rescreen-review-note"
                v-model="note"
                maxlength="4000"
                rows="2"
                placeholder="记录需要留意的信息…"
                :disabled="blocked"
              />
              <small v-if="ws.state.info.busy" class="rs-warning"
                >后台任务处理期间暂不能修改审核。</small
              >
              <div class="review-save-actions">
                <button :disabled="!canSave" @click="save">保存</button>
                <button
                  class="primary"
                  :disabled="!canSave"
                  @click="saveAndNext"
                >
                  {{ advancing ? '正在切换…' : '保存并下一篇'
                  }}<i class="fas fa-arrow-right"></i>
                </button>
              </div>
            </div>
          </section>
        </div>
      </div>
      <div v-else class="detail-panel">
        <div class="detail-empty">
          <i class="fas fa-file-alt"></i><span>请选择一篇文献</span>
        </div>
      </div>
    </div>
  </div>
</template>
<script setup>
import { computed, inject, ref, watch, onBeforeUnmount, onMounted } from 'vue'
import { decisionLabel, fulltextLabel, safePdfUrl } from '../state'
import RescreenPagination from './RescreenPagination.vue'
import RescreenEvidence from './RescreenEvidence.vue'
import RescreenPdf from './RescreenPdf.vue'
import { nextReviewTarget } from '../reviewNavigation'
const ws = inject('rescreen')
const query = ref(ws.state.filters.q)
const status = ref(ws.state.filters.status)
const page = ref(1)
const advancing = ref(false)
const blocked = computed(
  () => advancing.value || ws.state.working || ws.state.info.busy,
)
const decision = ref('')
const reason = ref('')
const note = ref('')
const original = ref('')
const decisions = [
  { value: 'included', text: '纳入', icon: 'fas fa-check' },
  { value: 'excluded', text: '排除', icon: 'fas fa-times' },
  { value: 'pending', text: '待定', icon: 'fas fa-question' },
  { value: 'not_retrieved', text: '全文未获取', icon: 'fas fa-file-excel' },
]
const fingerprint = computed(() =>
  JSON.stringify([decision.value, reason.value, note.value]),
)
const dirty = computed(
  () => !!ws.state.detail && fingerprint.value !== original.value,
)
const canSave = computed(
  () =>
    !blocked.value &&
    !!decision.value &&
    (decision.value !== 'excluded' || !!reason.value.trim()),
)
const pdfUrl = computed(() => safePdfUrl(ws.state.detail?.pdf_url, page.value))
watch(
  () => ws.state.detail,
  (detail) => {
    if (!detail) return
    decision.value = detail.review?.decision || ''
    reason.value = detail.review?.exclusion_reason || ''
    note.value = detail.review?.note || ''
    page.value = 1
    original.value = fingerprint.value
  },
  { immediate: true },
)
watch(
  dirty,
  (value) => {
    ws.state.reviewDirty = value
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  ws.state.reviewDirty = false
})
function open(row) {
  if (ws.state.working || advancing.value) return
  if (dirty.value && !window.confirm('当前修改尚未保存，确定切换文献？')) return
  ws.read(() => ws.selectReference(row.id))
}
function reload() {
  if (ws.state.working || advancing.value) return
  if (dirty.value && !window.confirm('刷新会放弃未保存修改，是否继续？')) return
  ws.read(() => ws.selectReference(ws.state.detail.id))
}
async function search() {
  if (ws.state.working || advancing.value) return
  if (dirty.value && !window.confirm('当前修改尚未保存，确定切换列表？')) return
  ws.state.filters = { q: query.value, status: status.value }
  await loadList(1)
}
async function save() {
  const detail = ws.state.detail
  if (!detail || !canSave.value) return null
  const payload = {
    input_version: detail.input_version,
    expected_version: detail.review_version,
    criteria_revision_id: detail.criteria_revision_id,
    suggestion_id: detail.suggestion_id,
    suggestion_revision: detail.suggestion_revision,
    decision: decision.value,
    exclusion_reason: decision.value === 'excluded' ? reason.value : '',
    note: note.value,
  }
  const result = await ws.action(
    () => ws.api.saveReview(detail.id, payload),
    '人工决定已保存，统计已同步。',
  )
  if (result && ws.state.step === 5 && ws.state.detail?.id === detail.id)
    ws.state.detail = result
  return result
}
function showEvidence(value) {
  page.value = value
}
function historyToggle(event) {
  if (event.target.open) ws.read(() => ws.loadHistory())
}

const tabs = [
  { key: '', label: '全部' },
  { key: 'unreviewed', label: '未完成' },
  { key: 'conflict', label: '分歧' },
  { key: 'included', label: '纳入' },
  { key: 'excluded', label: '排除' },
  { key: 'pending', label: '待定' },
  { key: 'not_retrieved', label: '全文未获取' },
]
function tabCount(key) {
  const counts = ws.state.info.counts
  return (
    {
      '': counts.total,
      unreviewed: counts.remaining,
      conflict: counts.conflict,
      included: counts.included,
      excluded: counts.excluded,
      pending: counts.pending,
      not_retrieved: counts.not_retrieved,
    }[key] ?? '—'
  )
}
async function switchTab(value) {
  if (ws.state.working || advancing.value) return
  if (dirty.value && !window.confirm('当前修改尚未保存，确定切换列表？')) return
  status.value = value
  ws.state.filters = { q: query.value, status: value }
  await loadList(1)
}
async function changePage(p, s) {
  if (ws.state.working || advancing.value) return
  if (dirty.value && !window.confirm('当前修改尚未保存，确定切换页码？')) return
  await loadList(p, s)
}
async function loadList(p, s) {
  const projectId = ws.state.projectId
  const result = await ws.read(() => ws.loadReferences(p, s))
  if (!result || ws.state.step !== 5 || ws.state.projectId !== projectId) return
  if (result.items.length)
    await ws.read(() => ws.selectReference(result.items[0].id))
  else {
    ws.clearReference()
  }
}
function chooseDecision(value) {
  if (!blocked.value) decision.value = value
}
async function saveAndNext() {
  if (!canSave.value) return
  const context = {
    id: ws.state.detail.id,
    index: ws.state.refs.items.findIndex(
      (row) => row.id === ws.state.detail.id,
    ),
    projectId: ws.state.projectId,
    filters: JSON.stringify(ws.state.filters),
  }
  // save() refreshes the filtered list; a completed record may disappear from it.
  const result = await save()
  if (
    !result ||
    ws.state.step !== 5 ||
    ws.state.projectId !== context.projectId ||
    ws.state.detail?.id !== context.id ||
    JSON.stringify(ws.state.filters) !== context.filters
  )
    return
  advancing.value = true
  try {
    const target = nextReviewTarget(ws.state.refs, context)
    if (target?.id) await ws.read(() => ws.selectReference(target.id))
    else if (target?.page) await loadList(target.page)
    else ws.state.notice = '已保存，已到当前列表末尾。'
  } finally {
    advancing.value = false
  }
}
onMounted(() => {
  if (!ws.state.detail && ws.state.refs.items.length)
    ws.read(() => ws.selectReference(ws.state.refs.items[0].id))
})
watch(
  () => ws.state.refs,
  (value) => {
    if (ws.state.step === 5 && !ws.state.detail && value.items.length)
      ws.read(() => ws.selectReference(value.items[0].id))
  },
)
</script>
<style scoped>
.step-review {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 540px;
  height: 100%;
  overflow: hidden;
}
.review-body {
  display: flex;
  flex: 1;
  min-height: 0;
  overflow: hidden;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}
.list-panel {
  width: 260px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  border-right: 1px solid #e2e8f0;
  overflow: hidden;
}
.search-box {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 14px;
  border-bottom: 1px solid #f1f5f9;
  color: #94a3b8;
}
.list-panel .search-box input {
  flex: 1;
  min-width: 0;
  border: 0;
  padding: 0;
  background: transparent;
}
.search-box button {
  padding: 4px;
  border: 0;
  background: none;
  color: #64748b;
}
.tab-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 8px;
  border-bottom: 1px solid #e2e8f0;
}
.tab-bar .tab-btn {
  flex: 1 0 27%;
  display: flex;
  gap: 5px;
  justify-content: center;
  border: 0;
  padding: 6px 4px;
  background: transparent;
  color: #64748b;
  font-size: 11px;
  font-weight: 400;
}
.tab-bar .tab-btn.active {
  background: #eef2ff;
  color: #4f46e5;
}
.tab-count-num {
  font-variant-numeric: tabular-nums;
}
.ref-list {
  flex: 1;
  overflow-y: auto;
}
.list-panel .ref-item {
  width: 100%;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  text-align: left;
  border: 0;
  border-left: 3px solid transparent;
  border-radius: 0;
  border-bottom: 1px solid #f1f5f9;
  padding: 14px 10px;
  background: white;
}
.list-panel .ref-item:hover {
  background: #f8fafc;
}
.list-panel .ref-item.selected {
  border-left-color: #6366f1;
  background: #eef2ff;
}
.ref-num {
  color: #94a3b8;
  font-size: 11px;
  min-width: 16px;
  padding-top: 2px;
}
.ref-main {
  flex: 1;
  min-width: 0;
}
.ref-title {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
  font-size: 12px;
  line-height: 1.6;
  font-weight: 500;
  color: #334155;
}
.ref-sub {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 5px;
  font-size: 11px;
  color: #94a3b8;
  font-weight: 400;
}
.ref-journal {
  max-width: 110px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ref-status {
  max-width: 70px;
  flex-shrink: 0;
}
.badge {
  display: inline-flex;
  border-radius: 4px;
  padding: 2px 5px;
  font-size: 10px;
  font-weight: 500;
  background: #f1f5f9;
  color: #64748b;
}
.badge.included {
  background: #f0fdf4;
  color: #15803d;
}
.badge.excluded {
  background: #fef2f2;
  color: #b91c1c;
}
.badge.pending,
.badge.conflict {
  background: #fffbeb;
  color: #a16207;
}
.list-empty {
  text-align: center;
  padding: 20px;
  color: #94a3b8;
}
.review-list-footer {
  border-top: 1px solid #e2e8f0;
  padding: 10px;
}
.review-list-footer p {
  font-size: 11px;
  color: #94a3b8;
  text-align: center;
  margin: 8px 0 0;
}
.review-list-footer :deep(.rs-pagination) {
  padding: 0;
  justify-content: center;
  gap: 5px;
}
.review-list-footer :deep(.rs-pagination > span) {
  width: 100%;
  text-align: center;
}
.reconfirm-btn {
  margin-top: 8px;
  width: 100%;
  color: #b45309;
}
.detail-panel {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  container-type: inline-size;
}
.detail-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  gap: 12px;
  color: #94a3b8;
}
.detail-empty i {
  font-size: 28px;
}
.detail-meta {
  padding: 16px 18px;
  flex-shrink: 0;
  border-bottom: 1px solid #f1f5f9;
}
.title-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.detail-title {
  margin: 0;
  font-size: 15px;
  line-height: 1.5;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.detail-info-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin-top: 7px;
}
.info-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #64748b;
  font-size: 11px;
  max-width: 100%;
  overflow-wrap: anywhere;
}
.fulltext-badge {
  flex-shrink: 0;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 11px;
  background: #f1f5f9;
  color: #64748b;
}
.fulltext-badge.bound {
  background: #f0fdf4;
  color: #15803d;
}
.review-reading-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.abstract-box {
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.abstract-box-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  background: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}
.section-label {
  font-size: 11px;
  color: #64748b;
  display: flex;
  align-items: center;
  gap: 5px;
}
.pdf-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}
.pdf-actions button,
.pdf-actions a {
  border: 0;
  background: transparent;
  padding: 0;
  font-size: 11px;
  text-decoration: none;
  color: #6366f1;
}
.abstract-box-body {
  flex: 1;
  min-height: 0;
}
.pdf-body :deep(.rs-pdf-viewer),
.pdf-body :deep(iframe) {
  height: 100%;
  width: 100%;
  border: 0;
}
.fulltext-empty {
  flex: 1;
  min-height: 200px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 24px;
  text-align: center;
  background: #f8fafc;
  color: #94a3b8;
}
.fulltext-empty strong {
  color: #64748b;
}
.fulltext-empty span {
  max-width: 360px;
  font-size: 12px;
}
.fulltext-upload-link {
  padding: 8px 12px;
  border-radius: 6px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 12px;
  text-decoration: none;
}
.detail-ai {
  min-height: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  border-left: 1px solid #e2e8f0;
  overflow-y: auto;
  background: #fff;
}
.ai-review-content {
  padding: 16px;
}
.ai-section-heading {
  margin: 0 0 10px;
  color: #64748b;
  font-size: 12px;
  font-weight: 500;
}
.ai-result-row {
  margin-bottom: 8px;
}
.conflict-banner {
  padding: 10px;
  margin-bottom: 10px;
  border-radius: 6px;
  background: #fffbeb;
  color: #b45309;
  font-size: 12px;
}
.detail-ai :deep(.rs-model-result p) {
  margin: 6px 0;
  font-size: 12px;
}
.detail-ai :deep(.evidence-list) {
  grid-template-columns: minmax(0, 1fr);
}
.detail-ai details {
  margin-top: 12px;
  font-size: 12px;
}
.detail-ai summary {
  cursor: pointer;
  color: #64748b;
}
.detail-action {
  margin-top: auto;
  padding: 16px;
  border-top: 1px solid #e2e8f0;
  background: #fff;
}
.review-action-heading {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  align-items: center;
  margin-bottom: 12px;
  font-size: 12px;
}
.review-action-heading strong {
  font-weight: 600;
}
.saved-hint {
  color: #94a3b8;
  font-size: 11px;
}
.action-btns {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}
.action-btns .action-btn {
  font-size: 12px;
  padding: 8px 4px;
  font-weight: 500;
}
.action-btns .action-btn.not_retrieved {
  grid-column: 1 / -1;
  border: 0;
  background: #f8fafc;
  color: #64748b;
}
.action-btn.included.active {
  background: #f0fdf4;
  border-color: #86efac;
  color: #15803d;
}
.action-btn.excluded.active {
  background: #fef2f2;
  border-color: #fca5a5;
  color: #b91c1c;
}
.action-btn.pending.active {
  background: #fffbeb;
  border-color: #fde68a;
  color: #a16207;
}
.action-btn.not_retrieved.active {
  color: #4f46e5;
  background: #eef2ff;
}
.reason-wrap-label {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 14px 0 6px;
  font-size: 11px;
  color: #64748b;
}
.inline-reason select {
  width: 100%;
  margin-bottom: 6px;
}
.detail-action textarea {
  min-height: 58px;
  max-height: 160px;
  resize: vertical;
}
.review-save-actions {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
@media (max-width: 1100px) {
  .list-panel {
    width: 230px;
  }
  .review-reading-grid {
    grid-template-columns: minmax(0, 1fr) 270px;
  }
}
@container (max-width: 620px) {
  .review-reading-grid {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: 460px auto;
    overflow-y: auto;
  }
  .detail-ai {
    overflow: visible;
    border-left: 0;
    border-top: 1px solid #e2e8f0;
  }
}
@media (max-width: 900px) {
  .step-review {
    height: auto;
    min-height: 0;
    overflow: auto;
  }
  .review-body {
    flex-direction: column;
    overflow: visible;
  }
  .list-panel {
    width: 100%;
    max-height: 320px;
    border-right: 0;
    border-bottom: 1px solid #e2e8f0;
  }
  .detail-panel {
    overflow: visible;
  }
  .review-reading-grid {
    min-height: 640px;
    flex: none;
  }
}
@media (max-width: 640px) {
  .review-reading-grid {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: 460px auto;
    overflow: visible;
  }
  .detail-ai {
    border-left: 0;
    border-top: 1px solid #e2e8f0;
    overflow: visible;
  }
}
</style>
