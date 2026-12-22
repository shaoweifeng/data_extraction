<template>
  <section v-if="ai.busy.value || ai.pending.value || ai.error.value" class="assistance" aria-label="AI 操作状态">
    <div v-if="ai.busy.value || ai.pending.value" class="pending" role="status">
      <span>{{ ai.busy.value ? 'AI 操作已交给后台任务执行，请勿重复提交。' : '上一次 AI 请求结果尚未确认。' }}{{ ai.pending.value?.callId ? ' 可在任务与日志中查看进度。' : '' }}</span>
      <button v-if="!ai.busy.value" @click="ai.recover()">恢复上次结果</button>
    </div>
    <p v-if="ai.error.value" class="error" role="alert">{{ ai.error.value }}</p>
  </section>
</template>
<script setup>
defineProps({ ai: { type: Object, required: true } })
</script>
<style scoped>
.assistance { padding:14px 18px; border:1px solid #e4e7f0; border-radius:12px; background:#fff; margin-bottom:18px; font-size:.8rem; color:#475569; }
.pending { display:flex; align-items:center; gap:12px; color:#92400e; }
.error { color:#be123c; margin:8px 0 0; }
button { border:1px solid #c7d2fe; border-radius:7px; padding:5px 9px; background:#eef2ff; color:#4338ca; cursor:pointer; }
@media(max-width:600px) { .pending { flex-wrap:wrap; } }
</style>
