<template>
  <div class="research-shell">
    <nav class="search-step-bar" aria-label="检索流程">
      <WorkflowStepIndicator :steps="searchSteps" :current-step="s.step + 1" @select="s.step = $event - 1" />
    </nav>
    <div class="research-body">
      <div class="research-main">
        <section class="research-workspace">
          <div v-if="s.error" role="alert" class="notice error"><span>{{ s.error }}</span><button aria-label="关闭错误提示" @click="s.error = ''">×</button></div>
          <div v-if="s.notice" role="status" class="notice success"><span>{{ s.notice }}</span><button aria-label="关闭提示" @click="ws.clearNotice()">×</button></div>
          <SearchAssistanceBar :ai="ai" />
          <div v-show="s.step === 0" class="search-design-panel">
            <SearchStrategyBuilder :project-id="projectId" :user-id="auth.user?.id || 0" :can-configure-prompt="auth.canConfigureScreeningPrompt" :disabled="s.busy" :history-refresh-key="historyRefreshKey" @topic-change="ws.setTopic($event)" @strategy-status="updateDesignStatus" @apply="startDesignedSearch" @strategy-change="migrationDraft = $event" />
          </div>
          <div v-show="s.step === 1">
            <div class="execute-setup">
              <form class="panel step-wrap search-execute" @submit.prevent="ws.startPreview()">
                <div class="step-head"><div class="step-head-icon search-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><ellipse cx="12" cy="5" rx="8" ry="3" /><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0" /></svg></div><div><h2 class="step-title">执行检索</h2><p class="step-subtitle">先确认预览题录，再获取完整结果</p></div></div>
                <div class="grid">
                  <label>数据库<select v-model="s.form.source"><option value="pubmed">PubMed</option></select></label>
                  <label>预览范围<select v-model.number="s.form.limit"><option :value="50">前 50 条</option><option :value="100">前 100 条</option><option :value="200">前 200 条</option></select></label>
                </div>
                <label>检索式<textarea v-model="s.form.query" rows="4" minlength="2" required placeholder="粘贴数据库原生检索式，也可返回第一步设计" /></label>
                <PublicationDateFilter v-model="s.form.date_range" :disabled="s.busy" />
                <div class="execute-actions"><button class="primary" :disabled="s.busy || !s.initialized || !!s.activeRun">获取预览</button><span class="hint">{{ s.activeRun ? `检索 #${runNumber(s.activeRun)} 正在${statusLabel(s.activeRun.status)}，可在下方停止。` : '数据库检索不消耗 AI 积分。' }}</span></div>
              </form>
              <section class="panel run-list">
                <div class="section-title">
                  <h2>获取进度与检索记录</h2>
                  <div class="actions">
                    <select class="history-scope" aria-label="检索记录范围" :value="s.historyScope" :disabled="s.busy || s.loading" @change="ws.setHistoryScope($event.target.value)">
                      <option value="topic">当前主题</option><option value="project">项目全部主题</option>
                    </select>
                    <span class="hint">部分结果会保留，重试会新建一轮</span>
                    <button :disabled="s.busy || s.loading" @click="ws.refresh()">{{ s.loading ? '刷新中…' : '刷新' }}</button>
                  </div>
                </div>
                <div v-if="s.activeRun && !s.searches.some(run => run.id === s.activeRun.id)" class="active-summary" role="status"><span v-if="s.activeRun.topic && s.activeRun.topic !== s.topic">其他主题「{{ s.activeRun.topic }}」 · </span>检索 #{{ runNumber(s.activeRun) }} {{ statusLabel(s.activeRun.status) }} · 已保存 {{ number(s.activeRun.retrieved) }} 条 <button :disabled="s.busy" @click="ws.view(s.activeRun.id)">查看当前运行</button><button :disabled="s.busy" @click="ws.cancel(s.activeRun.id)">停止获取</button></div>
                <p v-if="s.loading && !s.initialized" class="empty">正在读取检索记录…</p>
                <p v-else-if="!s.searches.length" class="empty">{{ s.historyScope === 'project' ? '项目暂无检索记录。' : '当前主题暂无检索记录，可切换至项目全部主题查看。' }}</p>
                <article v-for="run in s.searches" :key="run.id" class="run">
                  <div class="run-line">
                    <div class="run-copy">
                      <div class="run-heading"><strong>{{ sourceLabel(run.source) }} · #{{ runNumber(run) }} <span class="kind">{{ isPreview(run) ? '题录预览' : run.limit ? '指定范围获取' : '完整获取' }}</span></strong><span class="badge" :class="run.status">{{ statusLabel(run.status) }}</span></div>
                    </div><div class="run-actions">
                      <button v-if="run.retrieved && run.status !== 'expired'" :disabled="s.busy" @click="isPreview(run) ? ws.openPreview(run) : ws.view(run.id)">{{ isPreview(run) ? '查看预览' : '查看题录' }}</button>
                      <button v-if="isPreview(run) && run.status === 'completed' && run.retrieved" class="primary" :disabled="s.busy || !!s.activeRun" @click="ws.startFull(run)">导出所有</button>

                      <button v-if="active(run.status)" :disabled="s.busy" @click="ws.cancel(run.id)">停止获取</button>
                      <button v-if="retryable(run)" :disabled="s.busy || !!s.activeRun" @click="ws.retry(run.id)">新一轮重试</button>
                      <template v-if="!isPreview(run) && ['completed', 'partial', 'cancelled'].includes(run.status) && run.retrieved">
                        <button :disabled="s.busy" @click="ws.download(run.id, 'ris')">下载 RIS</button>
                        <button :disabled="s.busy" @click="ws.download(run.id, 'nbib')">下载 NBIB</button>
                        <button v-if="run.status !== 'cancelled' && (!run.screening_batch_id || run.screening_import_state === 'removed')" class="primary" :disabled="s.busy" @click="handoff(run)">转入初筛</button>
                      </template>
                    </div>
                  </div>
                  <div class="run-meta">
                    <span v-if="s.historyScope === 'project'">{{ run.topic || '手动检索' }}</span>
                    <button class="run-query-toggle" :aria-expanded="!!expandedRunQueries[run.id]" :aria-controls="`run-query-${run.id}`" @click="expandedRunQueries[run.id] = !expandedRunQueries[run.id]">{{ expandedRunQueries[run.id] ? '▾' : '▸' }} 查看检索式</button>
                    <span>已保存 <b>{{ number(run.retrieved) }}</b> 条 · 命中 {{ number(run.total) }} 条</span><time class="hint" :datetime="run.created_at">{{ date(run.created_at) }}</time>
                    <small v-if="runDateRange(run).from || runDateRange(run).to" class="run-date-range">发表日期：{{ dateRangeLabel(runDateRange(run)) }}</small>
                  </div>
                  <p v-if="expandedRunQueries[run.id]" :id="`run-query-${run.id}`" class="query">{{ run.query }}</p>
                  <div v-if="s.feedback[run.id]" class="run-feedback" :class="s.feedback[run.id].kind" :role="s.feedback[run.id].kind === 'error' ? 'alert' : 'status'">
                    <span>{{ s.feedback[run.id].text }}</span><button v-if="s.feedback[run.id].kind !== 'pending'" aria-label="关闭本条操作提示" @click="ws.dismissFeedback(run.id)">×</button>
                  </div>
                  <progress v-if="active(run.status) && progressTarget(run)" :value="run.retrieved" :max="progressTarget(run)" aria-label="文献获取进度" />
                  <progress v-else-if="active(run.status)" aria-label="正在查询命中数量" />
                  <p v-if="run.status === 'partial'" class="warning">部分结果：尚未获取全部目标文献，转入初筛前需确认范围。</p>
                  <p v-if="run.error" class="error-text">{{ run.error }}</p>
                  <p v-if="run.screening_batch_id" class="batch-link">初筛导入 · {{ run.screening_import_state === 'removed' ? '来源已删除，可重新转入' : run.screening_import_state === 'partial' ? '部分来源已删除' : batchLabel(run.screening_batch_status) }} <button @click="goScreening(run.screening_batch_id)">前往初筛</button></p>
                </article>
                <div v-if="s.pages > 1" class="pager"><button :disabled="s.busy || s.loading || s.page <= 1" @click="ws.selectPage(s.page - 1)">上一页</button><span>第 {{ s.page }} / {{ s.pages }} 页</span><button :disabled="s.busy || s.loading || s.page >= s.pages" @click="ws.selectPage(s.page + 1)">下一页</button></div>
              </section>
            </div>
            <section v-if="s.detail" class="panel record-detail">
              <div class="section-title"><h2>{{ isPreview(s.detail) ? '预览题录' : '检索题录' }} · #{{ runNumber(s.detail) }}</h2><button @click="ws.closeDetail()">收起</button></div>
              <p class="hint">已保存 {{ number(s.detail.retrieved) }} 条 · {{ statusLabel(s.detail.status) }}</p>
              <SearchRecordList :records="s.detail.records" :page="s.recordPage" :busy="s.busy" @page="ws.view(s.detail.id, $event)" />
            </section>
            <section v-else class="panel detail-placeholder"><p class="empty">选择检索记录中的“查看预览”或“查看题录”，在这里浏览文献。</p></section>
          </div>
          <SearchMigration v-show="s.step === 2" :draft="migrationDraft" :project-id="projectId" @copied="ws.completeMigration(migrationSignature)" @edit="s.step = 0" />
        </section>
        <footer class="search-step-footer">
          <nav class="step-nav" aria-label="检索步骤导航">
            <button class="nav-btn nav-prev" :disabled="s.step === 0" @click="s.step--"><i class="fas fa-arrow-left" />上一步</button>
            <div class="step-nav-info">第 <span class="step-num">{{ s.step + 1 }}</span> 步 / 共 3 步<span class="center-sep">·</span>{{ footerTips[s.step] }}</div>
            <button class="nav-btn nav-next" @click="s.step === 2 ? goScreening() : s.step++">{{ s.step === 2 ? '前往文献初筛' : '下一步' }}<i class="fas fa-arrow-right" /></button>
          </nav>
        </footer>
      </div>
      <slot name="task-sidebar" />
    </div>
  </div>
</template>
<script setup>
import { onMounted, onBeforeUnmount, provide, ref, watch, computed } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/features/account/store'
import { useScreeningStore } from '@/features/screening/store'
import { useProjectStore } from '@/features/projects/store'
import { createPoller } from '@/shared/composables/usePolling'
import { createSearchWorkspace } from '../useSearchWorkspace'
import { createSearchAssistance } from '../useSearchAssistance'
import { active, isPreview, retryable, progressTarget, statusLabel } from '../searchState'
import SearchStrategyBuilder from './SearchStrategyBuilder.vue'
import { dateRangeLabel } from '../dateRange'
import PublicationDateFilter from './PublicationDateFilter.vue'
import SearchMigration from './SearchMigration.vue'
import SearchRecordList from './SearchRecordList.vue'
import SearchAssistanceBar from './SearchAssistanceBar.vue'
import '../workspace.css'
import WorkflowStepIndicator from '@/shared/components/WorkflowStepIndicator.vue'

const props = defineProps({ projectId: { type: Number, required: true } })
const auth = useAuthStore(), router = useRouter()
const project = useProjectStore()
const projectHistory = auth.isAdmin && project.currentProject?.owner != null && Number(project.currentProject.owner) !== Number(auth.user?.id)
const ws = createSearchWorkspace(props.projectId, auth.user?.id || 0, undefined, { projectHistory }), s = ws.state
const ai = createSearchAssistance(props.projectId, auth.user?.id || 0)
provide('researchAssistance', ai)
const migrationDraft = ref(null)
const expandedRunQueries = ref({})
const designStatus = ref({ topic: '', query: '', completed: false })
const migrationSignature = computed(() => JSON.stringify([s.topic_id, s.topic, designStatus.value.query]))
const historyRefreshKey = computed(() => JSON.stringify(s.searches.map(run => [run.id, run.status, run.retrieved])))
const searchSteps = computed(() => [
  { id: 'design', name: '设计检索式', status: designStatus.value.topic === s.topic && (designStatus.value.topic_id || '') === s.topic_id && designStatus.value.completed ? 'completed' : 'pending' },
  { id: 'execute', name: '执行检索', status: s.summary.running ? 'running' : s.summary.completed_full ? 'completed' : 'pending' },
  { id: 'migration', name: '更多数据库检索式迁移', status: migrationDraft.value && s.migrationSignature === migrationSignature.value ? 'completed' : 'pending' },
])
const runDateRange = run => run.strategy_snapshot?.date_range || run.strategy_snapshot?.snapshot?.date_range || {}
const runNumber = run => run?.display_number || 1
const footerTips = ['设计并保存检索策略', '预览题录后获取完整结果', '将检索式迁移至其他数据库']
// Historical Europe PMC runs remain readable; new searches use PubMed only.
watch(() => s.form.source, source => { if (source !== 'pubmed') s.form.source = 'pubmed' }, { immediate: true, flush: 'sync' })
const sourceLabel = value => value === 'pubmed' ? 'PubMed' : 'Europe PMC'
const number = value => Number(value || 0).toLocaleString('zh-CN')
const date = value => value ? new Date(value).toLocaleString('zh-CN') : ''
const batchLabel = value => ({ queued:'排队中', pending:'待处理', uploaded:'已上传', importing:'导入中', ready:'待发布', parsing:'解析中', validating:'校验中', publishing:'发布中', completed:'已完成', failed:'失败，请到初筛重试', cancelled:'已取消' }[value] || value || '处理中')
function updateDesignStatus(status) {
  designStatus.value = status
  if (status.topic !== s.topic || (status.topic_id || '') !== s.topic_id) return
  if (!s.form.query && status.completed) { s.form.query = status.queryWithoutDates || status.query; s.form.date_range = status.dateRange || {} }
  if (ws.effectiveQuery.value === status.query && status.versionId) {
    s.form.strategy_id = status.versionId
    s.form.strategy_query = status.query
  }
}
function startDesignedSearch(selection) { ws.setTopic({topic:selection.topic || s.topic,topic_id:selection.topic_id || ''}); s.form = { source: 'pubmed', query: selection.queryWithoutDates || selection.query, date_range: selection.dateRange || {}, limit: 50, strategy_id: selection.strategyId, strategy_query: selection.query }; s.step = 1 }
function goScreening(batchId) {
  useScreeningStore().currentStep = 1
  return router.push({ path: `/workspace/${props.projectId}`, query: { stage: 'SCREEN_1', ...(batchId ? { import_batch: String(batchId) } : {}) } })
}
async function handoff(run) {
  if (run.screening_batch_id && run.screening_import_state !== 'removed') return goScreening(run.screening_batch_id)
  const result = await ws.handoff(run, () => window.confirm(`当前只保存了 ${number(run.retrieved)} 条，数据库命中 ${number(run.total)} 条。确认将这部分记录转入初筛？`))
  if (result && !disposed) await goScreening(result.batch_id)
}
let disposed = false
const poller = createPoller(() => !s.busy && (s.activeRun || active(s.preview?.status) || active(s.detail?.status) || s.searches.some(run => run.screening_batch_id && !['completed','failed','cancelled'].includes(run.screening_batch_status))) ? ws.refresh(true) : null, { interval: 3000, immediate: false })
onMounted(async () => { await Promise.all([ws.initialize(), ai.load()]); if (!disposed) poller.start() })
onBeforeUnmount(() => { disposed = true; poller.cancel(); ws.dispose(); ai.dispose() })
</script>
<style scoped>
.run-line { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,auto); gap:12px; align-items:start; }
.run-copy { min-width:0; }
.run-meta { display:flex; gap:6px 14px; align-items:center; flex-wrap:wrap; margin-top:7px; font-size:.78rem; color:#64748b; }
.run-meta .run-query-toggle { border:0; background:transparent; color:#6366f1; padding:0; font-size:inherit; line-height:1.5; }
.run-date-range { color:#6366f1; font-size:.72rem; background:#eef2ff; border-radius:4px; padding:2px 5px; }
.run-meta > span, .run-meta time { white-space:nowrap; }
.run-heading { display:flex; align-items:center; gap:10px; flex-wrap:wrap; min-height:32px; }
.run-heading .kind { font-size:.72rem; }
.run-actions { display:flex; min-width:0; gap:6px; flex-wrap:nowrap; justify-content:flex-start; max-width:100%; overflow-x:auto; padding-block:3px; }
.run-actions button { min-height:32px; padding:5px 8px; font-size:.75rem; flex:0 0 auto; }
.run-feedback { display:flex; align-items:center; gap:10px; padding:8px 10px; margin-top:10px; border-radius:8px; font-size:.78rem; line-height:1.5; }
.run-feedback span { flex:1; overflow-wrap:anywhere; }
.run-feedback.success { color:#047857; background:#ecfdf5; }
.run-feedback.pending { color:#4338ca; background:#eef2ff; }
.run-feedback.error { color:#be123c; background:#fff1f2; }
.run-feedback button { border:0; background:transparent; color:inherit; padding:0 3px; }
@media(max-width:700px) { .run-line { grid-template-columns:minmax(0,1fr); }.run-actions { justify-content:flex-start; max-width:none; } }
.research-shell { flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; }
.actions .history-scope { width: auto; }
.research-main { flex: 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; container:research-main / inline-size; }
.research-body { position: relative; flex: 1; display: flex; min-width: 0; min-height: 0; overflow: hidden; }
.search-step-bar { flex-shrink: 0; padding: 10px 24px; background: #fff; border-bottom: 1px solid #f1f5f9; overflow-x: auto; }
@media (max-width: 700px) { .search-step-bar { padding-inline: 12px; } }

.research-workspace{flex:1;min-height:0;min-width:0;overflow:auto;padding:22px 24px;color:#334155;background:#f8fafc;font-size:.875rem}.research-workspace>nav,.research-workspace>section,.research-workspace>div{max-width:1440px;margin-inline:auto}.panel{background:#fff;border:1px solid #e4e7f0;border-radius:12px;padding:20px;margin-bottom:18px}.section-title,.row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.section-title{margin-bottom:14px}h2{font-size:1rem;font-weight:650;margin:0}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}label{display:flex;flex-direction:column;gap:6px;margin-bottom:14px;font-size:.8rem}select,textarea{box-sizing:border-box;min-width:0;width:100%;border:1px solid #dce1ee;border-radius:8px;padding:9px 12px;background:#fff;font:inherit;color:#334155}textarea{resize:vertical;line-height:1.6;font-family:ui-monospace,monospace}button{white-space:nowrap;font:inherit;font-size:.8rem;padding:7px 12px;border:1px solid #dce1ee;border-radius:8px;background:#fff;color:#475569;cursor:pointer}button:hover:not(:disabled){background:#f5f3ff;border-color:#c7d2fe}button:disabled{opacity:.5;cursor:not-allowed}.primary{background:#6366f1;color:#fff;border-color:#6366f1}.primary:hover:not(:disabled){background:#4f46e5}.actions,.execute-actions,.pager{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap}.actions{margin-top:12px}.pager{justify-content:center;margin-top:18px}.run{padding:16px;border:1px solid #e5e7f1;border-radius:10px;margin-top:12px;background:#fdfdff;overflow-wrap:anywhere}.run p{margin:9px 0}.run strong{font-size:.875rem;min-width:0}.kind{font-size:.75rem;font-weight:400;color:#64748b;margin-left:5px}.badge{display:inline-block;background:#eef2ff;color:#4338ca;padding:3px 8px;border-radius:6px;font-size:.72rem;font-weight:500;white-space:nowrap}.badge.completed{background:#ecfdf5;color:#047857}.badge.partial,.badge.cancelled{background:#fffbeb;color:#92400e}.badge.failed{background:#fff1f2;color:#be123c}.badge.expired{background:#f1f5f9;color:#64748b}.hint{font-size:.75rem;color:#64748b;line-height:1.6}.run p>.hint{margin-left:10px}.notice{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 14px;border-radius:8px;margin-bottom:14px;line-height:1.6}.notice button{border:0;background:transparent;padding:0 4px;color:inherit}.error{background:#fff1f2;color:#be123c}.success{background:#ecfdf5;color:#047857}.warning{color:#92400e;background:#fffbeb;padding:8px 10px;border-radius:6px;font-size:.8rem}.error-text{color:#be123c}.empty{text-align:center;color:#94a3b8;padding:28px 12px}.active-summary,.batch-link{color:#4f46e5;font-size:.8rem}.batch-link button{margin-left:8px}details{margin-top:8px}summary{color:#6366f1;cursor:pointer;font-size:.75rem}.query,pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:240px;overflow:auto;background:#f8fafc;padding:10px;border-radius:8px;font: .75rem/1.6 ui-monospace,monospace}progress{width:100%;height:7px;accent-color:#6366f1}button:focus-visible,select:focus-visible,textarea:focus-visible{outline:2px solid #a5b4fc;outline-offset:2px}@media(max-width:700px){.research-workspace{padding:12px}.panel{padding:14px}.grid{grid-template-columns:minmax(0,1fr)}}
.search-step-footer { flex-shrink:0; padding:0 24px; border-top:1px solid #f1f5f9; background:#fff; }
.step-nav { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:14px 0; }
.nav-btn { display:inline-flex; align-items:center; justify-content:center; gap:8px; padding:9px 18px; border:1px solid #e2e8f0; border-radius:8px; background:#fff; color:#475569; font-size:.8rem; cursor:pointer; }
.nav-prev:disabled { opacity:.4; cursor:not-allowed; }
.nav-next { background:#6366f1; border-color:#6366f1; color:#fff; }
.nav-next:hover { background:#4f46e5; }
.step-nav-info { font-size:.75rem; color:#94a3b8; text-align:center; }
.step-num { color:#6366f1; font-weight:600; }.center-sep { margin:0 8px; }
@media(max-width:700px) { .search-step-footer { padding-inline:12px; }.step-nav-info { font-size:.68rem; }.nav-btn { padding:8px 12px; } }
@media(max-width:480px) { .step-nav { flex-wrap:wrap; }.step-nav-info { order:3; width:100%; } }
</style>
