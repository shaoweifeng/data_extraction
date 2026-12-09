<template>
  <section v-if="ai.busy.value || ai.pending.value || ai.error.value || ai.recovered.value" class="assistance" aria-label="AI 操作状态">
    <div v-if="ai.busy.value || ai.pending.value" class="pending" role="status">
      <span>{{ ai.busy.value ? 'AI 操作已交给后台任务执行，请勿重复提交。' : '上一次 AI 请求结果尚未确认。' }}{{ ai.pending.value?.callId ? ' 可在任务与日志中查看进度。' : '' }}</span>
      <button v-if="!ai.busy.value" @click="ai.recover()">恢复上次结果</button>
    </div>
    <p v-if="ai.error.value" class="error" role="alert">{{ ai.error.value }}</p>
    <details v-if="ai.recovered.value" class="recovered"><summary>最近一次 AI 结果（已结算，可复制使用）</summary><p class="hint">结果保留在这里供复制使用；原草稿不会被覆盖。</p><div class="recovered-content">
      <article v-for="(group, index) in ai.recovered.value.result.groups || []" :key="index"><strong>{{ group.name }}</strong><p v-if="group.definition">{{ group.definition }}</p><p>自由词：{{ (group.terms || []).map(term => typeof term === 'string' ? term : term.text).join('；') || '无' }}</p><p v-if="group.mesh_candidates?.length">MeSH 候选（使用前需核验）：{{ group.mesh_candidates.join('；') }}</p></article>
      <dl v-if="ai.recovered.value.result.annotations || ai.recovered.value.result.translations"><template v-for="(text, term) in ai.recovered.value.result.annotations || ai.recovered.value.result.translations" :key="term"><dt>{{ term }}</dt><dd>{{ text }}</dd></template></dl>
    </div></details>
  </section>
</template>
<script setup>
defineProps({ ai: { type: Object, required: true } })
</script>
<style scoped>
.assistance{padding:14px 18px;border:1px solid #e4e7f0;border-radius:12px;background:#fff;margin-bottom:18px;font-size:.8rem;color:#475569}.hint{font-size:.75rem;color:#64748b;margin:8px 0 0;line-height:1.6}.pending{display:flex;align-items:center;gap:12px;margin-top:10px;color:#92400e}.error{color:#be123c;margin:8px 0 0}button{border:1px solid #c7d2fe;border-radius:7px;padding:5px 9px;background:#eef2ff;color:#4338ca;cursor:pointer}.recovered{margin-top:10px}summary{cursor:pointer;color:#6366f1}.recovered-content{max-height:260px;overflow:auto;overflow-wrap:anywhere;background:#f8fafc;padding:12px;margin-top:8px;border-radius:8px}.recovered-content article+article{border-top:1px solid #e2e8f0;padding-top:8px;margin-top:8px}.recovered-content p{margin:4px 0;color:#64748b}dl{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:6px}dd{margin:0;color:#64748b}@media(max-width:600px){.pending{flex-wrap:wrap}}
</style>
