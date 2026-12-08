<template>
  <section class="assistance" aria-label="检索 AI 设置">
    <div class="settings-row">
      <label>AI 辅助模型
        <select :value="ai.modelId.value" :disabled="ai.loading.value || ai.busy.value || !!ai.pending.value" @change="ai.select($event.target.value)">
          <option v-if="!ai.ready.value" value="">{{ ai.loading.value ? '正在加载模型…' : '暂无可用模型' }}</option>
          <optgroup v-for="p in ai.providers.value" :key="p.id" :label="p.name"><option v-for="m in p.sub_models" :key="m.id" :value="m.id" :disabled="!m.configured">{{ m.name }}{{ m.configured ? '' : '（未配置）' }}</option></optgroup>
        </select>
      </label>
      <span class="balance">积分余额：<b>{{ ai.balance.value?.is_unlimited ? '∞' : ai.balance.value?.balance ?? '暂不可用' }}</b></span>
      <span v-if="ai.billing.value" class="last-charge">最近一次：{{ ai.billing.value.is_unlimited ? '管理员免费审计' : `${ai.billing.value.credits_consumed} 积分` }}</span>
      <button v-if="!ai.ready.value && !ai.loading.value" @click="ai.load()">重试加载</button>
    </div>
    <p class="hint">AI 生成、扩词、注释和翻译按所选模型实际用量结算；手工编辑、数据库检索和 MeSH 查询不消耗 AI 积分。</p>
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
.assistance{padding:14px 18px;border:1px solid #e4e7f0;border-radius:12px;background:#fff;margin-bottom:18px;font-size:.8rem;color:#475569}.settings-row{display:flex;align-items:center;flex-wrap:wrap;gap:10px 20px}label{display:flex;align-items:center;gap:10px;min-width:0}select{min-width:0;max-width:320px;border:1px solid #dce1ee;border-radius:8px;padding:7px 28px 7px 10px;background:#fff;font:inherit;color:#334155}.hint{font-size:.75rem;color:#64748b;margin:8px 0 0;line-height:1.6}.balance{white-space:nowrap}.last-charge{color:#6366f1}.pending{display:flex;align-items:center;gap:12px;margin-top:10px;color:#92400e}.error{color:#be123c;margin:8px 0 0}button{border:1px solid #c7d2fe;border-radius:7px;padding:5px 9px;background:#eef2ff;color:#4338ca;cursor:pointer}.recovered{margin-top:10px}summary{cursor:pointer;color:#6366f1}.recovered-content{max-height:260px;overflow:auto;overflow-wrap:anywhere;background:#f8fafc;padding:12px;margin-top:8px;border-radius:8px}.recovered-content article+article{border-top:1px solid #e2e8f0;padding-top:8px;margin-top:8px}.recovered-content p{margin:4px 0;color:#64748b}dl{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:6px}dd{margin:0;color:#64748b}@media(max-width:600px){label{width:100%;flex-wrap:wrap}select{max-width:100%;width:100%}.pending{flex-wrap:wrap}}
</style>
