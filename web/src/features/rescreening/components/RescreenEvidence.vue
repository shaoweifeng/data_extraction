<template>
  <div class="rs-evidence" :class="{ 'rs-evidence--compact': compact }">
    <p v-if="!detail?.models?.length" class="rs-empty">
      尚无 AI 建议，可直接进行人工审阅。
    </p>
    <details
      v-for="model in detail?.models || []"
      :key="model.id"
      class="rs-model-result"
    >
      <summary class="model-result-summary">
        <i class="fas fa-chevron-right model-expand-icon" aria-hidden="true"></i>
        <strong>{{ modelName(model.model_id) }}</strong><span
          class="rs-badge"
          :class="
            model.status === 'failed'
              ? 'danger'
              : model.decision === 'included'
              ? 'success'
              : model.decision === 'excluded'
                ? 'danger'
                : 'warning'
          "
        >{{
          model.status === 'completed'
            ? decisionLabel(model.decision)
            : label(model.status)
        }}</span>
        <span v-if="model.status === 'failed'" class="model-failure">
          <i class="fas fa-exclamation-circle" aria-hidden="true"></i>
          {{ failureReason(model) }}
        </span>
      </summary>
      <div class="model-result-detail">
        <p v-if="model.reason" class="rs-wrap">{{ model.reason }}</p>
        <details v-if="compact && model.evidence?.length" class="evidence-disclosure">
          <summary>查看 AI 证据 <span>{{ model.evidence.length }} 条</span></summary>
          <div class="evidence-list">
            <article
              v-for="row in model.evidence"
              :key="row.id"
              class="evidence-card"
            >
              <div class="evidence-head">
                <span><i class="fas fa-quote-left"></i> 原文摘录</span><button :disabled="!row.page" @click="$emit('page', row.page)">
                  {{ row.page ? `第 ${row.page} 页` : '未提供页码' }}
                </button>
              </div>
              <p>{{ row.text }}</p>
            </article>
          </div>
        </details>
        <details
          v-for="criterion in model.criteria_results"
          :key="criterion.criterion_id"
          class="rs-criterion-result"
        >
          <summary>
            {{ criterion.criterion_id }} ·
            {{ judgments[criterion.judgment] || criterion.judgment }}
          </summary>
          <p>{{ criterion.reason }}</p>
          <blockquote v-for="id in criterion.evidence_ids" :key="id">
            <template v-if="evidence(model, id)">
              <p>{{ evidence(model, id).text }}</p>
              <button
                class="rs-link"
                @click="$emit('page', evidence(model, id).page)"
              >
                第 {{ evidence(model, id).page }} 页 · 定位原文
              </button>
            </template>
          </blockquote>
        </details>
      </div>
    </details>
    <details v-if="compact && detail?.coverage" class="coverage-disclosure"><summary>原文覆盖情况</summary><p class="rs-muted">{{ detail.coverage.strategy === 'full' ? '完整可引用文本' : '按标准检索证据' }} · 选取 {{ detail.coverage.selected_spans }} / {{ detail.coverage.total_spans }} 个原文区间。AI 建议仅供参考，请核对全文。</p></details>
    <p v-else-if="detail?.coverage" class="rs-muted">
      {{
        detail.coverage.strategy === 'full'
          ? '完整可引用文本'
          : '按标准检索证据'
      }}
      · 选取 {{ detail.coverage.selected_spans }} /
      {{ detail.coverage.total_spans }} 个原文区间。AI
      建议仅供参考，请核对全文。
    </p>
  </div>
</template>
<script setup>
import { inject } from 'vue'
import { label, decisionLabel } from '../state'
defineProps({ detail: { type: Object, default: null }, compact: Boolean })
defineEmits(['page'])
const ws = inject('rescreen')
const judgments = {
  satisfied: '不触发排除',
  violated: '触发排除',
  unclear: '证据不明确',
}
function evidence(model, id) {
  return model.evidence?.find((row) => row.id === id)
}
function failureReason(model) {
  return model.error || model.error_message || '模型评价未完成，请续跑重试或联系管理员。'
}
function modelName(id) {
  return (
    ws.state.models
      .flatMap((provider) => provider.sub_models)
      .find((row) => row.id === id)?.name || id
  )
}
</script>
<style scoped>
.evidence-disclosure {
  margin: 10px 0;
  border-top: 1px solid #e2e8f0;
  padding-top: 8px;
}
.evidence-disclosure > summary {
  cursor: pointer;
  color: #6366f1;
  font-size: 0.78rem;
  line-height: 1.6;
}
.evidence-disclosure > summary span {
  margin-left: 6px;
  color: #94a3b8;
  font-size: 0.72rem;
}
.evidence-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.5rem;
  margin: 8px 0;
}
.evidence-card {
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  border-radius: 8px;
  padding: 0.55rem 0.65rem;
  min-width: 0;
}
.evidence-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin-bottom: 0.35rem;
}
.evidence-head span {
  font-size: 0.72rem;
  font-weight: 700;
  color: #475569;
}
.evidence-head button {
  border: 0;
  background: #eef2ff;
  color: #4f46e5;
  border-radius: 999px;
  padding: 0.16rem 0.45rem;
  font-size: 0.7rem;
  cursor: pointer;
}
.evidence-card p {
  margin: 0;
  font-size: 0.77rem;
  line-height: 1.45;
  color: #475569;
  overflow-wrap: anywhere;
}
@media (max-width: 1100px) {
  .evidence-list {
    grid-template-columns: 1fr;
  }
}
.rs-evidence--compact .rs-model-result {
  margin-top: 8px;
  padding-top: 8px;
}
.rs-evidence--compact .rs-model-result > p {
  margin: 6px 0;
  font-size: 0.78rem;
}
.rs-evidence--compact .rs-criterion-result {
  margin-top: 6px;
  padding: 8px 10px;
}
.rs-evidence--compact .rs-model-result:first-child {
  border-top: 0;
}
.rs-evidence--compact blockquote {
  font-size: 0.77rem;
  line-height: 1.5;
}
.rs-model-result { border-bottom: 1px solid #eef2f7; }
.model-result-summary { display: flex; flex-wrap: wrap; align-items: center; gap: 9px; padding: 10px 0; cursor: pointer; list-style: none; }
.model-failure { flex: 0 0 calc(100% - 19px); min-width: 0; margin-left: 19px; color: #b45309; font-size: .75rem; line-height: 1.6; overflow-wrap: anywhere; }
.model-failure i { margin-right: 4px; }
.model-result-summary::-webkit-details-marker { display: none; }
.model-result-summary strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: .8rem; color: #475569; }
.model-result-summary .rs-badge { flex: none; }
.model-expand-icon { flex: none; color: #94a3b8; font-size: .65rem; transition: transform .15s; }
.rs-model-result[open] > summary .model-expand-icon { transform: rotate(90deg); }
.model-result-detail { padding: 0 0 12px 19px; }
.model-result-detail > p { margin: 6px 0 10px; font-size: .78rem; line-height: 1.7; }
.rs-evidence--compact .rs-model-result { margin-top: 0; padding-top: 0; }
.coverage-disclosure { margin-top: 10px; color: #94a3b8; font-size: .73rem; }
.coverage-disclosure summary { cursor: pointer; }
@media(prefers-reduced-motion: reduce) { .model-expand-icon { transition: none; } }
</style>
