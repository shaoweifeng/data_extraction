<template>
  <section aria-label="官方 MeSH 查找" class="mesh-lookup">
    <form class="lookup-form" @submit.prevent="lookup">
      <input ref="queryInput" v-model.trim="query" aria-label="查找 MeSH 词" placeholder="输入英文词" maxlength="200" @input="clearResults" />
      <button type="submit" :disabled="busy || !query">{{ busy ? '查询中…' : '查询官方词表' }}</button>
    </form>
    <p class="lookup-hint">请查看官方定义，选择与本概念含义一致的词。</p>
    <p v-if="error" role="alert" class="lookup-error">{{ error }}</p>
    <p v-if="searched && !results.length" role="status" class="lookup-hint">未找到官方候选。可尝试其他英文名称。</p>
    <div v-for="item in results" :key="item.uri" class="match-row">
      <div><strong>{{ item.text }}</strong>
        <a :href="item.uri" target="_blank" rel="noopener noreferrer">查看官方定义与入口词</a>
      </div>
      <button :disabled="exists(item)" @click="emit('add', item)">{{ exists(item) ? '已加入' : '加入 MeSH' }}</button>
    </div>
  </section>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { postResearch } from '../api'
import { termKey } from '../terms'

const props = defineProps({
  projectId: { type: Number, required: true },
  terms: { type: Array, required: true },
  initialQuery: { type: String, default: '' },
})
const emit = defineEmits(['add'])
const queryInput = ref(null), query = ref(props.initialQuery)
const busy = ref(false), error = ref(''), searched = ref(false), results = ref([])
const exists = item => props.terms.some(term => termKey(term) === termKey({ text: item.text, field: 'Mesh' }) && term.mesh_uri)

function clearResults() {
  results.value = []
  searched.value = false
  error.value = ''
}
async function lookup() {
  const label = query.value
  if (busy.value || !label) return
  busy.value = true
  clearResults()
  try {
    const response = await postResearch('strategies/mesh/', { project_id: props.projectId, label })
    if (query.value !== label) return
    results.value = response.items
    searched.value = true
  } catch (cause) {
    if (query.value === label) error.value = cause.response?.data?.error || '官方 MeSH 查询失败，请重试。'
  } finally {
    busy.value = false
  }
}
onMounted(() => queryInput.value?.focus())
</script>

<style scoped>
.lookup-form, .match-row { display: flex; align-items: center; gap: 8px; }
.lookup-form input { flex: 1; width: 100%; min-width: 0; }
.lookup-form button, .match-row button { flex-shrink: 0; }
.lookup-hint, .lookup-error { margin: 6px 0; color: #657189; font-size: 12px; }
.lookup-error { color: #a42643; }
.match-row { justify-content: space-between; border-bottom: 1px solid #e2e6f1; padding: 10px 0; }
.match-row a { display: block; margin-top: 4px; color: #5842cb; font-size: 12px; }
.mesh-lookup button, .mesh-lookup input { border: 1px solid #dfe3ee; border-radius: 8px; padding: 7px 10px; background: white; color: #43516b; }
.mesh-lookup button:disabled { opacity: .55; }
</style>
