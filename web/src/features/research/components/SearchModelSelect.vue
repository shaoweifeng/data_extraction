<template>
  <div class="model-control">
    <label>AI 模型
      <AiProviderLogo v-if="ai.ready.value" :model="ai.modelId.value" />
      <select :value="ai.modelId.value" :disabled="disabled || ai.loading.value || ai.busy.value || !!ai.pending.value" @change="ai.select($event.target.value)">
        <option v-if="!ai.ready.value" value="">{{ ai.loading.value ? '正在加载模型…' : '暂无可用模型' }}</option>
        <optgroup v-for="provider in ai.providers.value" :key="provider.id" :label="provider.name">
          <option v-for="model in provider.sub_models" :key="model.id" :value="model.id" :disabled="!model.configured">{{ model.name }}{{ model.configured ? '' : '（未配置）' }}</option>
        </optgroup>
      </select>
    </label>
    <button v-if="!ai.ready.value && !ai.loading.value" type="button" @click="ai.load()">重试加载</button>
  </div>
</template>
<script setup>
import AiProviderLogo from '@/shared/components/AiProviderLogo.vue'
defineProps({ ai: { type: Object, required: true }, disabled: Boolean })
</script>
<style scoped>
.model-control, label { display: flex; align-items: center; gap: 8px; min-width: 0; }
.model-control { flex-wrap: wrap; font-size: .8rem; color: #64748b; }
label { flex:1; margin: 0; white-space: nowrap; }
label > svg { flex-shrink:0; }
select { flex:1; min-width: 0; width: 220px; max-width: 100%; text-overflow:ellipsis; border: 1px solid #dce1ee; border-radius: 8px; padding: 7px 28px 7px 10px; background: #fff; font: inherit; color: #334155; }
button { border: 0; padding: 5px; background: transparent; color: #6366f1; cursor: pointer; }
select:focus-visible, button:focus-visible { outline: 2px solid #a5b4fc; outline-offset: 2px; }
@media(max-width:600px) { .model-control { width: 100%; } label { width: 100%; } select { flex: 1; width: auto; } }
</style>
